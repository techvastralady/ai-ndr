"""Live calls over Plivo: the provider, the in-process call registry and the audio bridge.

Flow of one call:
  PlivoProvider.place_call ─► Plivo Create Call (answer_url/hangup_url carry a one-time token)
  Plivo ─► POST /telephony/plivo/answer/{token} ─► <Stream> XML with our wss:// URL
  Plivo ⇄ WebSocket /telephony/plivo/stream/{token}: 8 kHz μ-law frames in, agent audio out (StreamBridge)
  Plivo ─► POST /telephony/plivo/hangup/{token} ─► the provider returns a CallResult to the scheduler / test call
The webhooks, the WebSocket and the waiting provider must run in the same process (the API server).
"""

import asyncio
import base64
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np

from app.agent.engine import DialogEngine
from app.agent.kit import get_kit
from app.agent.platform_tools import ValidatingToolExecutor
from app.core.config import Settings
from app.models.enums import CallStatus, Intent
from app.telephony.base import CallRequest, CallResult, LiveCallsBlocked
from app.telephony.plivo import PlivoClient
from app.telephony.simulated import OUTCOME_INTENT, context_from_request
from app.voice.audio import FRAME, SR, mulaw_decode, mulaw_encode, resample
from app.voice.services import ASR, TTS
from app.voice.session import Guards, VoiceCall

PLIVO_FRAME_BYTES = 160  # 20 ms of 8 kHz μ-law
SEND_EVERY_FRAMES = 5  # batch agent audio into ~100 ms playAudio messages
TOKEN_TTL_S = 15 * 60


class StreamBridge:
    """Transport-free bridge between Plivo's stream messages and a VoiceCall. Not thread-safe: one thread drives it.

    `send` receives the JSON messages for Plivo (playAudio, clearAudio, checkpoint)."""

    def __init__(self, call: VoiceCall, send: Callable[[dict[str, Any]], None]) -> None:
        self.call, self.send = call, send
        self.stream_id: str | None = None
        self.started = False
        self.finished = False  # agent done and its last audio was handed to Plivo
        self._in = bytearray()
        self._out: list[bytes] = []
        self._events_seen = 0

    def handle(self, msg: dict[str, Any]) -> list[np.ndarray]:
        """Process one message from Plivo. Returns the agent frames produced (16 kHz), useful for tests."""
        ev = msg.get("event")
        if ev == "start":
            self.stream_id = (msg.get("start") or {}).get("streamId") or msg.get("streamId")
            if not self.started:
                self.started = True
                self.call.start()
            return []
        if ev == "media" and self.started and not self.finished:
            payload = (msg.get("media") or {}).get("payload") or ""
            self._in.extend(base64.b64decode(payload))
            frames = []
            while len(self._in) >= PLIVO_FRAME_BYTES:
                chunk = bytes(self._in[:PLIVO_FRAME_BYTES])
                del self._in[:PLIVO_FRAME_BYTES]
                inbound = resample(mulaw_decode(chunk), 8000, SR)[:FRAME]
                if len(inbound) < FRAME:
                    inbound = np.pad(inbound, (0, FRAME - len(inbound)))
                frames.append(self._tick(inbound))
            return frames
        return []

    def _tick(self, inbound: np.ndarray) -> np.ndarray:
        out = self.call.tick(inbound)
        new_events = self.call.events[self._events_seen :]
        self._events_seen = len(self.call.events)
        if any(e["event"] == "barge_in" for e in new_events):
            self._out.clear()
            self.send({"event": "clearAudio", "streamId": self.stream_id})  # stop what Plivo still has queued
        if out.any():
            self._out.append(mulaw_encode(resample(out, SR, 8000)))
        if len(self._out) >= SEND_EVERY_FRAMES or (self._out and not out.any()):
            self._flush()
        if self.call.ended and not self.finished:
            self._flush()
            self.finished = True
            self.send({"event": "checkpoint", "streamId": self.stream_id, "name": "end"})
        return out

    def _flush(self) -> None:
        if not self._out:
            return
        payload = base64.b64encode(b"".join(self._out)).decode()
        self._out.clear()
        self.send(
            {"event": "playAudio", "media": {"contentType": "audio/x-mulaw", "sampleRate": 8000, "payload": payload}}
        )


