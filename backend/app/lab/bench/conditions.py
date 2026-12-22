"""Listening conditions for robustness tests. Every condition returns 16 kHz mono 16-bit PCM WAV bytes.

- clean            : decoded and resampled only
- telephone        : 300-3400 Hz band-pass, 8 kHz, G.711 mu-law round trip (what a phone call sounds like)
- noisy_snr10/5    : pink noise mixed at 10 dB / 5 dB signal-to-noise ratio (deterministic seed)
- telephone_snr10  : noise first, then the phone line (closest to a real street call)
"""

import array
import io
import math
import random
import shutil
import subprocess  # noqa: S404 - fixed argument lists
import sys
import wave
from collections.abc import Callable
from pathlib import Path

RATE = 16000
CONDITIONS = ("clean", "telephone", "noisy_snr10", "noisy_snr5", "telephone_snr10")


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg is required for benchmark conditions")
    return exe


def _run(args: list[str], data: bytes) -> bytes:
    out = subprocess.run(  # noqa: S603 - fixed ffmpeg argument list
        [_ffmpeg(), "-v", "error", "-nostdin", *args],
        input=data,
        capture_output=True,  # noqa: S603
        timeout=60,
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode(errors="replace")[:300])
    return out.stdout


def to_pcm16k(path: Path) -> bytes:
    """Any audio file -> raw 16 kHz mono s16le."""
    return _run(["-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], b"")


def pcm_to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def telephone(pcm: bytes) -> bytes:
    """Band-limit and pass through 8 kHz mu-law, then back to 16 kHz PCM (models get the degraded signal)."""
    mulaw = _run(
        [
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            "-",
            "-af",
            "highpass=f=300,lowpass=f=3400",
            "-ar",
            "8000",
            "-c:a",
            "pcm_mulaw",
            "-f",
            "mulaw",
            "-",
        ],
        pcm,
    )
    return _run(["-f", "mulaw", "-ar", "8000", "-ac", "1", "-i", "-", "-ar", str(RATE), "-f", "s16le", "-"], mulaw)


def _samples(pcm: bytes) -> array.array[int]:
    s = array.array("h")
    s.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        s.byteswap()
    return s


def pink_noise(n: int, seed: int = 1234) -> list[float]:
    """Voss-McCartney approximation of pink noise, unit RMS."""
    rng = random.Random(seed)  # noqa: S311 - test signal, not security
    rows = [rng.uniform(-1, 1) for _ in range(16)]
    out = []
    total = sum(rows)
    for i in range(n):
        k = (i & -i).bit_length() - 1 if i else 0
        k = min(k, 15)
        total -= rows[k]
        rows[k] = rng.uniform(-1, 1)
        total += rows[k]
        out.append(total + rng.uniform(-1, 1))
    rms = math.sqrt(sum(v * v for v in out) / n) or 1.0
    return [v / rms for v in out]


def add_noise(pcm: bytes, snr_db: float, seed: int = 1234) -> bytes:
    s = _samples(pcm)
    if not s:
        return pcm
    sig_rms = math.sqrt(sum(v * v for v in s) / len(s))
    if sig_rms == 0:
        return pcm
    noise_rms = sig_rms / (10 ** (snr_db / 20))
    noise = pink_noise(len(s), seed)
    mixed = array.array("h", (max(-32768, min(32767, int(v + noise_rms * nv))) for v, nv in zip(s, noise, strict=True)))
    if sys.byteorder == "big":
        mixed.byteswap()
    return mixed.tobytes()


APPLY: dict[str, Callable[[bytes], bytes]] = {
    "clean": lambda p: p,
    "telephone": telephone,
    "noisy_snr10": lambda p: add_noise(p, 10),
    "noisy_snr5": lambda p: add_noise(p, 5),
    "telephone_snr10": lambda p: telephone(add_noise(p, 10)),
}


def render(path: Path, condition: str) -> bytes:
    """Audio file -> condition-applied 16 kHz mono WAV bytes."""
    if condition not in APPLY:
        raise ValueError(f"Unknown condition {condition!r}; choose from {', '.join(CONDITIONS)}")
    return pcm_to_wav(APPLY[condition](to_pcm16k(path)))


def measured_snr_db(clean_pcm: bytes, noisy_pcm: bytes) -> float:
    """For self-checks: SNR of noisy vs clean (same length)."""
    c, n = _samples(clean_pcm), _samples(noisy_pcm)
    sig = sum(v * v for v in c)
    err = sum((a - b) ** 2 for a, b in zip(n, c, strict=False)) or 1
    return 10 * math.log10(sig / err) if sig else 0.0
