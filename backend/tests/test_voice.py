"""Phase 7: audio, VAD, the voice call session, the simulated customer and simulated telephony end to end."""

import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.agent.engine import DialogEngine
from app.agent.evaluation import NOON, sample_context
from app.agent.kit import get_kit
from app.agent.tools import InMemoryToolExecutor
from app.db.session import set_tenant
from app.models import AuditLog, CallAttempt, DeliveryAction, NdrEvent, OptOut
from app.models.enums import CallStatus
from app.telephony.registry import assert_call_allowed, get_provider
from app.telephony.simulated import PERSONAS, Persona, SimulatedVoiceProvider, pick_persona
from app.voice.audio import (
    FRAME,
    SR,
    Audio,
    mulaw_decode,
    mulaw_encode,
    phone_line,
    read_wav,
    rms_dbfs,
    silence,
    speech_like,
    write_wav,
)
from app.voice.customer import Line, SimulatedCustomer, cooperative, run_call
from app.voice.services import MockTTS, OracleASR, SpeechLog
from app.voice.session import Guards, VoiceCall
from app.voice.vad import EnergyVAD
from tests.conftest import Seed, login
from tests.test_ndr_flow import IST, csv_rows, import_csv, make_campaign, tick


# ---------------------------------------------------------------- audio + VAD
def test_mulaw_roundtrip_is_close() -> None:
    x = speech_like(0.5, seed=3)
    y = mulaw_decode(mulaw_encode(x))
    err = np.abs(x.astype(int) - y.astype(int))
    assert len(y) == len(x) and err.mean() < 0.03 * np.abs(x).mean() + 20


def test_wav_roundtrip_and_frames() -> None:
    a = Audio(speech_like(0.31), SR)
    b = read_wav(write_wav(a))
    assert b.sr == SR and np.array_equal(a.pcm, b.pcm)
    frames = a.frames()
    assert all(len(f) == FRAME for f in frames) and len(frames) == 16  # 0.31 s -> 15.5 -> 16 frames
    assert abs(phone_line(a).seconds - a.seconds) < 0.01


def test_vad_finds_one_utterance_and_its_end() -> None:
    vad = EnergyVAD()
    sig = np.concatenate([silence(500), speech_like(1.0, seed=5), silence(1000)])
    events = [e for f in Audio(sig).frames() for e in vad.process(f)]
    assert [e.kind for e in events] == ["start", "pause", "end"]  # pause = early recognition can start
    start, pause, end = events
    assert end.t_ms - pause.t_ms == 700 - 240 and pause.audio is not None
    assert 450 <= start.t_ms <= 700 and end.audio is not None and len(end.audio) / SR >= 1.0
    assert 1500 + 600 <= end.t_ms <= 1500 + 900  # end = end of speech + ~700 ms of quiet


def test_vad_ignores_clicks_and_forces_end_of_endless_speech() -> None:
    vad = EnergyVAD()
    click = np.concatenate([silence(300), speech_like(0.06, seed=1), silence(800)])
    assert not [e for f in Audio(click).frames() for e in vad.process(f)]
    vad = EnergyVAD()
    endless = np.concatenate([silence(300), speech_like(17.0, seed=2)])
    ends = [e for f in Audio(endless).frames() for e in vad.process(f) if e.kind == "end"]
    assert ends and ends[0].forced