@dataclass
class LiveCall:
    token: str
    request: CallRequest
    engine: DialogEngine
    call: VoiceCall
    created: float = field(default_factory=time.monotonic)
    call_uuid: str | None = None
    answered: bool = False
    hangup: dict[str, str] = field(default_factory=dict)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    stream_closed: bool = False

    def result(self) -> CallResult:
        status_raw = (self.hangup.get("CallStatus") or "").lower()
        if self.answered:
            status = CallStatus.ANSWERED
        elif status_raw == "busy":
            status = CallStatus.BUSY
        elif status_raw in ("failed",):
            status = CallStatus.FAILED
        else:
            status = CallStatus.NO_ANSWER
        if status != CallStatus.ANSWERED:
            return CallResult(status, provider_call_id=self.call_uuid)
        outcome = self.engine.facts.outcome
        transcript = [
            {k: v for k, v in x.items() if k in ("speaker", "text", "t_ms", "interrupted_at")}
            for x in self.call.transcript
        ]
        return CallResult(
            CallStatus.ANSWERED,
            provider_call_id=self.call_uuid,
            intent=OUTCOME_INTENT.get(outcome or "", Intent.UNKNOWN_INTENT),
            duration_seconds=int(round(self.call.t_ms / 1000)),
            transcript=transcript,
            agent_calls=list(self.engine.all_calls),
            outcome=outcome,
            events=self.call.events
            + [{"event": "summary", **self.call.summary(), "hangup_cause": self.hangup.get("HangupCause")}],
        )


class Registry:
    def __init__(self) -> None:
        self._calls: dict[str, LiveCall] = {}

    def add(self, lc: LiveCall) -> None:
        self._expire()
        self._calls[lc.token] = lc

    def get(self, token: str) -> LiveCall | None:
        self._expire()
        return self._calls.get(token)

    def remove(self, token: str) -> None:
        self._calls.pop(token, None)

    def _expire(self) -> None:
        cutoff = time.monotonic() - TOKEN_TTL_S
        for t in [t for t, c in self._calls.items() if c.created < cutoff]:
            del self._calls[t]


REGISTRY = Registry()


def speech_engines(voice: dict[str, Any]) -> tuple[ASR, TTS]:
    """Real speech engines for a live call. Refuses the mock voice: a real person would hear noise."""
    engine = voice.get("engine", "mock")
    if engine == "piper-hindi":
        raise LiveCallsBlocked(
            "The Piper Hindi voices have non-commercial licences: they are for listening tests "
            "only and cannot be used on calls. Choose another voice for live calls."
        )
    if engine == "plivo-koyal":
        return _koyal_engines(voice)
    if engine not in ("windows-sapi", "kokoro-english"):
        raise LiveCallsBlocked(
            "No real voice is configured for this brand (Voice Configuration): a live call needs "
            "a real TTS. On the dev PC choose 'Windows built-in voices' or 'Kokoro' (English only)."
        )
    try:
        from app.voice.services import KokoroTTS, SapiTTS, WhisperASR
    except ImportError as exc:  # pragma: no cover
        raise LiveCallsBlocked(f"Speech engines not installed: {exc}") from exc
    tts: TTS
    if engine == "kokoro-english":
        if not KokoroTTS.available():
            raise LiveCallsBlocked("The Kokoro voice is not installed on this server.")
        name = str(voice.get("voice_name") or "")
        tts = KokoroTTS(name if name in KokoroTTS.VOICES else "af_heart")
    else:
        tts = SapiTTS(voice.get("voice_name") or "Microsoft Zira Desktop", rate=int(voice.get("rate") or 0))
    from app.voice.services import LanguageTTS, english_voice

    # English lines in the natural English voice when installed; English turns use the faster Whisper base
    en = english_voice(voice) if engine != "kokoro-english" else tts
    return WhisperASR(english_model_id="Systran/faster-whisper-base"), LanguageTTS(tts, en or tts)


