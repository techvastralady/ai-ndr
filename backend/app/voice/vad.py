"""Voice activity detection: when does the customer start and stop talking?

Energy-based with an adaptive noise floor. Simple, dependency-free and deterministic; good enough for the simulated
pipeline and quiet lines. A neural VAD (e.g. Silero, MIT) can replace it behind the same interface once a model
download is approved; noisy real lines will need it.
"""

from dataclasses import dataclass, field

import numpy as np

from app.voice.audio import FRAME_MS, rms_dbfs


@dataclass
class VadConfig:
    min_speech_ms: int = 120  # ignore clicks shorter than this
    end_silence_ms: int = 700  # this much quiet after speech = the customer finished their turn
    max_utterance_ms: int = 15_000  # force a turn end (never wait forever on a noisy line)
    margin_db: float = 10.0  # speech must be this much louder than the noise floor
    min_level_dbfs: float = -50.0  # and louder than this in absolute terms
    preroll_ms: int = 200  # keep a little audio from before the start was detected
    # After this much quiet, emit a "pause" with the audio so far, so speech recognition can start before the
    # end-of-turn wait is over (0 = off). If the customer keeps talking, that early result is thrown away.
    early_ms: int = 240


@dataclass
class VadEvent:
    kind: str  # "start" | "pause" | "end"
    t_ms: int
    audio: np.ndarray | None = None  # the utterance, on "end"
    forced: bool = False


@dataclass
class EnergyVAD:
    cfg: VadConfig = field(default_factory=VadConfig)
    floor_db: float = -70.0
    _t: int = 0
    _speaking: bool = False
    _run_speech: int = 0
    _run_quiet: int = 0
    _buf: list[np.ndarray] = field(default_factory=list)
    _pre: list[np.ndarray] = field(default_factory=list)
    _start_t: int = 0

    @property
    def speaking(self) -> bool:
        return self._speaking

    def process(self, frame: np.ndarray) -> list[VadEvent]:
        c = self.cfg
        self._t += FRAME_MS
        level = rms_dbfs(frame)
        loud = level > max(self.floor_db + c.margin_db, c.min_level_dbfs)
        if not loud and not self._speaking:
            # learn the noise floor only while nobody is talking (fast down, slow up)
            self.floor_db = level if level < self.floor_db else 0.98 * self.floor_db + 0.02 * level
        events: list[VadEvent] = []
        if not self._speaking:
            self._pre = (self._pre + [frame])[-max(1, c.preroll_ms // FRAME_MS) :]
            self._run_speech = self._run_speech + FRAME_MS if loud else 0
            if self._run_speech >= c.min_speech_ms:
                self._speaking = True
                self._start_t = self._t - self._run_speech
                self._buf = list(self._pre)
                self._run_quiet = 0
                events.append(VadEvent("start", self._start_t))
            return events
        self._buf.append(frame)
        self._run_quiet = 0 if loud else self._run_quiet + FRAME_MS
        too_long = (self._t - self._start_t) >= c.max_utterance_ms
        if 0 < c.early_ms < c.end_silence_ms and self._run_quiet == c.early_ms and not too_long:
            events.append(VadEvent("pause", self._t, audio=np.concatenate(self._buf)))
        if self._run_quiet >= c.end_silence_ms or too_long:
            audio = np.concatenate(self._buf) if self._buf else np.zeros(0, dtype=np.int16)
            events.append(VadEvent("end", self._t, audio=audio, forced=too_long and self._run_quiet < c.end_silence_ms))
            self._speaking = False
            self._run_speech = 0
            self._buf, self._pre = [], []
        return events
