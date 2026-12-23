"""Simulated voice telephony: every call runs through the full voice pipeline with a simulated customer.

audio frames ─► VAD ─► ASR ─► conversation agent (owner's kit) ─► TTS ─► audio frames, on a virtual clock.
Never touches a phone network. Customers are synthetic personas chosen deterministically from the phone number
(or given explicitly in tests). Default speech engines are test doubles (OracleASR + MockTTS), so this measures the
pipeline and the agent, not recognition quality; pass real engines to include that.
"""

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.agent.engine import CallContext, DialogEngine, reattempt_window
from app.agent.kit import get_kit
from app.agent.platform_tools import ValidatingToolExecutor
from app.models.enums import CallStatus, Intent
from app.telephony.base import CallRequest, CallResult
from app.voice.customer import Line, SimulatedCustomer, cooperative, run_call
from app.voice.services import ASR, TTS, MockTTS, OracleASR, SpeechLog
from app.voice.session import Guards, VoiceCall


@dataclass
class Persona:
    name: str
    lines: list[Line | str] = field(default_factory=list)
    status: CallStatus = CallStatus.ANSWERED
    snr_db: float | None = None


PERSONAS: list[tuple[int, Persona]] = [  # weight per mille
    (300, Persona("no_answer", status=CallStatus.NO_ANSWER)),
    (80, Persona("busy", status=CallStatus.BUSY)),
    (150, Persona("tomorrow", ["haan ji", "haan kal bhej do", "haan"])),
    (120, Persona("reschedule", ["haan bol raha hoon", "kal nahi, parso bhejna shaam ko", "haan sahi hai"])),
    (60, Persona("interrupts", ["haan", Line("ruko ruko, parso bhejna", barge_in_after_ms=1200), "haan"])),
    (70, Persona("address", ["haan", "address galat hai", "flat 12", "MG road", "Hanuman mandir ke paas", "haan"])),
    (60, Persona("callback", ["haan", "abhi busy hoon, shaam ko call karna", "shaam ko saat baje"])),
    (50, Persona("cancel", ["haan", "mujhe nahi chahiye ab", "bas cancel karo", "haan"])),
    (40, Persona("human", ["haan", "mujhe kisi insaan se baat karni hai"])),
    (30, Persona("do_not_call", ["haan", "dobara call mat karna"])),
    (20, Persona("silent", ["", ""])),
    (20, Persona("noisy_tomorrow", ["haan ji", "haan kal bhej do", "haan"], snr_db=10.0)),
]

OUTCOME_INTENT = {
    "REATTEMPT_CONFIRMED": Intent.CUSTOMER_CONFIRMED_DELIVERY,
    "PREPAID_LINK_SENT": Intent.CUSTOMER_CONFIRMED_DELIVERY,
    "RESCHEDULED": Intent.RESCHEDULE_DELIVERY,
    "REATTEMPT_ADDRESS_UPDATED": Intent.ADDRESS_ISSUE,
    "REATTEMPT_PHONE_UPDATED": Intent.CUSTOMER_CONFIRMED_DELIVERY,
    "CANCEL_RTO": Intent.CUSTOMER_CANCEL_REQUEST,
    "ORDER_DENIED": Intent.DELIVERY_REFUSED,
    "ALREADY_DELIVERED": Intent.ALREADY_DELIVERED,
    "HUMAN_TRANSFER": Intent.HUMAN_AGENT_REQUIRED,
    "CALLBACK": Intent.REQUEST_CALLBACK,
    "NO_RESPONSE": Intent.CUSTOMER_UNAVAILABLE,
}


def pick_persona(phone: str, attempt: int) -> Persona:
    b = int(hashlib.sha256(f"sim:{phone}:{attempt}".encode()).hexdigest()[:8], 16) % 1000
    acc = 0
    for w, p in PERSONAS:
        acc += w
        if b < acc:
            return p
    return PERSONAS[-1][1]


