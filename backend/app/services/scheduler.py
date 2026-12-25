"""Call scheduling: calling windows, retries, concurrency and daily caps. The database is the queue.

Why a DB-backed queue instead of Redis/arq: at the target scale (~1,000 attempts/day ≈ a few calls in parallel)
PostgreSQL row locks (FOR UPDATE SKIP LOCKED) are reliable, survive restarts, and need no extra service.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.kit import get_kit
from app.agent.platform_tools import apply_call_result
from app.agent.reasons import reason_code_for
from app.core.config import Settings
from app.core.phone import mask_phone
from app.models import Brand, CallAttempt, CallTask, Campaign, Customer, NdrEvent, OptOut
from app.models.enums import ActionType, CallStatus, CampaignStatus, Intent, NdrStatus, TaskStatus
from app.services import actions, audit, brand_settings, webhooks_out
from app.telephony.base import CallRequest, CallResult, LiveCallsBlocked, TelephonyProvider
from app.telephony.registry import assert_call_allowed
from app.tenancy.repository import TenantRepository

# Hard limits regardless of campaign settings (conservative reading of Indian calling-hour norms).
EARLIEST = time(9, 0)
LATEST = time(21, 0)
LOCK_MINUTES = 10


def parse_hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def validate_window(start: str, end: str) -> None:
    s, e = parse_hhmm(start), parse_hhmm(end)
    if not (EARLIEST <= s < e <= LATEST):
        raise ValueError(f"Calling window must be within {EARLIEST:%H:%M}-{LATEST:%H:%M} and start before it ends")


def in_window(now: datetime, campaign: Campaign, tz: ZoneInfo) -> bool:
    local = now.astimezone(tz)
    if local.weekday() not in (campaign.days_of_week or []):
        return False
    return parse_hhmm(campaign.window_start) <= local.time() < parse_hhmm(campaign.window_end)


def next_window_open(after: datetime, campaign: Campaign, tz: ZoneInfo) -> datetime:
    """Earliest moment >= `after` that is inside the calling window."""
    if in_window(after, campaign, tz):
        return after
    local = after.astimezone(tz)
    start = parse_hhmm(campaign.window_start)
    for day in range(0, 8):
        d = (local + timedelta(days=day)).date()
        candidate = datetime.combine(d, start, tzinfo=tz)
        if candidate >= local and d.weekday() in (campaign.days_of_week or []):
            return candidate.astimezone(UTC)
    raise ValueError("Campaign has no calling days")


async def enroll(
    session: AsyncSession, campaign: Campaign, ndr: NdrEvent, *, now: datetime, opted_out: bool = False
) -> CallTask | None:
    if campaign.reasons and ndr.reason not in campaign.reasons:
        return None
    tasks = TenantRepository(session, CallTask, campaign.brand_id)
    if await tasks.list(CallTask.campaign_id == campaign.id, CallTask.ndr_event_id == ndr.id, limit=1):
        return None
    task = tasks.add(CallTask(campaign_id=campaign.id, ndr_event_id=ndr.id, next_attempt_at=now))
    if opted_out:
        task.status, task.note = TaskStatus.SKIPPED, "Customer has opted out of calls"
    elif ndr.status == NdrStatus.NEW:
        ndr.status = NdrStatus.QUEUED
    await session.flush()
    return task


@dataclass
class TickReport:
    campaign_id: uuid.UUID
    reason: str = ""
    claimed: int = 0
    answered: int = 0
    retry_scheduled: int = 0
    exhausted: int = 0
    skipped: int = 0


async def release_stale_locks(session: AsyncSession, brand_id: uuid.UUID, now: datetime) -> int:
    r = await session.execute(
        update(CallTask)
        .where(CallTask.brand_id == brand_id, CallTask.status == TaskStatus.IN_PROGRESS, CallTask.locked_until < now)
        .values(status=TaskStatus.PENDING, locked_until=None)
    )
    return int(getattr(r, "rowcount", 0) or 0)


async def run_campaign_tick(
    session: AsyncSession,
    settings: Settings,
    campaign: Campaign,
    provider: TelephonyProvider,
    *,
    now: datetime | None = None,
    ignore_window: bool = False,
) -> TickReport:
    """Claim due tasks for one campaign, place calls and record outcomes. Session must be scoped to the brand."""
    now = now or datetime.now(UTC)
    report = TickReport(campaign_id=campaign.id)
    brand = await session.get(Brand, campaign.brand_id)
    assert brand is not None
    tz = ZoneInfo(brand.timezone)

    if campaign.status != CampaignStatus.ACTIVE:
        report.reason = "campaign not active"
        return report
    if ignore_window and provider.name != "mock":
        raise LiveCallsBlocked("ignore_window is only allowed with the mock provider")
    if not ignore_window and not in_window(now, campaign, tz):
        report.reason = "outside calling window"
        return report

    await release_stale_locks(session, brand.id, now)
    active = await session.scalar(
        select(func.count())
        .select_from(CallTask)
        .where(CallTask.campaign_id == campaign.id, CallTask.status == TaskStatus.IN_PROGRESS)
    )
    local_midnight = datetime.combine(now.astimezone(tz).date(), time(0), tzinfo=tz).astimezone(UTC)
    today_calls = await session.scalar(
        select(func.count())
        .select_from(CallAttempt)
        .join(CallTask, CallTask.id == CallAttempt.call_task_id)
        .where(CallTask.campaign_id == campaign.id, CallAttempt.started_at >= local_midnight)
    )
    slots = min(campaign.max_concurrent_calls - int(active or 0), campaign.daily_call_cap - int(today_calls or 0))
    if slots <= 0:
        report.reason = "daily cap reached" if campaign.daily_call_cap <= int(today_calls or 0) else "concurrency full"
        return report

    q = (
        select(CallTask)
        .where(
            CallTask.campaign_id == campaign.id,
            CallTask.status == TaskStatus.PENDING,
            or_(CallTask.next_attempt_at.is_(None), CallTask.next_attempt_at <= now),
        )
        .order_by(CallTask.next_attempt_at)
        .limit(slots)
    )
    if session.bind and session.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    tasks = list((await session.execute(q)).scalars().all())
    for t in tasks:
        t.status, t.locked_until = TaskStatus.IN_PROGRESS, now + timedelta(minutes=LOCK_MINUTES)
    await session.commit()  # claim is durable before any call is placed
    report.claimed = len(tasks)

    for task in tasks:
        await _process_task(session, settings, campaign, brand, task, provider, now, tz, report)
        await session.commit()
    report.reason = report.reason or "ok"
    return report


async def _process_task(
    session: AsyncSession,
    settings: Settings,
    campaign: Campaign,
    brand: Brand,
    task: CallTask,
    provider: TelephonyProvider,
    now: datetime,
    tz: ZoneInfo,
    report: TickReport,
) -> None:
    ndr = await session.get(NdrEvent, task.ndr_event_id)
    assert ndr is not None
    customer = await session.get(Customer, ndr.order.customer_id)
    assert customer is not None
    if ndr.status in (NdrStatus.RESOLVED, NdrStatus.CANCELLED):
        task.status, task.note, task.locked_until = TaskStatus.CANCELLED, f"NDR already {ndr.status}", None
        report.skipped += 1
        return
    if await TenantRepository(session, OptOut, brand.id).list(OptOut.phone == customer.phone, limit=1):
        task.status, task.note, task.locked_until = TaskStatus.SKIPPED, "Customer has opted out of calls", None
        report.skipped += 1
        return

    bs = await brand_settings.get_or_create(session, brand.id)
    agent_settings = brand_settings.effective_agent_settings(brand, bs, get_kit().settings)
    enabled = brand_settings.enabled_languages(brand, bs)
    language = customer.preferred_language or campaign.language
    if language not in enabled:
        language = brand.default_language if brand.default_language in enabled else enabled[0]
    request = CallRequest(
        brand_id=brand.id,
        ndr_event_id=ndr.id,
        to_phone=customer.phone,
        language=language,
        attempt_number=task.attempt_count + 1,
        context={
            "brand_name": store_display_name(ndr.order.items, agent_settings.get("store_names", "")) or brand.name,
            "order_number": ndr.order.order_number,
            "reason": ndr.reason,
            "reason_code": ndr.reason_code or reason_code_for(ndr.reason, ndr.reason_text),
            "payment_mode": ndr.order.payment_mode,
            "amount": str(ndr.order.amount),
            "product_name": product_label(ndr.order.items),
            "customer_name": customer.name,
            "address_short": (ndr.order.address_line2 or ndr.order.address_line1 or "")[:60],
            "pincode": ndr.order.pincode,
            "city": ndr.order.city,
            "ndr_attempt": ndr.attempt_number,
            "today": now.astimezone(tz).date().isoformat(),
            "local_time": now.astimezone(tz).replace(tzinfo=None).isoformat(),
            "agent_settings": agent_settings,
            "voice": dict(bs.voice or {}),
            "hold_days": brand_settings.hold_days(agent_settings),
            "max_attempts": brand_settings.max_attempts(agent_settings),
        },
    )
    try:
        assert_call_allowed(settings, provider, request)
    except LiveCallsBlocked as exc:
        task.status, task.note, task.locked_until = TaskStatus.PENDING, str(exc)[:300], None
        report.skipped += 1
        return

    ndr.status = NdrStatus.IN_PROGRESS
    result = await provider.place_call(request)
    await record_outcome(session, settings, campaign, task, ndr, customer, result, provider.name, now, tz, report)


def store_display_name(items: list[dict[str, Any]] | None, mapping: str = "") -> str:
    """The store the customer ordered from (order export "Channel Name", kept on each item), as the agent says it.

    `mapping` is the brand setting "store_names": lines of `channel = Name`. Unlisted channels are tidied
    ("vrindavan fashion" -> "Vrindavan Fashion"). Empty when the order has no store: the caller uses the brand name."""
    channel = next(
        (str(i.get("channel") or "").strip() for i in items or [] if isinstance(i, dict) and i.get("channel")), ""
    )
    if not channel:
        return ""
    names: dict[str, str] = {}
    for line in (mapping or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and value.strip():
            names[key.strip().lower()] = value.strip()
    return names.get(channel.lower()) or " ".join(
        w.capitalize() for w in channel.replace("_", " ").replace("-", " ").split()
    )


def product_label(items: list[dict[str, Any]] | None) -> str:
    """What the agent says for "which product?": the first item's name, short enough to speak."""
    names = [str(i.get("name") or "").strip() for i in items or [] if isinstance(i, dict)]
    names = [n for n in names if n]
    if not names:
        return ""
    first = names[0] if len(names[0]) <= 60 else names[0][:60].rsplit(" ", 1)[0]
    return first if len(names) == 1 else f"{first} + {len(names) - 1} more"


