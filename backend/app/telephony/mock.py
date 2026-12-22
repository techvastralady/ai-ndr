"""Mock telephony provider: simulates whole calls deterministically. Never contacts a real network."""

import hashlib
from datetime import date, timedelta

from app.models.enums import CallStatus, Intent
from app.telephony.base import CallRequest, CallResult

# Weighted outcome table (per mille). Deterministic per (phone, attempt) so retries behave reproducibly.
_OUTCOMES: list[tuple[int, CallStatus, Intent | None]] = [
    (350, CallStatus.NO_ANSWER, None),
    (100, CallStatus.BUSY, None),
    (165, CallStatus.ANSWERED, Intent.RESCHEDULE_DELIVERY),
    (165, CallStatus.ANSWERED, Intent.CUSTOMER_CONFIRMED_DELIVERY),
    (50, CallStatus.ANSWERED, Intent.DELIVERY_REFUSED),
    (50, CallStatus.ANSWERED, Intent.ADDRESS_ISSUE),
    (40, CallStatus.ANSWERED, Intent.REQUEST_CALLBACK),
    (30, CallStatus.ANSWERED, Intent.CUSTOMER_CANCEL_REQUEST),
    (25, CallStatus.ANSWERED, Intent.HUMAN_AGENT_REQUIRED),
    (25, CallStatus.ANSWERED, Intent.UNKNOWN_INTENT),
]

_LINES: dict[Intent, str] = {
    Intent.RESCHEDULE_DELIVERY: "Kal bhej dena.",
    Intent.CUSTOMER_CONFIRMED_DELIVERY: "Haan, phir se bhej do, main ghar pe hoon.",
    Intent.DELIVERY_REFUSED: "Mujhe nahi chahiye, cancel kar do.",
    Intent.ADDRESS_ISSUE: "Address galat likha hai, landmark add karna hai.",
    Intent.REQUEST_CALLBACK: "Abhi busy hoon, shaam ko call karna.",
    Intent.CUSTOMER_CANCEL_REQUEST: "Order cancel karna hai.",
    Intent.HUMAN_AGENT_REQUIRED: "Kisi insaan se baat karao.",
    Intent.UNKNOWN_INTENT: "Hmm... kya?",
}


def _bucket(phone: str, attempt: int) -> int:
    return int(hashlib.sha256(f"{phone}:{attempt}".encode()).hexdigest()[:8], 16) % 1000


def _next_weekday(start: date, days: int) -> date:
    d = start + timedelta(days=days)
    return d + timedelta(days=1) if d.weekday() == 6 else d


class MockTelephonyProvider:
    name = "mock"

    def __init__(self, script: dict[str, list[CallResult]] | None = None, today: date | None = None) -> None:
        # Optional fixed script per phone number (tests): results are popped in order.
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.today = today
        self.calls: list[CallRequest] = []

    async def place_call(self, request: CallRequest) -> CallResult:
        self.calls.append(request)
        call_id = (
            f"MOCKCALL-{hashlib.sha256(f'{request.ndr_event_id}:{request.attempt_number}'.encode()).hexdigest()[:12]}"
        )
        if self.script.get(request.to_phone):
            result = self.script[request.to_phone].pop(0)
            result.provider_call_id = result.provider_call_id or call_id
            return result
        b = _bucket(request.to_phone, request.attempt_number)
        acc = 0
        status, intent = CallStatus.NO_ANSWER, None
        for weight, s, i in _OUTCOMES:
            acc += weight
            if b < acc:
                status, intent = s, i
                break
        if status != CallStatus.ANSWERED or intent is None:
            return CallResult(status=status, provider_call_id=call_id)
        today = self.today or date.today()
        brand = request.context.get("brand_name", "the store")
        order_no = request.context.get("order_number", "")
        transcript = [
            {
                "speaker": "agent",
                "text": f"Namaste, main {brand} ki taraf se order {order_no} ke baare mein call kar "
                "rahi hoon. Delivery nahi ho payi. Kya hum dobara delivery karein?",
            },
            {"speaker": "customer", "text": _LINES[intent]},
        ]
        return CallResult(
            status=status,
            provider_call_id=call_id,
            intent=intent,
            confidence=0.9 if intent not in (Intent.UNKNOWN_INTENT,) else 0.3,
            preferred_date=_next_weekday(today, 1) if intent == Intent.RESCHEDULE_DELIVERY else None,
            duration_seconds=35 + b % 60,
            transcript=transcript,
        )
