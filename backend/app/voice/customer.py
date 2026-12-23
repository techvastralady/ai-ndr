"""A simulated customer on the other end of the line, and a loop that runs a whole call.

The customer listens to the agent's audio, waits until the agent has finished (plus a human-like reaction delay),
then says its next scripted line. Lines can interrupt the agent on purpose (barge-in) or stay silent. Everything it
says is logged with timings so OracleASR can "hear" it; with a real TTS + real ASR the same loop tests recognition.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from app.voice.audio import FRAME, FRAME_MS, SR, Audio, add_noise, phone_line, rms_dbfs, to_16k
from app.voice.services import TTS, SpeechLog
from app.voice.session import VoiceCall

MIN_AGENT_TURN_MS = 800  # agent speech shorter than this (e.g. "Okay.") does not make the customer answer


@dataclass
class Line:
    text: str  # "" = stay silent this turn
    barge_in_after_ms: int | None = None  # start talking this long into the agent's reply
    reaction_ms: int = 600


@dataclass
class SimulatedCustomer:
    lines: list[Line | str]
    tts: TTS
    log: SpeechLog = field(default_factory=SpeechLog)
    language: str = "hi"
    snr_db: float | None = None  # background noise
    phone: bool = True  # pass own voice through an 8 kHz μ-law phone line
    fallback: Callable[[str], str] | None = None  # what to say once the script runs out (given the agent's last line)
    max_fallbacks: int = 3

    def __post_init__(self) -> None:
        self._queue: list[Line] = [ln if isinstance(ln, Line) else Line(ln) for ln in self.lines]
        self._speaking: list[np.ndarray] = []
        self._agent_spoke_since_my_turn = False
        self._agent_quiet_ms = 0
        self._agent_heard_ms = 0
        self._agent_loud_since_turn = 0  # a short "Okay." filler is not the agent's turn
        self._wait_ms: int | None = None
        self._fallbacks = 0
        self.finished = False
        self._utt: tuple[int, str] | None = None

    def _say(self, t_ms: int, text: str) -> None:
        audio = self.tts.synthesize(text, self.language)
        pcm = (phone_line(audio) if self.phone else to_16k(audio)).pcm
        if self.snr_db is not None:
            pcm = add_noise(pcm, self.snr_db, seed=t_ms)
        frames = Audio(pcm, SR).frames()
        self._speaking = frames
        self._utt = (t_ms, text)
        self.log.said(t_ms, t_ms + len(frames) * FRAME_MS, text)
        self._agent_spoke_since_my_turn = False
        self._agent_loud_since_turn = 0

    def frame(self, t_ms: int, agent_frame: np.ndarray, agent_text: str) -> np.ndarray:
        """One 20 ms frame of what the customer sends, given what the agent just sent."""
        agent_loud = rms_dbfs(agent_frame) > -45
        if self._speaking:  # while talking, the customer is not waiting for the agent
            self._agent_quiet_ms = 0 if agent_loud else self._agent_quiet_ms + FRAME_MS
            return self._speaking.pop(0)
        if agent_loud:
            self._agent_quiet_ms = 0
            self._agent_heard_ms += FRAME_MS
            self._agent_loud_since_turn += FRAME_MS
            if self._agent_loud_since_turn >= MIN_AGENT_TURN_MS:
                self._agent_spoke_since_my_turn = True
        else:
            self._agent_quiet_ms += FRAME_MS
        if self.finished:
            return np.zeros(FRAME, dtype=np.int16)
        nxt = self._queue[0] if self._queue else None
        # interrupt on purpose
        if nxt and nxt.barge_in_after_ms is not None and agent_loud and self._agent_heard_ms >= nxt.barge_in_after_ms:
            self._queue.pop(0)
            self._say(t_ms, nxt.text)
            return self._speaking.pop(0)
        # normal turn-taking: the agent spoke and has now been quiet a moment
        if self._agent_spoke_since_my_turn and self._agent_quiet_ms >= 250:
            if self._wait_ms is None:
                self._wait_ms = nxt.reaction_ms if nxt else 600
            self._wait_ms -= FRAME_MS
            if self._wait_ms <= 0:
                self._wait_ms = None
                self._agent_heard_ms = 0
                if nxt:
                    self._queue.pop(0)
                    if nxt.text:
                        self._say(t_ms, nxt.text)
                        return self._speaking.pop(0)
                    self._agent_spoke_since_my_turn = False  # silent turn: wait for the agent again
                elif self.fallback and self._fallbacks < self.max_fallbacks:
                    self._fallbacks += 1
                    self._say(t_ms, self.fallback(agent_text))
                    return self._speaking.pop(0)
                else:
                    self.finished = True
        return np.zeros(FRAME, dtype=np.int16)


def cooperative(agent_text: str) -> str:
    """A cooperative customer once the script ends: answers yes/no questions with yes."""
    t = agent_text.lower()
    if re.search(r"\b(the|you|shall|your|is that)\b", t):  # the agent is speaking English
        return "yes" if "?" in t else "okay"
    if "number" in t and "?" in t:
        return "five five five five five zero one two three four" if "ten" in t or "das" in t else "haan"
    return "haan ji" if "?" in t else "ji"


def run_call(call: VoiceCall, customer: SimulatedCustomer, *, max_ms: int = 600_000) -> VoiceCall:
    """Run a whole call on the virtual clock until someone hangs up."""
    call.start()
    agent_frame = np.zeros(FRAME, dtype=np.int16)
    while not call.ended and call.t_ms < max_ms:
        last_agent = next((x["text"] for x in reversed(call.transcript) if x["speaker"] == "agent"), "")
        inbound = customer.frame(call.t_ms, agent_frame, last_agent)
        agent_frame = call.tick(inbound)
    return call
