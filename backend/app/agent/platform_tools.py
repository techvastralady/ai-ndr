"""Connect the agent's tool calls to the platform.

During a call, ValidatingToolExecutor checks every argument the way a real backend would (and can be told to fail,
for R23 tests). After the call, apply_call_result() writes what was agreed to the database:

- the outcome fields on the CallAttempt,
- a delivery request through the brand's courier/OMS adapter (services.actions.request_action: the NDR is only
  RESOLVED if the adapter CONFIRMS; otherwise it stays action_pending / escalated for a human),
- opt-outs, escalations to a human, callbacks.

WhatsApp is never sent here: messages are recorded only (sending needs the owner's approval and a provider).
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import InMemoryToolExecutor, ToolCall, ToolResult
from app.core.config import Settings
from app.models import CallAttempt, Customer, NdrEvent, OptOut
from app.models.enums import ActionType, NdrStatus
from app.services import actions, audit
from app.tenancy.repository import TenantRepository

OUTCOMES = {
    "REATTEMPT_CONFIRMED",
    "RESCHEDULED",
    "REATTEMPT_ADDRESS_UPDATED",
    "REATTEMPT_PHONE_UPDATED",
    "CANCEL_RTO",
    "ORDER_DENIED",
    "ALREADY_DELIVERED",
    "SELF_PICKUP",
    "PREPAID_LINK_SENT",
    "WRONG_NUMBER",
    "DO_NOT_CALL",
    "HUMAN_TRANSFER",
    "CALLBACK",
    "NO_RESPONSE",
    "LANGUAGE_BARRIER",
}
REASON_CODE = re.compile(r"^N(0\d|1[0-6])$")
TRANSFER_REASONS = {
    "customer_asked",
    "complaint",
    "legal",
    "different_pincode",
    "payment_dispute",
    "exchange",
    "damaged_or_lost",
    "unknown_question",
    "language",
    "system_error",
}
ACTION_FOR = {
    "REATTEMPT_CONFIRMED": ActionType.REATTEMPT,
    "PREPAID_LINK_SENT": ActionType.REATTEMPT,
    "RESCHEDULED": ActionType.RESCHEDULE,
    "REATTEMPT_ADDRESS_UPDATED": ActionType.UPDATE_ADDRESS,
    "REATTEMPT_PHONE_UPDATED": ActionType.UPDATE_PHONE,
}
NEEDS_HUMAN = {
    # Returning a parcel is the brand's decision (same rule as the Phase 3 scheduler): record and escalate.
    "CANCEL_RTO": "Customer wants to cancel: needs brand approval (no automatic cancel/RTO)",
    "ORDER_DENIED": "Customer says they never placed this order: brand to decide on RTO",
    "ALREADY_DELIVERED": "Customer says the parcel was already delivered: verify with the courier",
    "SELF_PICKUP": "Customer will collect from the courier hub: ask the courier to hold the parcel",
    "WRONG_NUMBER": "Wrong number: find the customer's correct phone number",
    "LANGUAGE_BARRIER": "Language barrier: call back in the customer's language",
}


class ValidatingToolExecutor(InMemoryToolExecutor):
    """Checks arguments like the real backend; records calls for apply_call_result()."""

    def __init__(self, today: date, fail: dict[str, int] | None = None, **kw: Any) -> None:
        super().__init__(fail=fail, **kw)
        self.today = today

    def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        if (err := self._invalid(name, args)) is not None:
            self.calls.append((name, dict(args)))
            return ToolResult(False, error=err)
        return super().call(name, args)

    def _invalid(self, name: str, a: dict[str, Any]) -> str | None:
        if name == "save_ndr_outcome":
            if a.get("disposition") not in OUTCOMES:
                return "unknown disposition"
            if not REASON_CODE.match(str(a.get("actual_reason_code", ""))):
                return "actual_reason_code must be N00-N16"
            if d := a.get("reattempt_date"):
                try:
                    if date.fromisoformat(d) <= self.today:
                        return "reattempt_date must be in the future"
                except ValueError:
                    return "reattempt_date must be YYYY-MM-DD"
            if len(str(a.get("summary", ""))) > 300:
                return "summary too long"
        elif name == "update_delivery_details":
            if (p := a.get("pincode")) and not re.fullmatch(r"[1-9]\d{5}", str(p)):
                return "pincode must be 6 digits"
            if (ph := a.get("phone")) and not re.fullmatch(r"[5-9]\d{9}", str(ph)):
                return "phone must be a 10-digit Indian mobile number"
            if not any(a.get(k) for k in ("house_no", "street_area", "landmark", "pincode", "phone")):
                return "nothing to update"
        elif name == "transfer_to_human" and a.get("reason") not in TRANSFER_REASONS:
            return "unknown transfer reason"
        elif name == "check_pincode" and not re.fullmatch(r"[1-9]\d{5}", str(a.get("pincode", ""))):
            return "pincode must be 6 digits"
        return None


@dataclass
class ApplyResult:
    outcome: str | None
    ndr_status: str
    action_id: uuid.UUID | None = None
    retry: bool = False  # the scheduler should call again (callback / no response)
    callback_time: str | None = None
    notes: list[str] = field(default_factory=list)


def _last_ok(calls: list[ToolCall], name: str) -> ToolCall | None:
    return next((c for c in reversed(calls) if c.name == name and c.result.ok), None)


async def apply_call_result(
    session: AsyncSession,
    settings: Settings,
    ndr: NdrEvent,
    calls: list[ToolCall],
    *,
    attempt: CallAttempt | None = None,
) -> ApplyResult:
    """Write the agent's successful tool calls to the database. Failed tool calls are ignored (never applied)."""
    save = _last_ok(calls, "save_ndr_outcome")
    details = _last_ok(calls, "update_delivery_details")
    a = save.args if save else {}
    outcome = a.get("disposition")
    reattempt = date.fromisoformat(a["reattempt_date"]) if a.get("reattempt_date") else None
    res = ApplyResult(outcome=outcome, ndr_status=ndr.status)

    if attempt is not None and save:
        attempt.outcome = outcome
        attempt.actual_reason_code = a.get("actual_reason_code")
        attempt.fake_attempt = bool(a.get("fake_attempt"))
        attempt.emotion = a.get("emotion")
        attempt.reattempt_date = reattempt
        attempt.time_preference = a.get("time_preference")
        attempt.receiver_name = a.get("receiver_name")
        attempt.summary = (a.get("summary") or "")[:300] or None
        attempt.last_attempt_request = bool(a.get("last_attempt_request"))

    if _last_ok(calls, "mark_do_not_call") or outcome == "DO_NOT_CALL":
        customer = await session.get(Customer, ndr.order.customer_id)
        optouts = TenantRepository(session, OptOut, ndr.brand_id)
        if customer and not await optouts.first(OptOut.phone == customer.phone):
            optouts.add(OptOut(phone=customer.phone, source="call", reason="Asked not to be called"))
        ndr.status, ndr.resolution_note = NdrStatus.CANCELLED, "Customer asked not to be called"
        outcome = res.outcome = "DO_NOT_CALL"
        if attempt is not None and not attempt.outcome:
            attempt.outcome = "DO_NOT_CALL"  # the kit's mark_do_not_call saves the outcome itself
    elif outcome in ACTION_FOR:
        new_address = None
        new_phone = None
        if details:
            d = details.args
            if any(d.get(k) for k in ("house_no", "street_area", "landmark", "pincode")):
                line1 = ", ".join(str(d[k]) for k in ("house_no", "street_area") if d.get(k))
                new_address = {
                    "line1": line1 or str(d.get("landmark") or ""),
                    "line2": d.get("landmark"),
                    "pincode": d.get("pincode"),
                }
            new_phone = d.get("phone")
        action = await actions.request_action(
            session,
            settings,
            ndr,
            ACTION_FOR[outcome],
            preferred_date=reattempt,
            new_address={k: v for k, v in new_address.items() if v} if new_address else None,
            new_phone=new_phone,
            # a disputed NDR goes to the courier first in the note, not buried in the summary
            note=(
                ("DISPUTED: customer says no delivery attempt was made. " if a.get("fake_attempt") else "")
                + (a.get("summary") or "")
            )
            or None,
            via="call",
        )
        res.action_id = action.id
    elif outcome == "HUMAN_TRANSFER" or outcome in NEEDS_HUMAN:
        transfer = _last_ok(calls, "transfer_to_human")
        ndr.status = NdrStatus.ESCALATED
        ndr.resolution_note = (
            NEEDS_HUMAN.get(outcome or "")
            or f"Agent transferred to a human: {transfer.args.get('reason') if transfer else 'n/a'}"
        )[:500]
    elif outcome in ("CALLBACK", "NO_RESPONSE") or outcome is None:
        cb = _last_ok(calls, "schedule_callback")
        res.retry, res.callback_time = True, cb.args.get("callback_time") if cb else None
        ndr.status = NdrStatus.QUEUED

    if outcome:
        ndr.resolution_intent = outcome[:40]
    if _last_ok(calls, "send_whatsapp"):
        res.notes.append("WhatsApp message recorded only (sending is not enabled)")
    res.ndr_status = ndr.status
    await session.flush()
    audit.record(
        session,
        "agent.outcome_applied",
        brand_id=ndr.brand_id,
        resource_type="ndr_event",
        resource_id=ndr.id,
        details={"outcome": outcome, "ndr_status": ndr.status, "tools": [c.name for c in calls if c.result.ok]},
    )
    return res
