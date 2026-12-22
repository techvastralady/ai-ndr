"""Generate small test audio in memory (no fixtures on disk, no real voices)."""

import io
import math
import struct
import wave


def wav_bytes(
    seconds: float = 1.5,
    rate: int = 16000,
    amp: float = 0.3,
    freq: float = 440.0,
    wobble: float = 3.0,
    channels: int = 1,
    silent: bool = False,
) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(seconds * rate)):
            env = 0.5 + 0.5 * math.sin(i / rate * wobble)  # varying loudness -> a meaningful fingerprint
            v = 0 if silent else int(max(-1.0, min(1.0, amp * env * math.sin(2 * math.pi * freq * i / rate))) * 32767)
            frames += struct.pack("<h", v) * channels
        w.writeframes(bytes(frames))
    return buf.getvalue()
