"""Plivo webhooks, the live audio WebSocket and owner test calls.

Webhooks and the WebSocket are called by Plivo, not by users: they are protected by a one-time token in the URL and
Plivo's V3 signature (HMAC-SHA256 with our auth token). Test calls are for the owner's own allow-listed numbers.
"""

import asyncio
import contextlib
import queue
import secrets
import threading
from datetime import datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.agent.kit import get_kit
from app.api.deps import BrandContext, SessionDep, brand_access, client_ip
from app.core.config import Settings
from app.core.errors import AppError, NotFound
from app.core.phone import mask_phone, normalize_phone
from app.core.rbac import Permission
from app.db.session import set_tenant
from app.services import audit
from app.services import brand_settings as bsvc
from app.telephony.base import LiveCallsBlocked
from app.telephony.live import REGISTRY, LiveCall, PlivoProvider, StreamBridge, demo_request, speech_engines
from app.telephony.plivo import hangup_xml, signature_base, stream_signature_base, stream_xml, valid_signature, ws_url
from app.telephony.registry import assert_call_allowed

log = structlog.get_logger()
router = APIRouter(tags=["telephony"])
Manage = Annotated[BrandContext, Depends(brand_access(Permission.SETTINGS_MANAGE))]
XML = "application/xml"


def _token(settings: Settings) -> str | None:
    return settings.plivo_auth_token.get_secret_value() if settings.plivo_auth_token else None


def _signed(headers: Any, base: str, settings: Settings) -> bool:
    token = _token(settings)
    if not token:
        return False
    return any(
        valid_signature(headers.get(h), base, token) for h in ("x-plivo-signature-v3", "x-plivo-signature-ma-v3")
    )


async def _webhook(request: Request, token: str, kind: str) -> tuple[LiveCall | None, dict[str, str]]:
    settings: Settings = request.app.state.settings
    params = {k: str(v) for k, v in (await request.form()).items()}
    url = f"{str(settings.public_base_url or '').rstrip('/')}/telephony/plivo/{kind}/{token}"
    nonce = request.headers.get("x-plivo-signature-v3-nonce", "")
    if not nonce or not _signed(request.headers, signature_base("POST", url, nonce, params), settings):
        log.warning("plivo_bad_signature", kind=kind)
        raise NotFound("Not found")  # do not reveal anything to unsigned callers
    return REGISTRY.get(token), params


@router.post("/telephony/plivo/answer/{token}", include_in_schema=False)
async def answer(token: str, request: Request) -> Response:
    lc, params = await _webhook(request, token, "answer")
    if lc is None:
        return Response(hangup_xml(), media_type=XML)
    lc.call_uuid = params.get("CallUUID") or lc.call_uuid
    base = str(request.app.state.settings.public_base_url)
    return Response(stream_xml(ws_url(base, f"/telephony/plivo/stream/{token}")), media_type=XML)


@router.post("/telephony/plivo/hangup/{token}", include_in_schema=False)
async def hangup(token: str, request: Request) -> Response:
    lc, params = await _webhook(request, token, "hangup")
    if lc is not None:
        lc.hangup = params
        if not lc.call.ended:
            lc.call.customer_hung_up()
        lc.done.set()
    return Response(status_code=200)