# ---------------------------------------------------------------- session
def _call(lines, reason="N01", guards=None, **cust_kw):  # type: ignore[no-untyped-def]
    log = SpeechLog()
    eng = DialogEngine(get_kit(), sample_context(reason), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(eng, OracleASR(log), MockTTS(), guards=guards or Guards())
    run_call(call, SimulatedCustomer(lines, MockTTS(seed=11), log, fallback=cooperative, **cust_kw))
    return call


def test_full_voice_call_reaches_the_right_outcome() -> None:
    call = _call(["haan main hi hoon", "haan kal bhej do", "haan"])
    assert call.ended and call.end_reason == "agent_finished"
    assert call.engine.facts.outcome == "REATTEMPT_CONFIRMED"
    assert [x["speaker"] for x in call.transcript][:2] == ["agent", "customer"]
    assert 700 <= call.summary()["response_gap_ms"]["p50"] <= 720  # end-of-turn wait (+ 1 frame); mocks are instant


def test_barge_in_stops_the_agent() -> None:
    call = _call(["haan", Line("ruko ruko, parso bhejna", barge_in_after_ms=1200), "haan"])
    barge = [e for e in call.events if e["event"] == "barge_in"]
    assert len(barge) == 1 and 0 < barge[0]["heard"] < 0.6
    assert call.engine.facts.outcome == "RESCHEDULED"
    assert any("interrupted_at" in x for x in call.transcript)


def test_silence_guard_then_no_response() -> None:
    call = _call(["haan", "", ""])
    assert call.engine.facts.outcome == "NO_RESPONSE"
    assert sum(1 for x in call.transcript if x["speaker"] == "customer" and x["text"] == "") == 2


def test_max_duration_wraps_up_with_callback() -> None:
    call = _call(["haan", "hmm", "hmm", "hmm", "hmm", "hmm"], guards=Guards(max_call_ms=20_000))
    assert any(e["event"] == "max_duration" for e in call.events)
    assert call.engine.facts.outcome == "CALLBACK" and call.t_ms < 40_000


def test_noise_and_phone_line_do_not_break_turn_taking() -> None:
    call = _call(["haan ji", "haan kal bhej do", "haan"], snr_db=10.0)
    assert call.engine.facts.outcome == "REATTEMPT_CONFIRMED"


def test_dead_air_counts_compute_time() -> None:
    class SlowASR(OracleASR):
        def transcribe(self, audio, language, *, window_ms=None):  # type: ignore[no-untyped-def]
            r = super().transcribe(audio, language, window_ms=window_ms)
            r.latency_s = 1.5
            return r

    log = SpeechLog()
    eng = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(eng, SlowASR(log), MockTTS())
    run_call(call, SimulatedCustomer(["haan", "haan kal bhej do", "haan"], MockTTS(seed=2), log))
    # Recognition starts at the 240 ms pause, so the answer comes ~240 + 1500 ms after the customer stops ...
    assert all(240 + 1500 <= g <= 240 + 1500 + 100 for g in call.answer_gaps_ms)
    # ... and a filler fills the wait right after the 700 ms end-of-turn check
    fillers = [e for e in call.events if e["event"] == "filler"]
    assert fillers and min(call.turn_gaps_ms) <= 700 + 150 + 40
    assert call.engine.facts.outcome == "REATTEMPT_CONFIRMED"


# ---------------------------------------------------------------- simulated telephony
def _next_workday_11() -> datetime:
    """Tomorrow (skipping Sunday) 11:00 IST: close to the real today, which the mock courier checks dates against."""
    d = datetime.now(IST).date() + timedelta(days=1)
    if d.weekday() == 6:
        d += timedelta(days=1)
    return datetime(d.year, d.month, d.day, 11, 0, tzinfo=IST).astimezone(UTC)


NEXT_WORKDAY_11 = _next_workday_11()


def test_personas_are_deterministic_and_weights_add_up() -> None:
    assert sum(w for w, _ in PERSONAS) == 1000
    assert pick_persona("+915555500001", 1) == pick_persona("+915555500001", 1)


def test_simulated_provider_is_never_a_live_call(settings) -> None:  # type: ignore[no-untyped-def]
    settings.telephony_provider = "simulated"
    p = get_provider(settings)
    assert p.name == "simulated"
    from app.telephony.base import CallRequest

    assert_call_allowed(settings, p, CallRequest(uuid.uuid4(), uuid.uuid4(), "+10000000000", "hi", 1))  # no raise


async def _run_one(app: FastAPI, client: AsyncClient, seed: Seed, persona: Persona) -> tuple[dict, list]:  # type: ignore[type-arg]
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    r = await client.post(
        f"/brands/{a}/integrations",
        headers=h,
        json={"provider": "mock", "name": "Mock courier", "settings": {"default_for_actions": True}},
    )
    assert r.status_code == 201
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    provider = SimulatedVoiceProvider({"+915555500000": persona})
    report = await tick(app, a, cid, provider, NEXT_WORKDAY_11)  # type: ignore[arg-type]
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    detail = (await client.get(f"/brands/{a}/ndr-events/{n['id']}", headers=h)).json()
    return {"report": report, "ndr": n, "detail": detail}, []


async def test_end_to_end_voice_call_saves_outcome_and_audit_trail(
    app: FastAPI, client: AsyncClient, seed: Seed
) -> None:
    """Phase 7 'done when': a simulated call produces a correct outcome and an audit trail end to end."""
    out, _ = await _run_one(app, client, seed, Persona("t", ["haan ji", "kal nahi, parso bhejna", "haan"]))
    assert out["report"].answered == 1
    n, detail = out["ndr"], out["detail"]
    assert n["resolution_intent"] == "RESCHEDULED" and n["status"] == "resolved"  # mock courier CONFIRMED
    [act] = detail["actions"]
    assert act["action_type"] == "reschedule" and act["requested_via"] == "call" and act["status"] == "confirmed"
    [call] = detail["calls"]
    assert call["provider"] == "simulated" and call["status"] == CallStatus.ANSWERED.value
    assert call["intent"] == "RESCHEDULE_DELIVERY" and call["duration_seconds"] > 10
    assert [t["speaker"] for t in call["transcript"]][:2] == ["agent", "customer"]
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        attempt = (await s.execute(select(CallAttempt))).scalar_one()
        assert attempt.outcome == "RESCHEDULED" and attempt.actual_reason_code == "N07"  # asked for another day
        assert attempt.reattempt_date is not None and attempt.summary
        actions = {a.action for a in (await s.execute(select(AuditLog))).scalars()}
        assert {"call.completed", "agent.outcome_applied", "ndr.action_requested"} <= actions


async def test_voice_call_cancel_is_escalated_not_auto_returned(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    out, _ = await _run_one(
        app, client, seed, Persona("c", ["haan", "mujhe nahi chahiye ab", "bas cancel karo", "haan"])
    )
    assert out["ndr"]["status"] == "escalated" and out["ndr"]["resolution_intent"] == "CANCEL_RTO"
    assert out["detail"]["actions"] == []  # the brand decides on returns


async def test_voice_call_do_not_call_opts_out(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    out, _ = await _run_one(app, client, seed, Persona("d", ["haan", "dobara call mat karna"]))
    assert out["ndr"]["status"] == "cancelled"
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        assert len((await s.execute(select(OptOut))).scalars().all()) == 1
        assert (await s.execute(select(CallAttempt))).scalar_one().outcome == "DO_NOT_CALL"


async def test_voice_callback_schedules_retry(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    out, _ = await _run_one(
        app, client, seed, Persona("cb", ["haan", "abhi busy hoon, shaam ko call karna", "shaam ko"])
    )
    assert out["ndr"]["status"] == "queued" and out["report"].retry_scheduled == 1
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        ndr = (await s.execute(select(NdrEvent))).scalar_one()
        assert not (await s.execute(select(DeliveryAction))).scalars().all() and ndr.resolution_intent == "CALLBACK"


@pytest.mark.parametrize("status", [CallStatus.NO_ANSWER, CallStatus.BUSY])
async def test_unanswered_simulated_calls_retry(
    app: FastAPI, client: AsyncClient, seed: Seed, status: CallStatus
) -> None:
    out, _ = await _run_one(app, client, seed, Persona("x", status=status))
    assert out["report"].retry_scheduled == 1 and out["detail"]["calls"][0]["status"] == status.value


def test_agent_audio_is_actually_audible() -> None:
    call = _call(["haan"])
    assert rms_dbfs(MockTTS().synthesize("namaste", "hi").pcm) > -30 and call.t_ms > 0


# ---------------------------------------------------------------- API: call history, summary, microphone
async def test_calls_api_lists_outcomes_and_summary(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _run_one(app, client, seed, Persona("t", ["haan ji", "kal nahi, parso bhejna", "haan"]))
    h = await login(client, "analyst-a@example.com")  # calls:view, no manage rights
    [c] = (await client.get(f"/brands/{seed.brand_a.id}/calls", headers=h)).json()
    assert c["outcome"] == "RESCHEDULED" and c["order_number"] and c["to_phone_masked"].startswith("+91")
    assert "*" in c["to_phone_masked"] and c["transcript"]
    s = (await client.get(f"/brands/{seed.brand_a.id}/calls/summary", headers=h)).json()
    assert s["answered"] == 1 and s["outcomes"] == {"RESCHEDULED": 1} and s["courier_reasons"] == {"N01": 1}
    assert s["reason_mismatch"] == 1  # courier said "not available", customer asked for another day
    assert (await client.get(f"/brands/{seed.brand_a.id}/calls?outcome=CALLBACK", headers=h)).json() == []
    hb = await login(client, "admin-b@example.com")
    assert (await client.get(f"/brands/{seed.brand_b.id}/calls", headers=hb)).json() == []


async def test_simulator_microphone_turn(client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    from app.api import agent as agent_api
    from app.voice.services import ASRResult

    class FakeASR:
        def transcribe(self, audio, language, *, window_ms=None):  # type: ignore[no-untyped-def]
            assert audio.sr == SR and audio.seconds > 0.5
            return ASRResult("haan kal bhej do", 0.01, language)

    monkeypatch.setattr(agent_api, "_ASR", FakeASR())
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    sid = (
        await client.post(f"/brands/{a}/agent/sessions", headers=h, json={"scenario": {"identity_confirmed": True}})
    ).json()["session_id"]
    wav = write_wav(Audio(speech_like(1.0), SR))
    r = await client.post(
        f"/brands/{a}/agent/sessions/{sid}/audio", headers=h, files={"file": ("rec.wav", wav, "audio/wav")}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["heard"] == "haan kal bhej do" and body["turn"]["pending"] == "confirm"
    big = b"\0" * (agent_api.MAX_AUDIO_BYTES + 10)
    r = await client.post(
        f"/brands/{a}/agent/sessions/{sid}/audio", headers=h, files={"file": ("rec.wav", big, "audio/wav")}
    )
    assert r.status_code == 400


# ---------------------------------------------------------------- speed: early ASR, sentence by sentence, fillers
def test_split_sentences_keeps_short_pieces_together() -> None:
    from app.voice.session import split_sentences

    assert split_sentences("Okay. We will deliver on Friday. Is that correct?") == [
        "Okay. We will deliver on Friday.",
        "Is that correct?",
    ]
    assert split_sentences("Ji. Dhanyavaad.") == ["Ji. Dhanyavaad."]
    assert split_sentences("जी। हम कल भेजेंगे। ठीक है?") == ["जी। हम कल भेजेंगे। ठीक है?"]


def test_first_sentence_plays_before_the_rest_is_synthesised() -> None:
    import time as _t

    class SlowTTS(MockTTS):
        def synthesize(self, text, language):  # type: ignore[no-untyped-def]
            _t.sleep(0.15)  # every sentence costs 150 ms to make
            return super().synthesize(text, language)

    log = SpeechLog()
    eng = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(eng, OracleASR(log), SlowTTS(), guards=Guards(fillers=False))
    run_call(call, SimulatedCustomer(["haan main hi hoon", "haan kal bhej do", "haan"], MockTTS(seed=2), log))
    multi = [x["text"] for x in call.transcript if x["speaker"] == "agent" and len(x["text"]) > 60]
    assert multi  # replies with several sentences exist
    # the customer waits for ONE sentence (~150 ms), never for the whole reply
    assert max(call.answer_gaps_ms) < 700 + 150 + 120
    assert call.engine.facts.outcome == "REATTEMPT_CONFIRMED"


def test_live_mode_runs_jobs_on_threads_and_plays_a_filler() -> None:
    import time as _t

    class SlowASR(OracleASR):
        def transcribe(self, audio, language, *, window_ms=None):  # type: ignore[no-untyped-def]
            _t.sleep(0.05)
            return super().transcribe(audio, language, window_ms=window_ms)

    class Pacer(SimulatedCustomer):  # a real line delivers one frame every 20 ms; be quicker but not instant
        def frame(self, t_ms, agent_frame, agent_text):  # type: ignore[no-untyped-def]
            _t.sleep(0.0005)
            return super().frame(t_ms, agent_frame, agent_text)

    log = SpeechLog()
    eng = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(eng, SlowASR(log), MockTTS(), guards=Guards(account_compute=False, filler_after_ms=0))
    run_call(call, Pacer(["haan main hi hoon", "haan kal bhej do please", "haan ji sahi hai"], MockTTS(seed=2), log))
    assert call.ended and call.engine.facts.outcome == "REATTEMPT_CONFIRMED"
    assert any(e["event"] == "filler" for e in call.events)
    assert [x["speaker"] for x in call.transcript][:2] == ["agent", "customer"]


def test_each_turn_counts_one_first_sound_and_one_answer() -> None:
    class SlowASR(OracleASR):
        def transcribe(self, audio, language, *, window_ms=None):  # type: ignore[no-untyped-def]
            r = super().transcribe(audio, language, window_ms=window_ms)
            r.latency_s = 1.5
            return r

    log = SpeechLog()
    eng = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(eng, SlowASR(log), MockTTS())
    lines = ["haan main hi hoon", "haan kal bhej do", "haan ji sahi hai"]
    run_call(call, SimulatedCustomer(lines, MockTTS(seed=2), log))
    turns = sum(1 for x in call.transcript if x["speaker"] == "customer")
    assert len(call.turn_gaps_ms) == len(call.answer_gaps_ms) == turns
    assert all(s <= a for s, a in zip(call.turn_gaps_ms, call.answer_gaps_ms, strict=True))
