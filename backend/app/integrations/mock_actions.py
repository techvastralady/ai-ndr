"""Deterministic simulation of courier/OMS responses, used in mock mode and tests.

Rules (documented so behaviour is predictable):
- reattempt, rto, update_phone: confirmed
- reschedule: confirmed if the date is 1-7 days ahead and not a Sunday, else rejected
- update_address: confirmed if the pincode is 6 digits, else rejected
- cancel: confirmed (refund handling stays with the brand)
"""

import hashlib
from datetime import date, timedelta

from app.integrations.schemas import ActionRequest, ActionResult
from app.models.enums import ActionStatus, ActionType


def _ref(request: ActionRequest, provider: str) -> str:
    h = hashlib.sha256(f"{provider}:{request.order_external_id}:{request.action_type}".encode()).hexdigest()
    return f"MOCK-{h[:10].upper()}"


def simulate_action(request: ActionRequest, *, provider: str, today: date | None = None) -> ActionResult:
    today = today or date.today()
    t = request.action_type
    if t == ActionType.RESCHEDULE:
        d = request.preferred_date
        if d is None:
            return ActionResult(status=ActionStatus.REJECTED, message="Reschedule needs a date")
        if not (today + timedelta(days=1) <= d <= today + timedelta(days=7)):
            return ActionResult(status=ActionStatus.REJECTED, message="Date must be 1-7 days from today")
        if d.weekday() == 6:
            return ActionResult(status=ActionStatus.REJECTED, message="Courier does not deliver on Sundays")
        return ActionResult(
            status=ActionStatus.CONFIRMED,
            message=f"[mock] Delivery rescheduled to {d.isoformat()}",
            external_ref=_ref(request, provider),
        )
    if t == ActionType.UPDATE_ADDRESS:
        pin = (request.new_address.pincode if request.new_address else "").strip()
        if not (len(pin) == 6 and pin.isdigit()):
            return ActionResult(status=ActionStatus.REJECTED, message="A valid 6-digit pincode is required")
        return ActionResult(
            status=ActionStatus.CONFIRMED,
            message="[mock] Address updated",
            external_ref=_ref(request, provider),
        )
    labels = {
        ActionType.REATTEMPT: "Re-attempt scheduled for next delivery run",
        ActionType.RTO: "Marked for return to origin",
        ActionType.UPDATE_PHONE: "Phone number updated",
        ActionType.CANCEL: "Cancellation recorded",
    }
    return ActionResult(
        status=ActionStatus.CONFIRMED, message=f"[mock] {labels[t]}", external_ref=_ref(request, provider)
    )