def _koyal_engines(voice: dict[str, Any]) -> tuple[ASR, TTS]:
    """Plan B: Hindi lines in Plivo's Koyal voice (paid), English lines in Kokoro Heart when installed (else Koyal)."""
    from app.core.config import get_settings
    from app.voice.services import KoyalTTS, LanguageTTS, WhisperASR, english_voice

    s = get_settings()
    if not s.koyal_enabled:
        raise LiveCallsBlocked(
            "The Plivo Koyal voice is paid per character and not approved yet (KOYAL_ENABLED is off)."
        )
    if not (s.plivo_auth_id and s.plivo_auth_token):
        raise LiveCallsBlocked("The Plivo Koyal voice needs PLIVO_AUTH_ID and PLIVO_AUTH_TOKEN.")
    token = s.plivo_auth_token.get_secret_value()
    hindi = KoyalTTS(s.plivo_auth_id, token, voice_id=str(voice.get("voice_name") or "") or s.koyal_voice_hi)
    english = english_voice(voice) or KoyalTTS(s.plivo_auth_id, token, voice_id=s.koyal_voice_en, language="en-IN")
    return WhisperASR(english_model_id="Systran/faster-whisper-base"), LanguageTTS(hindi, english)


class PlivoProvider:
    name = "plivo"

    def __init__(
        self,
        settings: Settings,
        *,
        client: PlivoClient | None = None,
        engines: Callable[[dict[str, Any]], tuple[ASR, TTS]] = speech_engines,
        registry: Registry = REGISTRY,
        max_wait_s: int = 420,
    ) -> None:
        if not (
            settings.plivo_auth_id
            and settings.plivo_auth_token
            and settings.plivo_from_number
            and settings.public_base_url
        ):
            raise LiveCallsBlocked(
                "Plivo is not configured (PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN, PLIVO_FROM_NUMBER, PUBLIC_BASE_URL)"
            )
        self.settings = settings
        self.client = client or PlivoClient(settings.plivo_auth_id, settings.plivo_auth_token.get_secret_value())
        self.engines, self.registry, self.max_wait_s = engines, registry, max_wait_s

    def _engine(self, request: CallRequest) -> DialogEngine:
        ctx = context_from_request(request)
        local_now = (
            datetime.fromisoformat(request.context["local_time"])
            if request.context.get("local_time")
            else datetime.now()
        )
        return DialogEngine(
            get_kit(),
            ctx,
            ValidatingToolExecutor(ctx.today),
            settings={
                **dict(request.context.get("agent_settings") or {}),
                "brand_name": str(request.context.get("brand_name") or ""),
            },
            now=local_now,
        )

    async def place_call(self, request: CallRequest) -> CallResult:
        asr, tts = self.engines(dict(request.context.get("voice") or {}))
        engine = self._engine(request)
        # Real time already includes compute: do not insert extra dead air.
        call = VoiceCall(engine, asr, tts, guards=Guards(account_compute=False, max_call_ms=240_000))
        token = secrets.token_urlsafe(24)
        lc = LiveCall(token, request, engine, call)
        self.registry.add(lc)
        base = str(self.settings.public_base_url).rstrip("/")
        try:
            lc.call_uuid = await self.client.create_call(
                from_=str(self.settings.plivo_from_number),
                to=request.to_phone,
                answer_url=f"{base}/telephony/plivo/answer/{token}",
                hangup_url=f"{base}/telephony/plivo/hangup/{token}",
                ring_timeout=30,
                time_limit=300,
            )
            try:
                await asyncio.wait_for(lc.done.wait(), timeout=self.max_wait_s)
            except TimeoutError:
                lc.call.customer_hung_up()
                lc.hangup.setdefault("CallStatus", "timeout")
            return lc.result()
        finally:
            self.registry.remove(token)


def demo_request(
    brand_id: uuid.UUID,
    to: str,
    *,
    brand_name: str,
    customer_name: str,
    language: str,
    agent_settings: dict[str, str],
    voice: dict[str, Any],
    today: date,
    local_time: datetime,
    hold_days: int,
) -> CallRequest:
    """A test call to the owner's own (allow-listed) number with a synthetic order: no customer data involved."""
    return CallRequest(
        brand_id=brand_id,
        ndr_event_id=uuid.UUID(int=0),
        to_phone=to,
        language=language,
        attempt_number=1,
        context={
            "brand_name": brand_name,
            "order_number": "TEST-0001",
            "reason_code": "N01",
            "payment_mode": "cod",
            "amount": "799",
            "customer_name": customer_name,
            "address_short": "",
            "pincode": "",
            "today": today.isoformat(),
            "local_time": local_time.isoformat(),
            "agent_settings": agent_settings,
            "voice": voice,
            "hold_days": hold_days,
        },
    )
