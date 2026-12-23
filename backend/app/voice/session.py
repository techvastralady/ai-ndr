"""One phone call as a stream of 20 ms audio frames: customer audio in, agent audio out.

    customer audio ─► VAD ─► (pause / end of turn) ─► ASR ─► DialogEngine ─► TTS per sentence ─► agent audio ─► line

Rules the session enforces (on top of the engine's own call rules):
- Barge-in: if the customer starts talking while the agent speaks, the agent stops and listens.
- Silence: no speech for `silence_timeout_ms` after the agent finished = the engine hears silence (twice = end).
- Duration: the call is wrapped up (callback) at `max_call_ms`, whatever happens.

Speed (all free, no extra models):
- Early recognition: speech recognition starts at the first short pause (VadConfig.early_ms), not after the full
  end-of-turn wait; if the customer keeps talking the early result is dropped.
- Sentence by sentence: the first sentence of a reply plays while the next ones are still being synthesised.
- Fillers: if the answer is not ready shortly after the customer stops, a short "Ji." / "Okay." covers the wait.

Recognition and speech synthesis are background jobs. Two clocks, one logic:
- virtual (Guards.account_compute=True: simulator, demo, tests): a job runs at once and its measured time is placed on
  the call's frame clock, so a 3-minute call simulates in seconds and the gaps are what a customer would hear;
  one model per lane, so overlapping jobs queue like they would on one CPU.
- live (account_compute=False: real phone calls): jobs run on worker threads and the line keeps flowing.
"""

import re
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import numpy as np

from app.agent.engine import AgentTurn, DialogEngine
from app.voice.audio import FRAME, FRAME_MS, SR, Audio
from app.voice.services import ASR, TTS, ASRResult
from app.voice.vad import EnergyVAD, VadConfig

LANG_CODE = {"English": "en", "Hinglish": "hi"}

# Neutral acknowledgements: they must not agree to anything, because they play before the words are understood.
FILLERS = {"en": ["Okay.", "Alright.", "I see."], "hi": ["Ji.", "Achha.", "Hmm, ji."]}


@dataclass
class Guards:
    silence_timeout_ms: int = 7_000
    max_call_ms: int = 300_000
    barge_in: bool = True
    barge_in_after_ms: int = 300  # the agent must have spoken this long before an interruption counts
    account_compute: bool = True  # True = virtual clock (simulation); False = live call on worker threads
    fillers: bool = True
    filler_after_ms: int = 150  # after the end of the customer's turn, if the answer is still not ready
    min_filler_utterance_ms: int = 250  # no filler after a very short sound (likely noise)


# ---------------------------------------------------------------- background jobs
class _Job:
    latency_s: float = 0.0

    def ready(self, now_ms: int) -> bool:
        raise NotImplementedError

    def result(self) -> Any:
        raise NotImplementedError

    def cancel(self) -> None:
        pass


class _InlineJob(_Job):
    def __init__(self, value: Any, ready_at: int, latency_s: float) -> None:
        self.value, self.ready_at, self.latency_s = value, ready_at, latency_s

    def ready(self, now_ms: int) -> bool:
        return now_ms >= self.ready_at

    def result(self) -> Any:
        return self.value


class _ThreadJob(_Job):
    def __init__(self, future: "Future[Any]") -> None:
        self.future = future

    def ready(self, now_ms: int) -> bool:
        return self.future.done()

    def result(self) -> Any:
        value, self.latency_s = self.future.result()
        return value

    def cancel(self) -> None:
        self.future.cancel()


def _timed(fn: Callable[[], Any]) -> tuple[Any, float]:
    t0 = time.perf_counter()
    value = fn()
    wall = time.perf_counter() - t0
    reported = getattr(value, "latency_s", 0.0) if isinstance(value, ASRResult) else 0.0
    return value, max(wall, reported)


