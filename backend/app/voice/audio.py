"""Audio basics for the call pipeline: 16 kHz mono int16 internally, 20 ms frames, phone-line codecs.

Phone networks in India deliver 8 kHz G.711 (μ-law/A-law). The pipeline works at 16 kHz (what ASR models want) and
converts at the edge. Pure numpy: no audioop (removed in Python 3.13), no native builds.
"""

import io
import wave
from dataclasses import dataclass

import numpy as np

SR = 16_000
FRAME_MS = 20
FRAME = SR * FRAME_MS // 1000  # 320 samples


@dataclass
class Audio:
    pcm: np.ndarray  # int16 mono
    sr: int = SR

    @property
    def seconds(self) -> float:
        return len(self.pcm) / self.sr

    def frames(self) -> list[np.ndarray]:
        """Split into 20 ms frames at 16 kHz (last frame zero-padded)."""
        a = to_16k(self)
        n = -(-len(a.pcm) // FRAME) if len(a.pcm) else 0
        padded = np.zeros(n * FRAME, dtype=np.int16)
        padded[: len(a.pcm)] = a.pcm
        return [padded[i * FRAME : (i + 1) * FRAME] for i in range(n)]


def silence(ms: int) -> np.ndarray:
    return np.zeros(SR * ms // 1000, dtype=np.int16)


def resample(pcm: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out or len(pcm) == 0:
        return pcm.astype(np.int16)
    n_out = int(round(len(pcm) * sr_out / sr_in))
    x = np.linspace(0, len(pcm) - 1, n_out)
    return np.interp(x, np.arange(len(pcm)), pcm.astype(np.float64)).astype(np.int16)


def to_16k(a: Audio) -> Audio:
    return a if a.sr == SR else Audio(resample(a.pcm, a.sr, SR), SR)


# ---- G.711 μ-law (what Indian phone lines and most telephony APIs carry) ----
_BIAS, _CLIP = 0x84, 32635


def mulaw_encode(pcm: np.ndarray) -> bytes:
    x = np.clip(pcm.astype(np.int32), -_CLIP, _CLIP)
    sign = np.where(x < 0, 0x80, 0)
    x = np.abs(x) + _BIAS
    exponent = np.floor(np.log2(x)).astype(np.int32) - 7
    exponent = np.clip(exponent, 0, 7)
    mantissa = (x >> (exponent + 3)) & 0x0F
    return bytes((~(sign | (exponent << 4) | mantissa) & 0xFF).astype(np.uint8).tobytes())


def mulaw_decode(data: bytes) -> np.ndarray:
    u = ~np.frombuffer(data, dtype=np.uint8).astype(np.int32) & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    x = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return np.asarray(np.where(sign != 0, -x, x), dtype=np.int16)


def phone_line(a: Audio) -> Audio:
    """What the other side hears: down to 8 kHz μ-law and back up to 16 kHz."""
    pcm8 = resample(to_16k(a).pcm, SR, 8000)
    return Audio(resample(mulaw_decode(mulaw_encode(pcm8)), 8000, SR), SR)


# ---- WAV ----
def read_wav(data: bytes) -> Audio:
    with wave.open(io.BytesIO(data)) as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("only 16-bit PCM WAV is supported")
    pcm = np.frombuffer(raw, dtype=np.int16)
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1).astype(np.int16)
    return Audio(pcm.copy(), sr)


def write_wav(a: Audio) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(a.sr)
        w.writeframes(a.pcm.astype(np.int16).tobytes())
    return buf.getvalue()


# ---- levels ----
def rms_dbfs(frame: np.ndarray) -> float:
    if len(frame) == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
    return float(20 * np.log10(max(rms, 1e-9) / 32768.0))


def speech_like(seconds: float, seed: int = 0, level_dbfs: float = -18.0) -> np.ndarray:
    """Synthetic 'speech' for tests: band-limited noise with a ~4 Hz syllable envelope and short gaps.

    It carries no words. It only has to look like speech to a voice-activity detector."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    noise = rng.standard_normal(n)
    kernel = np.ones(8) / 8  # crude low-pass
    noise = np.convolve(noise, kernel, mode="same")
    t = np.arange(n) / SR
    envelope = 0.55 + 0.45 * np.sin(2 * np.pi * 4.0 * t + rng.uniform(0, 6.28))
    x = noise * envelope
    x /= max(np.sqrt(np.mean(x**2)), 1e-9)
    x *= 32768 * 10 ** (level_dbfs / 20)
    return np.clip(x, -32767, 32767).astype(np.int16)


def add_noise(pcm: np.ndarray, snr_db: float, seed: int = 1) -> np.ndarray:
    if len(pcm) == 0:
        return pcm
    rng = np.random.default_rng(seed)
    p = float(np.mean(pcm.astype(np.float64) ** 2)) or 1.0
    noise = rng.standard_normal(len(pcm)) * np.sqrt(p / 10 ** (snr_db / 10))
    return np.asarray(np.clip(pcm + noise, -32767, 32767), dtype=np.int16)
