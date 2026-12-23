"""Run simulated voice calls end to end and measure them.

    python -m app.voice.demo                 # mock audio (fast): pipeline + agent only
    python -m app.voice.demo --real          # Windows voices (English) + real Whisper ASR on this PC
    python -m app.voice.demo --real --out ../ai_lab/benchmarks/results/voice_e2e_cpu.json --record DIR

--real uses the already-approved faster-whisper-small weights and Windows' built-in English voices (Zira, female, for
the agent; David for the customer). No Hindi voice is installed on this PC, so real-audio runs are English only.
"""

import argparse
import json
import platform
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.agent.engine import DialogEngine
from app.agent.evaluation import NOON, sample_context
from app.agent.kit import get_kit
from app.agent.platform_tools import ValidatingToolExecutor
from app.lab.bench.metrics import wer
from app.voice.audio import FRAME, SR, Audio, write_wav
from app.voice.customer import Line, SimulatedCustomer, cooperative
from app.voice.services import ASR, TTS, MockTTS, OracleASR, SpeechLog
from app.voice.session import VoiceCall

SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "en_tomorrow",
        "lines": ["yes speaking", "please deliver it tomorrow", "yes that's right"],
        "expected": "REATTEMPT_CONFIRMED",
    },
    {"id": "en_friday", "lines": ["yes", "not tomorrow, deliver on friday please", "yes"], "expected": "RESCHEDULED"},
    {
        "id": "en_cancel",
        "lines": ["yes", "I don't want it anymore", "I found it cheaper somewhere else", "yes cancel it"],
        "expected": "CANCEL_RTO",
    },
    {
        "id": "en_callback",
        "lines": ["yes", "I'm in a meeting, call me in the evening", "around six"],
        "expected": "CALLBACK",
    },
    {
        "id": "en_interrupt",
        "lines": ["yes", Line("wait, deliver it on thursday", barge_in_after_ms=1500), "yes"],
        "expected": "RESCHEDULED",
    },
]


HINDI_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "hi_parso",
        "lines": ["haan ji boliye", "kal nahi, parso bhejna shaam ko", "haan sahi hai"],
        "expected": "RESCHEDULED",
    },
    {
        "id": "hi_address",
        "lines": ["haan", "address galat hai", "flat 12", "MG road", "Hanuman mandir ke paas", "haan"],
        "expected": "REATTEMPT_ADDRESS_UPDATED",
    },
    {
        "id": "hi_interrupt",
        "lines": ["haan", Line("ruko ruko, parso bhejna", barge_in_after_ms=1500), "haan"],
        "expected": "RESCHEDULED",
    },
]


class _LoggingASR:
    """Wraps an ASR to keep (what was said, what was heard, latency) per customer turn."""

    def __init__(self, inner: ASR, log: SpeechLog) -> None:
        self.inner, self.log, self.name = inner, log, inner.name
        self.turns: list[dict[str, Any]] = []

    def transcribe(self, audio: Audio, language: str | None, *, window_ms: tuple[int, int] | None = None) -> Any:
        r = self.inner.transcribe(audio, language, window_ms=window_ms)
        said = self.log.between(*window_ms) if window_ms else ""
        self.turns.append(
            {
                "said": said,
                "heard": r.text,
                "latency_s": round(r.latency_s, 3),
                "audio_s": audio.seconds,
                "wer": wer(said, r.text) if said else None,
                "note": r.note,
            }
        )
        return r


