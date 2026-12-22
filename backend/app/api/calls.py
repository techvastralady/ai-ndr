"""Call history and what customers said (outcomes, real reasons) for a brand."""

import uuid
from collections import Counter
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.agent.reasons import reason_code_for
from app.api.deps import BrandContext, SessionDep, brand_access
from app.core.rbac import Permission
from app.models import CallAttempt, NdrEvent
from app.schemas.common import ORMModel
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/calls", tags=["calls"])
View = Annotated[BrandContext, Depends(brand_access(Permission.CALLS_VIEW))]


class CallOut(ORMModel):
    id: uuid.UUID
    ndr_event_id: uuid.UUID
    order_number: str | None = None
    attempt_number: int
    provider: str
    to_phone_masked: str
    status: str
    intent: str | None
    outcome: str | None
    actual_reason_code: str | None
    fake_attempt: bool
    emotion: str | None
    reattempt_date: date | None
    time_preference: str | None
    summary: str | None
    last_attempt_request: bool
    duration_seconds: int
    transcript: list[dict[str, Any]]
    started_at: datetime


class CallsSummary(BaseModel):
    calls: int
    answered: int
    outcomes: dict[str, int]
    actual_reasons: dict[str, int]
    courier_reasons: dict[str, int]
    fake_attempts: int
    reason_mismatch: int  # the customer's real reason differs from the courier's
    avg_answered_duration_s: float | None


@router.get("", response_model=list[CallOut])
async def list_calls(
    ctx: View,
    session: SessionDep,
    outcome: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CallOut]:
    where = [CallAttempt.outcome == outcome] if outcome else []
    rows = await TenantRepository(session, CallAttempt, ctx.brand_id).list(
        *where, order_by=CallAttempt.started_at.desc(), limit=limit, offset=offset
    )
    ndr_ids = {r.ndr_event_id for r in rows}
    ndrs = (
        {n.id: n for n in await TenantRepository(session, NdrEvent, ctx.brand_id).list(NdrEvent.id.in_(ndr_ids))}
        if ndr_ids
        else {}
    )
    out = []
    for r in rows:
        c = CallOut.model_validate(r)
        n = ndrs.get(r.ndr_event_id)
        c.order_number = n.order.order_number if n else None
        out.append(c)
    return out


@router.get("/summary", response_model=CallsSummary)
async def calls_summary(ctx: View, session: SessionDep) -> CallsSummary:
    rows = await TenantRepository(session, CallAttempt, ctx.brand_id).list(limit=10_000)
    ndrs = {n.id: n for n in await TenantRepository(session, NdrEvent, ctx.brand_id).list(limit=10_000)}
    answered = [r for r in rows if r.status == "answered"]
    with_outcome = [r for r in answered if r.outcome]
    mismatch = 0
    courier: Counter[str] = Counter()
    for r in with_outcome:
        n = ndrs.get(r.ndr_event_id)
        code = (n.reason_code or reason_code_for(n.reason, n.reason_text)) if n else None
        if code:
            courier[code] += 1
            if r.actual_reason_code and r.actual_reason_code not in (code, "N00"):
                mismatch += 1
    durations = [r.duration_seconds for r in answered]
    return CallsSummary(
        calls=len(rows),
        answered=len(answered),
        outcomes=dict(Counter(r.outcome for r in with_outcome if r.outcome).most_common()),
        actual_reasons=dict(Counter(r.actual_reason_code for r in with_outcome if r.actual_reason_code).most_common()),
        courier_reasons=dict(courier.most_common()),
        fake_attempts=sum(1 for r in with_outcome if r.fake_attempt),
        reason_mismatch=mismatch,
        avg_answered_duration_s=round(sum(durations) / len(durations), 1) if durations else None,
    )
