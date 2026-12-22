"""One phone call as a stream of 20 ms audio frames: customer audio in, agent audio out.

    customer audio ─► VAD ─► (end of turn) ─► ASR ─► DialogEngine ─► TTS ─► agent audio queue ─► line

Rules the session enforces (on top of the engine's own call rules):
- Barge-in: if the customer starts talking while the agent speaks, the agent stops and listens.
- Silence: no speech for `silence_timeout_ms` after the agent finished = the engine hears silence (twice = end).
- Duration: the call is wrapped up (callback) at `max_call_ms`, whatever happens.
- Dead air is honest: time spent in ASR/engine/TTS is inserted as silence before the reply (`account_compute`),
  so the measured response gap is what a customer would actually hear.
The session runs on a virtual clock (frame count), so a 3-minute call simulates in milliseconds and tests are exact.
"""

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.agent.engine import AgentTurn, DialogEngine
from app.voice.audio import FRAME, FRAME_MS, SR, Audio
from app.voice.services import ASR, TTS
from app.voice.vad import EnergyVAD, VadConfig

LANG_CODE = {"English": "en", "Hinglish": "hi"}


@dataclass
class Guards:
    silence_timeout_ms: int = 7_000
    max_call_ms: int = 300_000
    barge_in: bool = True
    barge_in_after_ms: int = 300  # the agent must have spoken this long before an interruption counts
    account_compute: bool = True


@dataclass
class _Speech:
    text: str
    frames: int
    played: int = 0