class _Jobs:
    """lanes: 'asr' and 'tts', one model each, so jobs in a lane run one after another."""

    def __init__(self, virtual: bool) -> None:
        self.virtual = virtual
        self._busy_until: dict[str, int] = {}
        self._pools: dict[str, ThreadPoolExecutor] = {}
        self._last: dict[str, _Job] = {}

    def idle(self, lane: str, now_ms: int) -> bool:
        if self.virtual:
            return self._busy_until.get(lane, 0) <= now_ms
        last = self._last.get(lane)
        return last is None or last.ready(now_ms)

    def submit(self, lane: str, fn: Callable[[], Any], now_ms: int, *, extra_s: float = 0.0) -> _Job:
        if self.virtual:
            value, latency = _timed(fn)
            start = max(now_ms, self._busy_until.get(lane, 0))
            ready_at = start + int((latency + extra_s) * 1000)
            self._busy_until[lane] = ready_at
            job: _Job = _InlineJob(value, ready_at, latency)
            self._last[lane] = job
            return job
        pool = self._pools.get(lane)
        if pool is None:
            pool = self._pools[lane] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"voice-{lane}")
        job = _ThreadJob(pool.submit(_timed, fn))
        self._last[lane] = job
        return job

    def close(self) -> None:
        for pool in self._pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
        self._pools.clear()


def split_sentences(text: str, min_chars: int = 12) -> list[str]:
    """Sentences to synthesise one by one; very short pieces ("Okay.") are kept with the next one."""
    parts = [p for p in re.split(r"(?<=[.?!।])\s+", text.strip()) if p]
    out: list[str] = []
    carry = ""
    for p in parts:
        piece = f"{carry} {p}".strip() if carry else p
        if len(piece) < min_chars:
            carry = piece
        else:
            out.append(piece)
            carry = ""
    if carry:
        if out:
            out[-1] = f"{out[-1]} {carry}"
        else:
            out.append(carry)
    return out or [text]


@dataclass
class _Speech:
    text: str
    frames: int
    answer: bool = True  # False for a filler
    played: int = 0


@dataclass
class _Turn:
    """A customer turn waiting for its transcript."""

    job: _Job
    utt_start: int
    t_end: int
    t_heard: int
    forced: bool
    filler_ok: bool
    filler_done: bool = False


