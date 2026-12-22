"""Audio validation: format sniffing, ffprobe metadata, decoding to 16 kHz mono PCM, quality checks and a
gain-robust fingerprint for near-duplicate detection. Pure stdlib + ffmpeg (no numpy needed).
"""

import array
import hashlib
import json
import math
import shutil
import subprocess  # noqa: S404 - fixed argument lists, our own files only
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_EXT = {".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".ogg": "ogg", ".opus": "ogg", ".m4a": "m4a"}
TARGET_RATE = 16000
FRAME_MS = 100
SILENCE_DBFS = -45.0
CLIP_LEVEL = 32700


def sniff_format(head: bytes) -> str | None:
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"fLaC":
        return "flac"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    if head[4:8] == b"ftyp":
        return "m4a"
    return None


@dataclass
class AudioReport:
    status: str = "invalid"  # valid | warning | invalid
    format: str | None = None
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    duration_s: float | None = None
    rms_dbfs: float | None = None
    peak_dbfs: float | None = None
    clipping_ratio: float | None = None
    silence_ratio: float | None = None
    pcm_sha256: str | None = None
    fingerprint: str | None = None
    issues: list[str] = field(default_factory=list)  # make the item invalid
    warnings: list[str] = field(default_factory=list)  # usable, but look at it
    notes: list[str] = field(default_factory=list)  # informational


def _tool(name: str) -> str | None:
    return shutil.which(name)


def _probe(path: Path) -> dict | None:  # type: ignore[type-arg]
    exe = _tool("ffprobe")
    if not exe:
        return None
    try:
        out = subprocess.run(  # noqa: S603
            [exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"error": "ffprobe timed out"}
    if out.returncode != 0:
        return {"error": out.stderr.decode(errors="replace")[:200] or "ffprobe failed"}
    data: dict = json.loads(out.stdout or b"{}")  # type: ignore[type-arg]
    return data


def _decode(path: Path, max_seconds: float) -> bytes | None:
    """16 kHz mono signed 16-bit PCM via ffmpeg; falls back to the wave module for plain PCM WAV."""
    exe = _tool("ffmpeg")
    if exe:
        try:
            out = subprocess.run(  # noqa: S603
                [
                    exe,
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    str(path),
                    "-t",
                    str(max_seconds + 1),
                    "-ac",
                    "1",
                    "-ar",
                    str(TARGET_RATE),
                    "-f",
                    "s16le",
                    "-",
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None
        return out.stdout if out.returncode == 0 and out.stdout else None
    return _decode_wav_fallback(path)


def _decode_wav_fallback(path: Path) -> bytes | None:
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2:
                return None
            raw = w.readframes(w.getnframes())
            ch, rate = w.getnchannels(), w.getframerate()
    except (wave.Error, EOFError):
        return None
    samples = array.array("h", raw)
    if sys.byteorder == "big":
        samples.byteswap()
    if ch > 1:
        samples = array.array("h", (int(sum(samples[i : i + ch]) / ch) for i in range(0, len(samples), ch)))
    if rate != TARGET_RATE:  # naive nearest-neighbour resample; fine for checks, not for training
        step = rate / TARGET_RATE
        samples = array.array("h", (samples[int(i * step)] for i in range(int(len(samples) / step))))
    return samples.tobytes()


def _dbfs(x: float) -> float:
    return 20 * math.log10(x / 32768) if x > 0 else -120.0


def analyse_pcm(pcm: bytes) -> tuple[float, float, float, float, float, str]:
    """Returns duration, rms dBFS, peak dBFS, clipping ratio, silence ratio, fingerprint."""
    s = array.array("h")
    s.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        s.byteswap()
    n = len(s)
    if n == 0:
        return 0.0, -120.0, -120.0, 0.0, 1.0, ""
    frame = TARGET_RATE * FRAME_MS // 1000
    energies: list[float] = []
    total_sq = 0.0
    peak = 0
    clipped = 0
    silent = 0
    for i in range(0, n, frame):
        chunk = s[i : i + frame]
        sq = sum(v * v for v in chunk)
        total_sq += sq
        mx = max(abs(min(chunk)), abs(max(chunk)))
        peak = max(peak, mx)
        clipped += sum(1 for v in chunk if v >= CLIP_LEVEL or v <= -CLIP_LEVEL)
        rms = math.sqrt(sq / len(chunk))
        if _dbfs(rms) < SILENCE_DBFS:
            silent += 1
        energies.append(math.log(rms + 1.0))
    # 1 bit per frame: did energy rise vs the previous frame? Robust to volume changes and re-encoding.
    bits = "".join("1" if energies[i] > energies[i - 1] else "0" for i in range(1, len(energies)))
    fingerprint = f"{int(bits, 2):x}:{len(bits)}" if bits else ""
    return (
        n / TARGET_RATE,
        _dbfs(math.sqrt(total_sq / n)),
        _dbfs(peak),
        clipped / n,
        silent / len(energies),
        fingerprint,
    )


def fingerprint_distance(a: str, b: str) -> float:
    """Fraction of differing bits (1.0 if lengths differ by more than 2 frames)."""
    try:
        va, la = a.split(":")
        vb, lb = b.split(":")
    except ValueError:
        return 1.0
    na, nb = int(la), int(lb)
    if not na or not nb or abs(na - nb) > 2:
        return 1.0
    n = min(na, nb)
    xa, xb = int(va, 16) >> (na - n), int(vb, 16) >> (nb - n)
    return bin(xa ^ xb).count("1") / n


def analyse_audio(path: Path, *, min_seconds: float = 0.3, max_seconds: float = 60.0) -> AudioReport:
    r = AudioReport()
    with path.open("rb") as f:
        head = f.read(16)
    r.format = sniff_format(head)
    if r.format is None:
        r.issues.append("Not a supported audio format (wav, mp3, flac, ogg/opus, m4a)")
        return r

    probe = _probe(path)
    if probe is None:
        r.notes.append("ffprobe not installed: metadata checks limited")
    elif "error" in probe:
        r.issues.append("File is corrupted or unreadable")  # ffprobe detail may contain server paths
        return r
    else:
        audio = next((st for st in probe.get("streams", []) if st.get("codec_type") == "audio"), None)
        if audio is None:
            r.issues.append("No audio stream found")
            return r
        r.codec = audio.get("codec_name")
        r.sample_rate = int(audio.get("sample_rate") or 0) or None
        r.channels = audio.get("channels")

    if r.format == "wav" and r.sample_rate is None:
        try:
            with wave.open(str(path), "rb") as w:
                r.sample_rate, r.channels = w.getframerate(), w.getnchannels()
        except (wave.Error, EOFError):
            r.issues.append("File is corrupted or unreadable")
            return r

    pcm = _decode(path, max_seconds)
    if not pcm:
        r.issues.append("Audio could not be decoded")
        return r
    r.pcm_sha256 = hashlib.sha256(pcm).hexdigest()
    (r.duration_s, r.rms_dbfs, r.peak_dbfs, r.clipping_ratio, r.silence_ratio, r.fingerprint) = analyse_pcm(pcm)

    if r.duration_s < min_seconds:
        r.issues.append(f"Too short ({r.duration_s:.2f}s < {min_seconds}s)")
    if r.duration_s > max_seconds:
        r.issues.append(f"Too long (> {max_seconds:.0f}s); split long recordings into utterances")
    if r.silence_ratio is not None and r.silence_ratio > 0.95:
        r.issues.append("Recording is (almost) silent")
    if r.sample_rate is not None and r.sample_rate < 8000:
        r.issues.append(f"Sample rate too low ({r.sample_rate} Hz)")
    elif r.sample_rate is not None and r.sample_rate < 16000:
        r.notes.append(f"Telephone-band audio ({r.sample_rate} Hz): good for phone-call models")
    if r.clipping_ratio is not None and r.clipping_ratio > 0.01:
        r.warnings.append(f"Clipping/distortion in {r.clipping_ratio:.1%} of samples")
    if r.rms_dbfs is not None and r.rms_dbfs < -40 and not r.issues:
        r.warnings.append(f"Very quiet recording ({r.rms_dbfs:.0f} dBFS)")
    if r.channels and r.channels > 2:
        r.warnings.append(f"{r.channels} channels; expected mono or stereo")
    if r.silence_ratio is not None and 0.6 < r.silence_ratio <= 0.95:
        r.warnings.append(f"Mostly silence ({r.silence_ratio:.0%}); trim leading/trailing silence")

    r.status = "invalid" if r.issues else ("warning" if r.warnings else "valid")
    return r


def decode_pcm16k(path: Path, max_seconds: float = 30.0) -> bytes | None:
    """Any audio file ffmpeg understands (webm/ogg/mp3/wav) -> 16 kHz mono int16 PCM bytes, or None."""
    return _decode(path, max_seconds)
