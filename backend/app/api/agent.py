"""Call simulator: talk to the NDR conversation agent by text, in a sandbox.

Sandbox means the agent's tools are checked and recorded but NOTHING is applied: no courier request, no opt-out,
no WhatsApp, no call. Sessions live in this process's memory for 30 minutes (dev tool; one worker is enough).
"""

import secrets
import threading
import time as _time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.agent.engine import CallContext, DialogEngine
from app.agent.evaluation import BLIND_FIRST_RUNS, evaluate
from app.agent.kit import get_kit
from app.agent.platform_tools import ValidatingToolExecutor
from app.agent.reasons import reason_code_for
from app.api.deps import BrandContext, SessionDep, brand_access
from app.core.errors import NotFound
from app.core.rbac import Permission
from app.models import Brand, NdrEvent
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/agent", tags=["conversation agent"])
Lab = Annotated[BrandContext, Depends(brand_access(Permission.AI_LAB_MANAGE))]

SESSION_TTL_S = 30 * 60
MAX_SESSIONS = 500


@dataclass
class _Sim:
    brand_id: uuid.UUID
    engine: DialogEngine
    created: float
    touched: float


class _Store:
    def __init__(self) -> None:
        self._items: dict[str, _Sim] = {}
        self._lock = threading.Lock()

    def put(self, sim: _Sim) -> str:
        with self._lock:
            self._expire()
            if len(self._items) >= MAX_SESSIONS:
                oldest = min(self._items, key=lambda k: self._items[k].touched)
                del self._items[oldest]
            sid = secrets.token_urlsafe(12)
            self._items[sid] = sim
            return sid

    def get(self, brand_id: uuid.UUID, sid: str) -> _Sim:
        with self._lock:
            self._expire()
            sim = self._items.get(sid)
            if sim is None or sim.brand_id != brand_id:  # another brand's session is simply "not found"
                raise NotFound("Simulator session not found or expired")
            sim.touched = _time.monotonic()
            return sim

    def _expire(self) -> None:
        cutoff = _time.monotonic() - SESSION_TTL_S
        for k in [k for k, v in self._items.items() if v.touched < cutoff]:
            del self._items[k]


STORE = _Store()


class Scenario(BaseModel):
    customer_name: str = Field(default="Rahul", min_length=1, max_length=60)
    reason_code: str = Field(default="N01", pattern=r"^N(0\d|1[0-6])$")
    payment_mode: str = Field(default="COD", pattern=r"^(COD|Prepaid)$")
    amount: int = Field(default=799, ge=0, le=10_000_000)
    product_name: str = Field(default="", max_length=100)
    address_short: str = Field(default="Shanti Nagar", max_length=100)
    pincode: str = Field(default="302017", pattern=r"^[1-9]\d{5}$")
    language: str = Field(default="Hinglish", pattern=r"^(Hinglish|English)$")
    attempt_count: int = Field(default=1, ge=1, le=10)
    identity_confirmed: bool = False


class StartIn(BaseModel):
    ndr_event_id: uuid.UUID | None = None  # build the scenario from a real NDR of this brand (still sandboxed)
    scenario: Scenario = Field(default_factory=Scenario)


class TurnIn(BaseModel):
    text: str = Field(default="", max_length=1000)  # empty = silence


def _out(sid: str, sim: _Sim, turn: dict[str, Any]) -> dict[str, Any]:
    e = sim.engine
    f = e.facts
    return {
        "session_id": sid,
        "turn": turn,
        "done": e.done,
        "state": e.state,
        "language": e.lang,
        "facts": {
            "outcome": f.outcome,
            "actual_reason": f.actual_reason,
            "requested_date": f.requested_date,
            "time_pref": f.time_pref,
            "fake_attempt": f.fake_attempt,
            "address": f.address,
            "new_phone": f.new_phone,
            "emotion": f.emotion,
            "callback_time": f.callback_time,
            "last_attempt_request": f.last_attempt_request,
        },
        "tool_calls": [c.as_dict() for c in e.all_calls],
        "transcript": e.transcript,
        "sandbox": True,
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def start_session(body: StartIn, ctx: Lab, session: SessionDep) -> dict[str, Any]:
    brand = await session.get(Brand, ctx.brand_id)
    assert brand is not None
    tz = ZoneInfo(brand.timezone or "Asia/Kolkata")
    now = datetime.now(tz).replace(tzinfo=None)
    sc = body.scenario
    ctx_kw: dict[str, Any] = sc.model_dump(exclude={"identity_confirmed"})
    ctx_kw["ndr_reason_code"] = ctx_kw.pop("reason_code")
    awb = "SIM-" + secrets.token_hex(3).upper()
    if body.ndr_event_id:
        ndr = await TenantRepository(session, NdrEvent, ctx.brand_id).get(body.ndr_event_id)
        if ndr is None:
            raise NotFound("NDR not found")
        o = ndr.order
        ctx_kw.update(
            customer_name=(o.customer.name or "ji").split()[0],
            payment_mode="COD" if o.payment_mode == "cod" else "Prepaid",
            amount=int(o.amount),
            address_short=(o.address_line2 or o.address_line1 or "")[:60],
            pincode=o.pincode,
            ndr_reason_code=ndr.reason_code or reason_code_for(ndr.reason, ndr.reason_text),
            attempt_count=ndr.attempt_number,
            language="English" if o.customer.preferred_language == "en" else "Hinglish",
            product_name=str((o.items or [{}])[0].get("name", ""))[:60] if o.items else "",
        )
        awb = o.order_number
    today = now.date()
    cc = CallContext(
        awb=awb,
        city="",
        today=today,
        earliest_date=today + timedelta(days=1),
        latest_date=today + timedelta(days=4),
        **ctx_kw,
    )
    eng = DialogEngine(
        get_kit(),
        cc,
        ValidatingToolExecutor(today),
        settings={"brand_name": brand.name},
        now=now,
        identity_confirmed=sc.identity_confirmed,
    )
    first = eng.start()
    sim = _Sim(ctx.brand_id, eng, _time.monotonic(), _time.monotonic())
    sid = STORE.put(sim)
    return _out(sid, sim, first.as_dict())


@router.post("/sessions/{session_id}/turns")
async def send_turn(session_id: str, body: TurnIn, ctx: Lab) -> dict[str, Any]:
    sim = STORE.get(ctx.brand_id, session_id)
    turn = sim.engine.turn(body.text)
    return _out(session_id, sim, turn.as_dict())


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, ctx: Lab) -> dict[str, Any]:
    sim = STORE.get(ctx.brand_id, session_id)
    return _out(session_id, sim, {})


_EVAL_CACHE: dict[str, Any] = {}


@router.get("/evaluation")
async def get_evaluation(ctx: Lab, refresh: bool = False) -> dict[str, Any]:
    """The agent's scores on the kit's examples and the synthetic held-out sets (text only, no speech)."""
    kit = get_kit()
    key = str(id(kit))
    if refresh or _EVAL_CACHE.get("key") != key:
        report = evaluate(kit)
        report.pop("failed", None)
        report["blind_first_runs"] = BLIND_FIRST_RUNS
        _EVAL_CACHE.update(key=key, report=report, at=datetime.now(ZoneInfo("UTC")).isoformat())
    return {"computed_at": _EVAL_CACHE["at"], **_EVAL_CACHE["report"]}