async def record_outcome(
    session: AsyncSession,
    settings: Settings,
    campaign: Campaign,
    task: CallTask,
    ndr: NdrEvent,
    customer: Customer,
    result: CallResult,
    provider_name: str,
    now: datetime,
    tz: ZoneInfo,
    report: TickReport,
) -> None:
    task.attempt_count += 1
    task.last_call_status = result.status.value
    task.locked_until = None
    attempt = CallAttempt(
        brand_id=task.brand_id,
        call_task_id=task.id,
        ndr_event_id=ndr.id,
        attempt_number=task.attempt_count,
        provider=provider_name,
        provider_call_id=result.provider_call_id,
        to_phone_masked=mask_phone(customer.phone),
        status=result.status.value,
        intent=result.intent.value if result.intent else None,
        confidence=result.confidence,
        duration_seconds=result.duration_seconds,
        transcript=result.transcript,
        started_at=now,
        ended_at=now + timedelta(seconds=result.duration_seconds),
    )
    session.add(attempt)

    if result.agent_calls is not None and result.status == CallStatus.ANSWERED:
        # The conversation agent ran: apply exactly what it saved (delivery request, opt-out, escalation...).
        report.answered += 1
        applied = await apply_call_result(session, settings, ndr, result.agent_calls, attempt=attempt)
        if applied.retry:
            _schedule_retry(
                campaign, task, ndr, now, tz, report, delay_minutes=180 if applied.outcome == "CALLBACK" else None
            )
        else:
            task.status = TaskStatus.COMPLETED
    elif result.opted_out:
        TenantRepository(session, OptOut, task.brand_id).add(
            OptOut(phone=customer.phone, source="call", reason="Asked not to be called")
        )
        task.status, ndr.status = TaskStatus.CANCELLED, NdrStatus.ESCALATED
        ndr.resolution_note = "Customer opted out during call"
    elif result.status == CallStatus.INVALID_NUMBER:
        task.status, ndr.status = TaskStatus.SKIPPED, NdrStatus.ESCALATED
        ndr.resolution_note = "Invalid phone number"
    elif result.status != CallStatus.ANSWERED or result.intent == Intent.CUSTOMER_UNAVAILABLE:
        _schedule_retry(campaign, task, ndr, now, tz, report)
    else:
        report.answered += 1
        await _apply_intent(session, settings, campaign, task, ndr, result, now, tz, report)

    await session.flush()
    audit.record(
        session,
        "call.completed",
        brand_id=task.brand_id,
        resource_type="ndr_event",
        resource_id=ndr.id,
        details={
            "attempt": task.attempt_count,
            "status": result.status.value,
            "intent": result.intent.value if result.intent else None,
            "provider": provider_name,
        },
    )
    await webhooks_out.enqueue(
        session,
        task.brand_id,
        "call.completed",
        {
            "ndr_event_id": str(ndr.id),
            "order_external_id": ndr.order.external_id,
            "attempt": task.attempt_count,
            "call_status": result.status.value,
            "intent": result.intent.value if result.intent else None,
            "ndr_status": ndr.status,
        },
    )