@dataclass
class VoiceCall:
    engine: DialogEngine
    asr: ASR
    tts: TTS
    guards: Guards = field(default_factory=Guards)
    vad_cfg: VadConfig = field(default_factory=VadConfig)

    t_ms: int = 0
    ended: bool = False
    end_reason: str | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    turn_gaps_ms: list[int] = field(default_factory=list)
    compute_ms: list[dict[str, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._vad = EnergyVAD(self.vad_cfg)
        self._out: deque[np.ndarray] = deque()
        self._current: _Speech | None = None
        self._pending: deque[_Speech] = deque()
        self._last_activity = 0
        self._utt_start = 0
        self._awaiting_first_audio_since: int | None = None

    # ------------------------------------------------------------------ public
    @property
    def agent_speaking(self) -> bool:
        return bool(self._out)

    def start(self) -> None:
        self._speak(self.engine.start(), gap_ms=0)

    def tick(self, inbound: np.ndarray) -> np.ndarray:
        """Advance 20 ms: take one customer frame, return one agent frame."""
        if self.ended:
            return np.zeros(FRAME, dtype=np.int16)
        self.t_ms += FRAME_MS
        for ev in self._vad.process(inbound):
            if ev.kind == "start":
                self._utt_start = ev.t_ms
                self._maybe_barge_in()
            elif ev.kind == "end" and ev.audio is not None:
                self._customer_turn(Audio(ev.audio, SR), ev.t_ms, forced=ev.forced)
        if not self.engine.done:
            quiet_for = self.t_ms - self._last_activity
            if not self.agent_speaking and not self._vad.speaking and quiet_for >= self.guards.silence_timeout_ms:
                self._log_customer("", self.t_ms)
                self._reply_to("", t_heard=self.t_ms)
            elif self.t_ms >= self.guards.max_call_ms:
                self.events.append({"t_ms": self.t_ms, "event": "max_duration"})
                self._reply_to(None, t_heard=self.t_ms)
        frame = self._next_frame()
        if self.engine.done and not self.agent_speaking:
            self.ended, self.end_reason = True, self.end_reason or "agent_finished"
            self.events.append({"t_ms": self.t_ms, "event": "hangup", "by": "agent"})
        return frame

    def customer_hung_up(self) -> None:
        if not self.ended:
            self.ended, self.end_reason = True, "customer_hung_up"
            self.events.append({"t_ms": self.t_ms, "event": "hangup", "by": "customer"})

    def summary(self) -> dict[str, Any]:
        gaps = sorted(self.turn_gaps_ms)
        return {
            "duration_s": round(self.t_ms / 1000, 2),
            "end_reason": self.end_reason,
            "outcome": self.engine.facts.outcome,
            "turns": sum(1 for x in self.transcript if x["speaker"] == "customer"),
            "barge_ins": sum(1 for e in self.events if e["event"] == "barge_in"),
            "response_gap_ms": {"p50": gaps[len(gaps) // 2] if gaps else None, "max": gaps[-1] if gaps else None},
        }

    # ------------------------------------------------------------------ internals
    def _maybe_barge_in(self) -> None:
        cur = self._current
        if not (self.guards.barge_in and cur and self.agent_speaking and cur.played < cur.frames):
            return  # only while the agent is actually talking, not during the silent gap before a reply
        if cur.played * FRAME_MS < self.guards.barge_in_after_ms:
            return
        heard = cur.played / max(cur.frames, 1)
        self.events.append({"t_ms": self.t_ms, "event": "barge_in", "agent_text": cur.text, "heard": round(heard, 2)})
        for line in reversed(self.transcript):  # mark what the customer actually heard
            if line["speaker"] == "agent":
                line["interrupted_at"] = round(heard, 2)
                break
        self._out.clear()
        self._pending.clear()
        self._current = None

    def _customer_turn(self, audio: Audio, t_end: int, *, forced: bool) -> None:
        if self.engine.done:
            return
        lang = LANG_CODE.get(self.engine.lang)
        res = self.asr.transcribe(audio, lang, window_ms=(self._utt_start, t_end))
        text = res.text.strip()
        if res.note:
            self.events.append({"t_ms": t_end, "event": f"asr_{res.note}"})
        self._last_activity = t_end
        if not text:
            return  # noise or a cough: not a turn, and not silence either
        self._log_customer(text, self._utt_start, forced=forced)
        self._reply_to(text, t_heard=t_end - (0 if forced else self.vad_cfg.end_silence_ms), asr_s=res.latency_s)

    def _reply_to(self, text: str | None, *, t_heard: int, asr_s: float = 0.0) -> None:
        """text=None means the call hit its time limit."""
        t0 = time.perf_counter()
        turn = self.engine.end_for_time() if text is None else self.engine.turn(text)
        engine_s = time.perf_counter() - t0
        self._speak(turn, gap_ms=0, asr_s=asr_s, engine_s=engine_s, t_heard=t_heard)

    def _speak(
        self, turn: AgentTurn, *, gap_ms: int, asr_s: float = 0.0, engine_s: float = 0.0, t_heard: int | None = None
    ) -> None:
        if not turn.say:
            return
        t0 = time.perf_counter()
        audio = self.tts.synthesize(turn.say, LANG_CODE.get(self.engine.lang, "hi"))
        tts_s = time.perf_counter() - t0
        frames = audio.frames()
        if self.guards.account_compute:
            dead = int((asr_s + engine_s + tts_s) * 1000) + gap_ms
            for _ in range(dead // FRAME_MS):
                self._out.append(np.zeros(FRAME, dtype=np.int16))
            self.compute_ms.append(
                {"asr": round(asr_s * 1000, 1), "engine": round(engine_s * 1000, 1), "tts": round(tts_s * 1000, 1)}
            )
        speech = _Speech(turn.say, len(frames))
        self._pending.append(speech)
        self._out.append(np.full(1, -1, dtype=np.int16))  # marker: next frames belong to `speech`
        self._out.extend(frames)
        self.transcript.append(
            {
                "speaker": "agent",
                "text": turn.say,
                "t_ms": self.t_ms,
                "state": turn.state,
                "tools": [c.name for c in turn.tool_calls],
            }
        )
        if t_heard is not None:
            self._awaiting_first_audio_since = t_heard

    def _next_frame(self) -> np.ndarray:
        while self._out and len(self._out[0]) == 1:  # speech marker
            self._out.popleft()
            self._current = self._pending.popleft() if self._pending else None
            if self._awaiting_first_audio_since is not None:
                self.turn_gaps_ms.append(self.t_ms - self._awaiting_first_audio_since)
                self._awaiting_first_audio_since = None
        if not self._out:
            return np.zeros(FRAME, dtype=np.int16)
        frame = self._out.popleft()
        if self._current is not None and frame.any():
            self._current.played += 1
        if not self._out:
            self._last_activity = self.t_ms  # agent just finished: the silence clock starts now
        return frame

    def _log_customer(self, text: str, t_ms: int, *, forced: bool = False) -> None:
        entry: dict[str, Any] = {"speaker": "customer", "text": text, "t_ms": t_ms}
        if forced:
            entry["forced_end"] = True
        self.transcript.append(entry)
