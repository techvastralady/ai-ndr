"""Benchmark metrics: WER/CER (with error breakdown), latency percentiles, real-time factor, memory.

Definitions (written down so results are comparable across runs and notebooks):
- Both reference and hypothesis go through `normalize_transcript` first (punctuation, case, Indic digits).
- WER = (substitutions + deletions + insertions) / reference words, summed over the whole set (corpus-level),
  not averaged per utterance. Can exceed 1.0 when the model hallucinates.
- CER = same at Unicode code-point level with spaces removed. Devanagari/Gujarati vowel signs count as characters.
- RTF (real-time factor) = processing time / audio duration. < 1.0 means faster than real time.
"""

import math
import os
import threading
import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.lab.text_norm import normalize_transcript


@dataclass
class EditCounts:
    substitutions: int = 0
    deletions: int = 0
    insertions: int = 0
    reference_length: int = 0

    @property
    def errors(self) -> int:
        return self.substitutions + self.deletions + self.insertions

    def rate(self) -> float | None:
        return round(self.errors / self.reference_length, 4) if self.reference_length else None

    def __add__(self, o: "EditCounts") -> "EditCounts":
        return EditCounts(
            self.substitutions + o.substitutions,
            self.deletions + o.deletions,
            self.insertions + o.insertions,
            self.reference_length + o.reference_length,
        )


def edit_counts(ref: Sequence[str], hyp: Sequence[str]) -> EditCounts:
    """Levenshtein alignment with S/D/I breakdown (O(n*m), fine for utterance-length sequences)."""
    n, m = len(ref), len(hyp)
    # cost, subs, dels, ins per cell; keep two rows only
    prev = [(j, 0, 0, j) for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [(i, 0, i, 0)] + [(0, 0, 0, 0)] * m
        for j in range(1, m + 1):
            if ref[i - 1] == hyp[j - 1]:
                cur[j] = prev[j - 1]
                continue
            sub, dele, ins = prev[j - 1], prev[j], cur[j - 1]
            best = min(sub[0], dele[0], ins[0])
            if sub[0] == best:
                cur[j] = (sub[0] + 1, sub[1] + 1, sub[2], sub[3])
            elif dele[0] == best:
                cur[j] = (dele[0] + 1, dele[1], dele[2] + 1, dele[3])
            else:
                cur[j] = (ins[0] + 1, ins[1], ins[2], ins[3] + 1)
        prev = cur
    _, s, d, ins_ = prev[m]
    return EditCounts(s, d, ins_, n)


def word_counts(reference: str, hypothesis: str) -> EditCounts:
    return edit_counts(normalize_transcript(reference).split(), normalize_transcript(hypothesis).split())


def char_counts(reference: str, hypothesis: str) -> EditCounts:
    r = normalize_transcript(reference).replace(" ", "")
    h = normalize_transcript(hypothesis).replace(" ", "")
    return edit_counts(list(r), list(h))


def wer(reference: str, hypothesis: str) -> float | None:
    return word_counts(reference, hypothesis).rate()


def cer(reference: str, hypothesis: str) -> float | None:
    return char_counts(reference, hypothesis).rate()


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100)."""
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, math.ceil(q / 100 * len(s)) - 1))
    return round(s[k], 4)


def latency_summary(latencies_s: Sequence[float], audio_seconds: Sequence[float]) -> dict[str, float | None]:
    total_audio = sum(audio_seconds)
    return {
        "p50_s": percentile(latencies_s, 50),
        "p95_s": percentile(latencies_s, 95),
        "max_s": round(max(latencies_s), 4) if latencies_s else None,
        "rtf": round(sum(latencies_s) / total_audio, 4) if total_audio else None,
    }


@dataclass
class MemorySampler:
    """Samples this process's resident memory (RSS) in a background thread; reports the peak in MB."""

    interval_s: float = 0.05
    peak_mb: float = 0.0
    _stop: threading.Event = field(default_factory=threading.Event)

    def _run(self) -> None:
        try:
            import psutil
        except ImportError:  # optional dependency
            return
        proc = psutil.Process(os.getpid())
        while not self._stop.is_set():
            self.peak_mb = max(self.peak_mb, proc.memory_info().rss / 2**20)
            self._stop.wait(self.interval_s)

    @contextmanager
    def measure(self) -> Iterator["MemorySampler"]:
        t = threading.Thread(target=self._run, daemon=True)
        t.start()
        try:
            yield self
        finally:
            self._stop.set()
            t.join(timeout=1)


@contextmanager
def timer() -> Iterator[list[float]]:
    box: list[float] = []
    start = time.perf_counter()
    try:
        yield box
    finally:
        box.append(time.perf_counter() - start)


def summarize(counts: Iterable[EditCounts]) -> EditCounts:
    total = EditCounts()
    for c in counts:
        total = total + c
    return total