def context_from_request(req: CallRequest) -> CallContext:
    c = req.context
    today = date.fromisoformat(c["today"]) if c.get("today") else date.today()
    sunday = str((c.get("agent_settings") or {}).get("sunday_delivery", "No")) == "Yes"
    earliest, latest = reattempt_window(today, int(c.get("hold_days") or 3), sunday_delivery=sunday)
    return CallContext(
        awb=str(c.get("awb") or c.get("order_number") or "NA"),
        customer_name=(str(c.get("customer_name") or "").split() or ["ji"])[0],
        ndr_reason_code=str(c.get("reason_code") or "N00"),
        product_name=str(c.get("product_name") or ""),
        payment_mode="COD" if str(c.get("payment_mode", "")).lower() == "cod" else "Prepaid",
        amount=int(float(c.get("amount") or 0)),
        address_short=str(c.get("address_short") or "")[:60],
        pincode=str(c.get("pincode") or ""),
        city=str(c.get("city") or ""),
        attempt_count=int(c.get("ndr_attempt") or 1),
        max_attempts=int(c.get("max_attempts") or 3),
        language="English" if req.language == "en" else "Hinglish",
        today=today,
        earliest_date=earliest,
        latest_date=latest,
    )


class SimulatedVoiceProvider:
    name = "simulated"

    def __init__(
        self,
        personas: dict[str, Persona] | None = None,
        *,
        asr_factory: Callable[[SpeechLog], ASR] | None = None,
        tts: TTS | None = None,
        customer_tts: TTS | None = None,
        guards: Guards | None = None,
    ) -> None:
        self.personas = personas or {}
        self.asr_factory = asr_factory or (lambda log: OracleASR(log))
        self.tts = tts or MockTTS()
        self.customer_tts = customer_tts or MockTTS(seed=7)
        self.guards = guards or Guards()

    async def place_call(self, request: CallRequest) -> CallResult:
        persona = self.personas.get(request.to_phone) or pick_persona(request.to_phone, request.attempt_number)
        call_id = f"SIM-{uuid.uuid4().hex[:10]}"
        if persona.status != CallStatus.ANSWERED:
            return CallResult(persona.status, provider_call_id=call_id)
        return await asyncio.to_thread(self._run, request, persona, call_id)

    def _run(self, request: CallRequest, persona: Persona, call_id: str) -> CallResult:
        ctx = context_from_request(request)
        local_now = (
            datetime.fromisoformat(request.context["local_time"])
            if request.context.get("local_time")
            else datetime.combine(ctx.today, datetime.now().time())
        )
        engine = DialogEngine(
            get_kit(),
            ctx,
            ValidatingToolExecutor(ctx.today),
            settings={
                **dict(request.context.get("agent_settings") or {}),
                "brand_name": str(request.context.get("brand_name") or ""),
            },
            now=local_now,
        )
        log = SpeechLog()
        call = VoiceCall(engine, self.asr_factory(log), self.tts, guards=self.guards)
        customer = SimulatedCustomer(
            persona.lines,
            self.customer_tts,
            log,
            language=request.language,
            snr_db=persona.snr_db,
            fallback=cooperative,
        )
        run_call(call, customer)
        transcript: list[dict[str, Any]] = [
            {k: v for k, v in x.items() if k in ("speaker", "text", "t_ms", "interrupted_at")} for x in call.transcript
        ]
        outcome = engine.facts.outcome
        return CallResult(
            CallStatus.ANSWERED,
            provider_call_id=call_id,
            intent=OUTCOME_INTENT.get(outcome or "", Intent.UNKNOWN_INTENT),
            duration_seconds=int(round(call.t_ms / 1000)),
            transcript=transcript,
            agent_calls=list(engine.all_calls),
            outcome=outcome,
            events=call.events + [{"event": "summary", "persona": persona.name, **call.summary()}],
        )