@router.websocket("/telephony/plivo/stream/{token}")
async def stream(ws: WebSocket, token: str) -> None:
    settings: Settings = ws.app.state.settings
    lc = REGISTRY.get(token)
    configured = ws_url(str(settings.public_base_url or ""), f"/telephony/plivo/stream/{token}")
    nonce = ws.headers.get("x-plivo-signature-v3-nonce", "")
    if lc is None or not nonce or not _signed(ws.headers, stream_signature_base(configured, nonce), settings):
        await ws.close(code=1008)
        return
    await ws.accept()
    loop = asyncio.get_running_loop()
    outbox: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def push(m: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(outbox.put_nowait, m)

    bridge = StreamBridge(lc.call, push)

    def drive() -> None:  # one thread owns the VoiceCall: ASR may take seconds and must not block the event loop
        while (msg := inbox.get()) is not None:
            try:
                if msg.get("event") == "start":
                    lc.answered = True
                bridge.handle(msg)
            except Exception:  # noqa: BLE001
                log.exception("plivo_bridge_failed")
                break

    worker = threading.Thread(target=drive, daemon=True)
    worker.start()

    async def sender() -> None:
        while (m := await outbox.get()) is not None:
            await ws.send_json(m)

    send_task = asyncio.create_task(sender())
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("event") == "playedStream" and msg.get("name") == "end":
                break  # the agent's last words were played: closing the stream ends the call
            inbox.put(msg)
    except WebSocketDisconnect:
        pass
    finally:
        # Record the end first: the cleanup awaits below may be cancelled if the connection is torn down.
        inbox.put(None)
        lc.stream_closed = True
        if not lc.call.ended:
            lc.call.customer_hung_up()  # only sets a flag; the worker stops at its next message
        outbox.put_nowait(None)
        with contextlib.suppress(Exception):
            await asyncio.to_thread(worker.join, 10)
            await send_task
            await ws.close()


# ---------------------------------------------------------------- owner test calls
class TestCallIn(BaseModel):
    to: str = Field(min_length=8, max_length=20)
    customer_name: str = Field(default="Test", min_length=1, max_length=40)
    language: str = Field(default="en", pattern=r"^(hi|en)$")


TEST_CALLS: dict[str, dict[str, Any]] = {}


def _local_now(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


@router.post("/brands/{brand_id}/calls/test", status_code=202)
async def start_test_call(body: TestCallIn, ctx: Manage, session: SessionDep, request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    if settings.telephony_provider != "plivo" or not settings.telephony_live_calls_enabled:
        raise AppError(
            "Live calls are off. They need the owner's approval (APPROVAL_REQUIRED.md #5) and "
            "TELEPHONY_PROVIDER=plivo with TELEPHONY_LIVE_CALLS_ENABLED=true."
        )
    to = normalize_phone(body.to)
    if not to or to not in settings.telephony_allowed_numbers:
        raise AppError("That number is not in TELEPHONY_ALLOWED_NUMBERS (numbers the owner confirmed may be called)")
    brand = ctx.brand
    tz = ZoneInfo(brand.timezone or "Asia/Kolkata")
    local = _local_now(tz)
    if not (9 <= local.hour < 21):
        raise AppError("Calls are only allowed between 09:00 and 21:00 (brand time)")
    bs = await bsvc.get_or_create(session, brand.id)
    try:
        speech_engines(bs.voice or {})
    except LiveCallsBlocked as exc:
        raise AppError(str(exc)) from exc
    eff = bsvc.effective_agent_settings(brand, bs, get_kit().settings)
    req = demo_request(
        brand.id,
        to,
        brand_name=brand.name,
        customer_name=body.customer_name,
        language=body.language,
        agent_settings=eff,
        voice=dict(bs.voice or {}),
        today=local.date(),
        local_time=local.replace(tzinfo=None),
        hold_days=bsvc.hold_days(eff),
    )
    factory = getattr(request.app.state, "live_provider_factory", PlivoProvider)
    try:
        provider = factory(settings)
        assert_call_allowed(settings, provider, req)
    except LiveCallsBlocked as exc:
        raise AppError(str(exc)) from exc
    test_id = secrets.token_urlsafe(9)
    TEST_CALLS[test_id] = {
        "brand_id": str(brand.id),
        "status": "dialing",
        "to": mask_phone(to),
        "started_at": local.isoformat(),
    }
    audit.record(
        session,
        "call.test_requested",
        brand_id=brand.id,
        actor_user_id=ctx.user.id,
        resource_type="test_call",
        resource_id=test_id,
        ip=client_ip(request),
        details={"to": mask_phone(to)},
    )
    await session.commit()
    sessions = request.app.state.session_factory

    async def run() -> None:
        try:
            res = await provider.place_call(req)
            TEST_CALLS[test_id].update(
                status="finished",
                call_status=res.status.value,
                outcome=res.outcome,
                duration_seconds=res.duration_seconds,
                transcript=res.transcript,
            )
        except Exception as exc:  # noqa: BLE001 - reported to the owner, never retried automatically
            TEST_CALLS[test_id].update(status="failed", error=str(exc)[:300])
        async with sessions() as s:
            await set_tenant(s, brand.id)
            audit.record(
                s,
                "call.test_completed",
                brand_id=brand.id,
                actor_user_id=ctx.user.id,
                resource_type="test_call",
                resource_id=test_id,
                details={k: TEST_CALLS[test_id].get(k) for k in ("status", "call_status", "outcome")},
            )
            await s.commit()

    TEST_CALLS[test_id]["task"] = asyncio.create_task(run())
    return {"test_id": test_id, "status": "dialing", "to": mask_phone(to)}


@router.get("/brands/{brand_id}/calls/test/{test_id}")
async def get_test_call(test_id: str, ctx: Manage) -> dict[str, Any]:
    t = TEST_CALLS.get(test_id)
    if t is None or t["brand_id"] != str(ctx.brand_id):
        raise NotFound("Test call not found")
    return {k: v for k, v in t.items() if k not in ("task", "brand_id")} | {"test_id": test_id}