def run_scenario(
    sc: dict[str, Any],
    *,
    asr: ASR | None,
    agent_tts: TTS,
    customer_tts: TTS,
    record: Path | None = None,
    language: str = "English",
) -> dict[str, Any]:
    ctx = sample_context("N01")
    ctx.language = language
    engine = DialogEngine(
        get_kit(), ctx, ValidatingToolExecutor(ctx.today), settings={"brand_name": "Demo Store"}, now=NOON
    )
    log = SpeechLog()
    lasr = _LoggingASR(asr or OracleASR(log), log)
    call = VoiceCall(engine, lasr, agent_tts)
    customer = SimulatedCustomer(
        sc["lines"], customer_tts, log, language="en" if language == "English" else "hi", fallback=cooperative
    )
    left: list[np.ndarray] = []
    right: list[np.ndarray] = []
    t0 = time.perf_counter()
    call.start()
    agent_frame = np.zeros(FRAME, dtype=np.int16)
    while not call.ended and call.t_ms < 600_000:
        last_agent = next((x["text"] for x in reversed(call.transcript) if x["speaker"] == "agent"), "")
        inbound = customer.frame(call.t_ms, agent_frame, last_agent)
        agent_frame = call.tick(inbound)
        if record:
            left.append(inbound)
            right.append(agent_frame)
    wall = time.perf_counter() - t0
    if record:
        record.mkdir(parents=True, exist_ok=True)
        mix = (np.concatenate(left).astype(np.int32) + np.concatenate(right).astype(np.int32)) // 2
        (record / f"{sc['id']}.wav").write_bytes(write_wav(Audio(mix.astype(np.int16), SR)))
    s = call.summary()
    return {
        "id": sc["id"],
        "expected": sc["expected"],
        "outcome": s["outcome"],
        "passed": s["outcome"] == sc["expected"],
        "call_s": s["duration_s"],
        "wall_s": round(wall, 2),
        "barge_ins": s["barge_ins"],
        "response_gap_ms": call.turn_gaps_ms,
        "answer_gap_ms": call.answer_gaps_ms,
        "fillers": s["fillers"],
        "compute_ms": call.compute_ms,
        "asr_turns": lasr.turns,
        "transcript": [{"speaker": x["speaker"], "text": x["text"], "t_ms": x["t_ms"]} for x in call.transcript],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--real", action="store_true", help="Windows voices + faster-whisper (English)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--record", type=Path, help="write one WAV per call (customer + agent mixed)")
    ap.add_argument(
        "--hindi",
        action="store_true",
        help="Hinglish calls with the Piper Hindi voices (agent priyamvada, customer rohan); "
        "oracle ASR because Whisper small is poor at Hindi. Evaluation only (non-commercial voices).",
    )
    ap.add_argument(
        "--agent-voice",
        default="Microsoft Zira Desktop",
        help="agent voice for --real: a Windows voice name, or kokoro:<voice> (e.g. kokoro:af_heart)",
    )
    ap.add_argument("--english-asr", help="smaller Whisper for English turns, e.g. Systran/faster-whisper-base")
    a = ap.parse_args()
    scenarios, language = SCENARIOS, "English"
    asr: ASR | None
    agent_tts: TTS
    customer_tts: TTS
    if a.hindi:
        from app.voice.services import PiperTTS

        asr, agent_tts, customer_tts = None, PiperTTS("priyamvada"), PiperTTS("rohan")
        scenarios, language = HINDI_SCENARIOS, "Hinglish"
    elif a.real:
        from app.voice.services import SapiTTS, WhisperASR

        whisper = WhisperASR(english_model_id=a.english_asr)
        whisper.load()
        asr = whisper
        import tempfile

        if a.agent_voice.startswith("kokoro:"):
            from app.voice.services import KokoroTTS

            agent_tts = KokoroTTS(a.agent_voice.split(":", 1)[1])  # in-memory cache only: every line is new
        else:
            # a fresh cache, so the agent's voice is timed as if every line were new
            agent_tts = SapiTTS(a.agent_voice, cache_dir=Path(tempfile.mkdtemp(prefix="ndr-sapi-")))
        customer_tts = SapiTTS("Microsoft David Desktop")
    else:
        asr, agent_tts, customer_tts = None, MockTTS(), MockTTS(seed=5)
    results = [
        run_scenario(sc, asr=asr, agent_tts=agent_tts, customer_tts=customer_tts, record=a.record, language=language)
        for sc in scenarios
    ]
    gaps = sorted(g for r in results for g in r["response_gap_ms"])  # customer stops -> first agent sound
    answers = sorted(g for r in results for g in r["answer_gap_ms"])  # customer stops -> the real answer
    asr_lat = sorted(t["latency_s"] for r in results for t in r["asr_turns"] if t["heard"] or t["said"])
    wers = [t["wer"] for r in results for t in r["asr_turns"] if t["wer"] is not None]
    report = {
        "mode": "Piper Hindi voices + oracle ASR"
        if a.hindi
        else f"real ({agent_tts.name} agent voice + faster-whisper-small"
        f"{' / ' + a.english_asr + ' for English' if a.english_asr else ''} int8 CPU)"
        if a.real
        else "mock audio + oracle ASR",
        "hardware": {"platform": platform.platform(), "cpu": platform.processor()},
        "calls": len(results),
        "passed": sum(r["passed"] for r in results),
        "response_gap_ms": {
            "p50": gaps[len(gaps) // 2] if gaps else None,
            "p90": gaps[int(len(gaps) * 0.9)] if gaps else None,
            "max": gaps[-1] if gaps else None,
        },
        "answer_gap_ms": {
            "p50": answers[len(answers) // 2] if answers else None,
            "p90": answers[int(len(answers) * 0.9)] if answers else None,
            "max": answers[-1] if answers else None,
        },
        "fillers": sum(r["fillers"] for r in results),
        "asr_latency_s": {
            "p50": asr_lat[len(asr_lat) // 2] if asr_lat else None,
            "max": asr_lat[-1] if asr_lat else None,
        },
        "asr_mean_wer": round(sum(wers) / len(wers), 3) if wers else None,
        "results": results,
    }
    print(f"{report['mode']}: {report['passed']}/{report['calls']} calls reached the expected outcome")
    print(f"first agent sound after the customer stops (ms): {report['response_gap_ms']}")
    print(f"real answer after the customer stops (ms): {report['answer_gap_ms']}  fillers: {report['fillers']}")
    print(f"ASR latency (s): {report['asr_latency_s']}  mean WER per turn: {report['asr_mean_wer']}")
    for r in results:
        print(f"  {r['id']:13} {'ok ' if r['passed'] else 'NO '} {r['outcome']}  call {r['call_s']}s")
        for t in r["asr_turns"]:
            if t["said"] != t["heard"]:
                print(f"      said {t['said']!r} heard {t['heard']!r}")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"report: {a.out}")


if __name__ == "__main__":
    main()