@dataclass
class _Sentence:
    job: _Job
    text: str
    first: bool
    meta: dict[str, Any] = field(default_factory=dict)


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
    turn_gaps_ms: list[int] = field(default_factory=list)  # customer stops -> first agent sound (filler included)
    answer_gaps_ms: list[int] = field(default_factory=list)  # customer stops -> the actual answer starts
    compute_ms: list[dict[str, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._vad = EnergyVAD(self.vad_cfg)
        self._jobs = _Jobs(virtual=self.guards.account_compute)
        self._out: deque[np.ndarray] = deque()
        self._current: _Speech | None = None
        self._pending: deque[_Speech] = deque()
        self._sentences: deque[_Sentence] = deque()
        self._turns: deque[_Turn] = deque()  # customer turns waiting for their transcripts, in order
        self._early: tuple[int, _Job] | None = None
        self._last_activity = 0
        self._utt_start = 0
        self._await_sound: int | None = None
        self._await_answer: int | None = None
        self._sounded: int | None = None  # the turn (t_heard) whose first agent sound was already counted
        self._fillers: list[Audio] = []
        self._filler_texts: list[str] = []
        self._filler_i = 0

    @property
    def lang(self) -> str:
        return LANG_CODE.get(self.engine.lang, "hi")

    # ------------------------------------------------------------------ public
    @property
    def agent_speaking(self) -> bool:
        return bool(self._out)

    @property
    def busy(self) -> bool:
        """Waiting for a transcript or for the rest of a reply."""
        return bool(self._turns) or bool(self._sentences)

    def start(self) -> None:
        if self.guards.fillers:  # made once per call, before the greeting; TTS engines cache them
            self._filler_texts = FILLERS.get(self.lang, FILLERS["en"])
            self._fillers = [self.tts.synthesize(t, self.lang) for t in self._filler_texts]
        self._say(self.engine.start(), t_heard=None)
        self._poll()

    def tick(self, inbound: np.ndarray) -> np.ndarray:
        """Advance 20 ms: take one customer frame, return one agent frame."""
        if self.ended:
            return np.zeros(FRAME, dtype=np.int16)
        self.t_ms += FRAME_MS
        for ev in self._vad.process(inbound):
            if ev.kind == "start":
                self._utt_start = ev.t_ms
                self._maybe_barge_in()
            elif ev.kind == "pause" and ev.audio is not None:
                self._early_asr(Audio(ev.audio, SR), ev.t_ms)
            elif ev.kind == "end" and ev.audio is not None:
                self._customer_turn(Audio(ev.audio, SR), ev.t_ms, forced=ev.forced)
        self._poll()
        if not self.engine.done and not self.busy:
            quiet_for = self.t_ms - self._last_activity
            if not self.agent_speaking and not self._vad.speaking and quiet_for >= self.guards.silence_timeout_ms:
                self._log_customer("", self.t_ms)
                self._reply_to("", t_heard=self.t_ms)
            elif self.t_ms >= self.guards.max_call_ms:
                self.events.append({"t_ms": self.t_ms, "event": "max_duration"})
                self._reply_to(None, t_heard=self.t_ms)
            self._poll()
        frame = self._next_frame()
        if self.engine.done and not self.agent_speaking and not self.busy:
            self.ended, self.end_reason = True, self.end_reason or "agent_finished"
            self.events.append({"t_ms": self.t_ms, "event": "hangup", "by": "agent"})
            self._jobs.close()
        return frame

    def customer_hung_up(self) -> None:
        if not self.ended:
            self.ended, self.end_reason = True, "customer_hung_up"
            self.events.append({"t_ms": self.t_ms, "event": "hangup", "by": "customer"})
            self._jobs.close()

    def summary(self) -> dict[str, Any]:
        def stats(xs: list[int]) -> dict[str, int | None]:
            s = sorted(xs)
            return {"p50": s[len(s) // 2] if s else None, "max": s[-1] if s else None}

        return {
            "duration_s": round(self.t_ms / 1000, 2),
            "end_reason": self.end_reason,
            "outcome": self.engine.facts.outcome,
            "turns": sum(1 for x in self.transcript if x["speaker"] == "customer"),
            "barge_ins": sum(1 for e in self.events if e["event"] == "barge_in"),
            "fillers": sum(1 for e in self.events if e["event"] == "filler"),
            "response_gap_ms": stats(self.turn_gaps_ms),
            "answer_gap_ms": stats(self.answer_gaps_ms),
        }

    # ------------------------------------------------------------------ customer side
    def _maybe_barge_in(self) -> None:
        cur = self._current
        if not (self.guards.barge_in and cur is not None and cur.answer):
            return
        talking = self.agent_speaking and cur.played < cur.frames
        if not talking and not self._sentences:
            return  # only while the agent is actually answering, not during the wait before a reply
        if talking and cur.played * FRAME_MS < self.guards.barge_in_after_ms:
            return
        heard = cur.played / max(cur.frames, 1)
        self.events.append({"t_ms": self.t_ms, "event": "barge_in", "agent_text": cur.text, "heard": round(heard, 2)})
        for line in reversed(self.transcript):  # mark what the customer actually heard
            if line["speaker"] == "agent":
                line["interrupted_at"] = round(heard, 2)
                break
        self._out.clear()
        self._pending.clear()
        for s in self._sentences:
            s.job.cancel()
        self._sentences.clear()
        self._current = None

    def _asr_job(self, audio: Audio, window: tuple[int, int], now: int) -> _Job:
        lang = LANG_CODE.get(self.engine.lang)
        return self._jobs.submit("asr", lambda: self.asr.transcribe(audio, lang, window_ms=window), now)

    def _early_asr(self, audio: Audio, t_pause: int) -> None:
        if self.engine.done:
            return
        if self._early is not None:
            self._early[1].cancel()  # the customer kept talking: that early guess is useless
            self._early = None
        if not self._jobs.idle("asr", t_pause):
            return  # the recogniser is still busy (an earlier pause): an early start would only queue
        self._early = (t_pause, self._asr_job(audio, (self._utt_start, t_pause), t_pause))

    def _customer_turn(self, audio: Audio, t_end: int, *, forced: bool) -> None:
        if self.engine.done:
            return
        cfg = self.vad_cfg
        early, self._early = self._early, None
        if early is not None and not forced and early[0] == t_end - (cfg.end_silence_ms - cfg.early_ms):
            job = early[1]  # no speech since the pause: the early transcript is the whole turn
        else:
            if early is not None:
                early[1].cancel()
            job = self._asr_job(audio, (self._utt_start, t_end), t_end)
        t_heard = t_end - (0 if forced else cfg.end_silence_ms)
        long_enough = (t_heard - self._utt_start) >= self.guards.min_filler_utterance_ms
        self._turns.append(_Turn(job, self._utt_start, t_end, t_heard, forced, filler_ok=long_enough))

    def _poll(self) -> None:
        while self._turns and self._turns[0].job.ready(self.t_ms):
            self._finish_turn(self._turns.popleft())
        if self._turns:
            turn = self._turns[0]
            if (
                self.guards.fillers
                and self._fillers
                and turn.filler_ok
                and not turn.filler_done
                and not self.agent_speaking
                and self.t_ms >= turn.t_end + self.guards.filler_after_ms
            ):
                turn.filler_done = True
                self._play_filler(turn.t_heard)
        while self._sentences and self._sentences[0].job.ready(self.t_ms):
            self._enqueue(self._sentences.popleft())

    def _finish_turn(self, turn: _Turn) -> None:
        res: ASRResult = turn.job.result()
        text = res.text.strip()
        if res.note:
            self.events.append({"t_ms": turn.t_end, "event": f"asr_{res.note}"})
        self._last_activity = turn.t_end
        if not text or self.engine.done:
            return  # noise or a cough: not a turn, and not silence either
        self._log_customer(text, turn.utt_start, forced=turn.forced)
        self._reply_to(text, t_heard=turn.t_heard, asr_s=turn.job.latency_s)

    def _play_filler(self, t_heard: int) -> None:
        i = self._filler_i % len(self._fillers)
        self._filler_i += 1
        audio = self._fillers[i]
        self.events.append({"t_ms": self.t_ms, "event": "filler", "text": self._filler_texts[i]})
        self._push_audio(_Speech(self._filler_texts[i], len(audio.frames()), answer=False), audio)
        self._expect_sound(t_heard)

    def _expect_sound(self, t_heard: int) -> None:
        if self._sounded != t_heard:
            self._sounded, self._await_sound = t_heard, t_heard

    # ------------------------------------------------------------------ agent side
    def _reply_to(self, text: str | None, *, t_heard: int, asr_s: float = 0.0) -> None:
        """text=None means the call hit its time limit."""
        t0 = time.perf_counter()
        turn = self.engine.end_for_time() if text is None else self.engine.turn(text)
        engine_s = time.perf_counter() - t0
        self._say(turn, t_heard=t_heard, asr_s=asr_s, engine_s=engine_s)

    def _say(self, turn: AgentTurn, *, t_heard: int | None, asr_s: float = 0.0, engine_s: float = 0.0) -> None:
        if not turn.say:
            return
        meta = {
            "text": turn.say,
            "state": turn.state,
            "tools": [c.name for c in turn.tool_calls],
            "asr_s": asr_s,
            "engine_s": engine_s,
            "t_heard": t_heard,
        }
        lang = self.lang
        for i, sentence in enumerate(split_sentences(turn.say)):
            job = self._jobs.submit(
                "tts", partial(self.tts.synthesize, sentence, lang), self.t_ms, extra_s=engine_s if i == 0 else 0.0
            )
            self._sentences.append(_Sentence(job, sentence, first=i == 0, meta=meta if i == 0 else {}))

    def _enqueue(self, s: _Sentence) -> None:
        audio: Audio = s.job.result()
        if s.first:
            m = s.meta
            if self.guards.account_compute:
                self.compute_ms.append(
                    {
                        "asr": round(m["asr_s"] * 1000, 1),
                        "engine": round(m["engine_s"] * 1000, 1),
                        "tts": round(s.job.latency_s * 1000, 1),
                    }
                )
            self.transcript.append(
                {"speaker": "agent", "text": m["text"], "t_ms": self.t_ms, "state": m["state"], "tools": m["tools"]}
            )
            if m["t_heard"] is not None:
                self._await_answer = m["t_heard"]
                self._expect_sound(m["t_heard"])
        self._push_audio(_Speech(s.text, len(audio.frames())), audio)

    def _push_audio(self, speech: _Speech, audio: Audio) -> None:
        self._pending.append(speech)
        self._out.append(np.full(1, -1, dtype=np.int16))  # marker: next frames belong to `speech`
        self._out.extend(audio.frames())

    def _next_frame(self) -> np.ndarray:
        while self._out and len(self._out[0]) == 1:  # speech marker
            self._out.popleft()
            self._current = self._pending.popleft() if self._pending else None
            if self._await_sound is not None:
                self.turn_gaps_ms.append(self.t_ms - self._await_sound)
                self._await_sound = None
            if self._current is not None and self._current.answer and self._await_answer is not None:
                self.answer_gaps_ms.append(self.t_ms - self._await_answer)
                self._await_answer = None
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