def _schedule_retry(
    campaign: Campaign,
    task: CallTask,
    ndr: NdrEvent,
    now: datetime,
    tz: ZoneInfo,
    report: TickReport,
    delay_minutes: int | None = None,
) -> None:
    if task.attempt_count >= campaign.max_attempts:
        task.status, ndr.status = TaskStatus.EXHAUSTED, NdrStatus.UNREACHABLE
        ndr.resolution_note = f"Not reached after {task.attempt_count} attempts"
        report.exhausted += 1
        return
    delay = timedelta(minutes=delay_minutes or campaign.retry_interval_minutes)
    task.status = TaskStatus.PENDING
    task.next_attempt_at = next_window_open(now + delay, campaign, tz)
    ndr.status = NdrStatus.QUEUED
    report.retry_scheduled += 1


async def _apply_intent(
    session: AsyncSession,
    settings: Settings,
    campaign: Campaign,
    task: CallTask,
    ndr: NdrEvent,
    result: CallResult,
    now: datetime,
    tz: ZoneInfo,
    report: TickReport,
) -> None:
    intent = result.intent
    ndr.resolution_intent = intent.value if intent else None
    if intent == Intent.REQUEST_CALLBACK:
        _schedule_retry(campaign, task, ndr, now, tz, report, delay_minutes=180)
        return
    task.status = TaskStatus.COMPLETED
    if intent == Intent.RESCHEDULE_DELIVERY and result.preferred_date:
        await actions.request_action(
            session, settings, ndr, ActionType.RESCHEDULE, preferred_date=result.preferred_date, via="call"
        )
    elif intent == Intent.CUSTOMER_CONFIRMED_DELIVERY:
        await actions.request_action(session, settings, ndr, ActionType.REATTEMPT, via="call")
    elif intent == Intent.DELIVERY_REFUSED:
        # Recorded, not auto-RTO'd: returning the parcel is the brand's decision.
        ndr.status, ndr.resolution_note = NdrStatus.RESOLVED, "Customer refused delivery (no automatic RTO)"
    else:
        # Address issues, cancellations, "already delivered", human requests and unclear answers go to a person.
        ndr.status = NdrStatus.ESCALATED
        ndr.resolution_note = (
            {
                Intent.ADDRESS_ISSUE: "Customer reported an address problem; confirm the new address",
                Intent.CUSTOMER_CANCEL_REQUEST: "Customer wants to cancel; needs brand approval",
                Intent.ALREADY_DELIVERED: "Customer says it was already delivered; investigate",
                Intent.HUMAN_AGENT_REQUIRED: "Customer asked for a human agent",
            }.get(intent, "Unclear answer; please review")
            if intent
            else "Unclear answer; please review"
        )
