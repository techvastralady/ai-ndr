"""Call simulator: talk to the NDR conversation agent by text, in a sandbox.

Sandbox means the agent's tools are checked and recorded but NOTHING is applied: no courier request, no opt-out,
no WhatsApp, no call. Sessions live in this process's memory for 30 minutes (dev tool; one worker is enough).
"""

import asyncio
import secrets
import tempfile
import threading
import time as _time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from pydantic import BaseModel, Field

from app.agent.engine import CallContext, DialogEngine, reattempt_window
from app.agent.evaluation import BLIND_FIRST_RUNS, evaluate
from app.agent.kit import get_kit
from app.agent.platform_tools import ValidatingToolExecutor
from app.agent.reasons import reason_code_for
from app.api.deps import BrandContext, SessionDep, brand_access
from app.core.errors import AppError, NotFound
from app.core.rbac import Permission
from app.models import Brand, NdrEvent
from app.services import brand_settings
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
    bs = await brand_settings.get_or_create(session, brand.id)
    await session.commit()
    eff = brand_settings.effective_agent_settings(brand, bs, get_kit().settings)
    if ctx_kw["language"] == "English" and "en" not in brand_settings.enabled_languages(brand, bs):
        ctx_kw["language"] = "Hinglish"  # English is not enabled for this brand
    ctx_kw["max_attempts"] = brand_settings.max_attempts(eff)
    today = now.date()
    window = reattempt_window(today, brand_settings.hold_days(eff), sunday_delivery=eff.get("sunday_delivery") == "Yes")
    cc = CallContext(
        awb=awb,
        city="",
        today=today,
        earliest_date=window[0],
        latest_date=window[1],
        **ctx_kw,
    )
    eng = DialogEngine(
        get_kit(),
        cc,
        ValidatingToolExecutor(today),
        settings=eff,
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


_ASR: Any = None
_ASR_LOCK = threading.Lock()
MAX_AUDIO_BYTES = 3 * 1024 * 1024


def _speech_recognizer() -> Any:
    """The local Whisper model (already-approved weights), loaded once. Needs the optional 'bench' extra."""
    global _ASR
    with _ASR_LOCK:
        if _ASR is None:
            try:
                from app.voice.services import WhisperASR

                # Hindi: NDR_ASR_MODEL (e.g. the owner's fine-tuned model) or Whisper small; English: Whisper base
                asr = WhisperASR(english_model_id="Systran/faster-whisper-base")
                asr.load()
            except ImportError as exc:
                raise AppError(
                    "Speech recognition is not installed on this server (pip install -e '.[bench]')"
                ) from exc
            _ASR = asr
        return _ASR


def _transcribe_upload(data: bytes, suffix: str, language: str) -> tuple[str, float, str | None]:
    import numpy as np

    from app.lab.audio import decode_pcm16k
    from app.voice.audio import Audio

    with tempfile.TemporaryDirectory() as d:  # the recording is deleted as soon as it is transcribed
        path = Path(d) / f"rec{suffix}"
        path.write_bytes(data)
        pcm = decode_pcm16k(path, max_seconds=20)
    if not pcm:
        raise AppError("Could not read that recording")
    res = _speech_recognizer().transcribe(Audio(np.frombuffer(pcm, dtype=np.int16).copy()), language)
    return res.text, res.latency_s, res.note


@router.post("/sessions/{session_id}/audio")
async def send_audio(session_id: str, ctx: Lab, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    """Speak instead of typing: the recording is transcribed by the local Whisper model, then sent as a turn.

    Nothing is stored. Hindi recognition by this model is poor (see AI_MODEL_EVALUATION.md); English works."""
    sim = STORE.get(ctx.brand_id, session_id)
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise AppError("Recording too long (max ~20 seconds)")
    suffix = Path(file.filename or "rec.webm").suffix[:6] or ".webm"
    lang = "en" if sim.engine.lang == "English" else "hi"
    text, latency, note = await asyncio.to_thread(_transcribe_upload, data, suffix, lang)
    turn = sim.engine.turn(text)
    return {
        **_out(session_id, sim, turn.as_dict()),
        "heard": text,
        "asr_latency_s": round(latency, 2),
        "asr_note": note,
    }


_TTS_CACHE: dict[tuple[str, str, int], Any] = {}


def server_tts(voice: dict[str, Any], language: str = "hi") -> Any:
    """The voice for this language, if it runs on this server. English uses the natural Kokoro voice (Heart) when it
    is installed, whatever the brand's main voice is; otherwise the brand's chosen voice. None = browser voice."""
    if language == "en":
        from app.voice.services import english_voice

        key_en = ("english", str(voice.get("english_voice") or "af_heart"), 0)
        if key_en not in _TTS_CACHE:
            _TTS_CACHE[key_en] = english_voice(voice)
        if _TTS_CACHE[key_en] is not None:
            return _TTS_CACHE[key_en]
    engine = voice.get("engine", "mock")
    name = str(voice.get("voice_name") or "")
    key = (engine, name, int(voice.get("rate") or 0))
    if key in _TTS_CACHE:
        return _TTS_CACHE[key]
    from app.voice.services import KokoroTTS, PiperTTS, SapiTTS

    tts: Any = None
    if engine == "piper-hindi":
        pick = name if name in PiperTTS.VOICES else "priyamvada"
        tts = PiperTTS(pick) if PiperTTS.available(voice=pick) else None
    elif engine == "kokoro-english":
        pick = name if name in KokoroTTS.VOICES else "af_heart"
        tts = KokoroTTS(pick) if KokoroTTS.available() else None
    elif engine == "windows-sapi":
        try:
            tts = SapiTTS(name or "Microsoft Zira Desktop", rate=key[2])
        except RuntimeError:
            tts = None
    _TTS_CACHE[key] = tts
    return tts


@router.get("/sessions/{session_id}/speech/{index}")
async def agent_speech(session_id: str, index: int, ctx: Lab, session: SessionDep) -> Response:
    """WAV of agent line number `index` (0 = first agent line) in the brand's server voice.

    404 when the brand's voice is not a server voice: the dashboard then uses a voice on the user's computer."""
    sim = STORE.get(ctx.brand_id, session_id)
    lines = [x["text"] for x in sim.engine.transcript if x["speaker"] == "agent" and x["text"]]
    if not 0 <= index < len(lines):
        raise NotFound("No such agent line")
    bs = await brand_settings.get_or_create(session, ctx.brand_id)
    await session.commit()
    lang = "en" if sim.engine.lang == "English" else "hi"
    tts = server_tts(dict(bs.voice or {}), lang)
    if tts is None:
        raise NotFound("This brand's voice does not run on the server")
    from app.voice.audio import write_wav

    audio = await asyncio.to_thread(tts.synthesize, lines[index], lang)
    return Response(write_wav(audio), media_type="audio/wav", headers={"Cache-Control": "no-store"})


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
