"""Speech services behind small interfaces, so mock and real engines are interchangeable.

ASR:  OracleASR (test double that knows what the simulated customer said) · WhisperASR (faster-whisper, guarded).
TTS:  MockTTS (speech-like noise, right duration) · SapiTTS (Windows built-in voices, English only on this PC).
No engine here downloads anything by itself except WhisperASR, whose weights are already approved and cached.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.voice.audio import SR, Audio, read_wav, speech_like, to_16k


@dataclass
class ASRResult:
    text: str
    latency_s: float
    language: str | None = None
    note: str | None = None  # e.g. "timeout", "too_short", "loop_guard"


class ASR(Protocol):
    name: str

    def transcribe(
        self, audio: Audio, language: str | None, *, window_ms: tuple[int, int] | None = None
    ) -> ASRResult: ...


class TTS(Protocol):
    name: str

    def synthesize(self, text: str, language: str) -> Audio: ...


# ---------------------------------------------------------------- test doubles
@dataclass
class SpeechLog:
    """What the simulated customer said and when (ms on the call clock). Shared with OracleASR."""

    entries: list[tuple[int, int, str]] = field(default_factory=list)

    def said(self, t0: int, t1: int, text: str) -> None:
        self.entries.append((t0, t1, text))

    def between(self, t0: int, t1: int) -> str:
        return " ".join(txt for a, b, txt in self.entries if a < t1 and b > t0 and txt).strip()


class OracleASR:
    """Returns exactly what the simulated customer said in that time window.

    Tests the PIPELINE (turn-taking, barge-in, guards, saving) separately from recognition quality, which the
    benchmark measures. Optional word error injection makes it imperfect on purpose."""

    name = "oracle"

    def __init__(self, log: SpeechLog, *, drop_every: int = 0, latency_s: float = 0.0) -> None:
        self.log, self.drop_every, self.latency_s = log, drop_every, latency_s

    def transcribe(self, audio: Audio, language: str | None, *, window_ms: tuple[int, int] | None = None) -> ASRResult:
        text = self.log.between(*window_ms) if window_ms else ""
        if self.drop_every and text:
            words = text.split()
            text = " ".join(w for i, w in enumerate(words, 1) if i % self.drop_every)
        return ASRResult(text, self.latency_s, language)


class MockTTS:
    name = "mock"

    def __init__(self, words_per_s: float = 2.8, seed: int = 0) -> None:
        self.words_per_s, self.seed = words_per_s, seed

    def synthesize(self, text: str, language: str) -> Audio:
        words = max(1, len(text.split()))
        seed = self.seed + int(hashlib.sha256(text.encode()).hexdigest()[:6], 16)
        return Audio(speech_like(words / self.words_per_s, seed=seed), SR)


# ---------------------------------------------------------------- real engines
class WhisperASR:
    """faster-whisper with guards so one bad clip can never stall a call.

    Phase 6 benchmark: one noisy Hindi clip looped for ~115 minutes with default decoding. Guards here:
    greedy decoding, no temperature fallback, no conditioning on previous text, a token budget proportional to
    the clip length, and skipping clips that are too short or too long."""

    name = "faster-whisper"

    def __init__(
        self,
        model_id: str | None = None,
        *,
        english_model_id: str | None = None,
        cpu_threads: int = 8,
        tokens_per_second: float = 6.0,
        max_clip_s: float = 20.0,
    ) -> None:
        """english_model_id: a smaller model for English turns (Whisper base: ~3x faster on this PC with near-equal
        English accuracy, useless for Hindi; measured 2026-12-23)."""
        # NDR_ASR_MODEL: a local model folder, e.g. the owner's private fine-tuned model (never committed)
        model_id = model_id or os.environ.get("NDR_ASR_MODEL") or "Systran/faster-whisper-small"
        self.model_id, self.english_model_id, self.cpu_threads = model_id, english_model_id, cpu_threads
        self.tokens_per_second, self.max_clip_s = tokens_per_second, max_clip_s
        self._model: Any = None
        self._en_model: Any = None
        self._lock = threading.Lock()

    def _load(self, model_id: str) -> Any:
        from faster_whisper import WhisperModel

        return WhisperModel(model_id, device="cpu", compute_type="int8", cpu_threads=self.cpu_threads)

    def load(self) -> None:
        if self._model is None:
            self._model = self._load(self.model_id)
        if self.english_model_id and self._en_model is None:
            self._en_model = self._load(self.english_model_id)

    def transcribe(self, audio: Audio, language: str | None, *, window_ms: tuple[int, int] | None = None) -> ASRResult:
        t0 = time.perf_counter()
        secs = audio.seconds
        if secs < 0.3:
            return ASRResult("", 0.0, language, "too_short")
        if secs > self.max_clip_s:
            audio = Audio(audio.pcm[: int(self.max_clip_s * audio.sr)], audio.sr)
            secs = self.max_clip_s
        self.load()
        x = audio.pcm.astype(np.float32) / 32768.0
        budget = int(10 + self.tokens_per_second * secs)
        model = self._en_model if (language == "en" and self._en_model is not None) else self._model
        with self._lock:  # CTranslate2 model is used by one call at a time here
            segments, info = model.transcribe(
                x,
                language=language,
                beam_size=1,
                temperature=0.0,
                condition_on_previous_text=False,
                without_timestamps=True,
                max_new_tokens=min(budget, 440),
                vad_filter=False,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
        words = text.split()
        note = None
        if len(words) > 8 and len(set(words)) < len(words) / 3:  # repetition loop: do not trust it
            text, note = "", "loop_guard"
        return ASRResult(text, time.perf_counter() - t0, getattr(info, "language", language), note)


class PiperTTS:
    """Hindi voices from the Piper project, run locally on CPU (~14x faster than real time on the dev PC).

    EVALUATION ONLY: the Hindi voices' data licences are non-commercial (pratham, priyamvada: CC BY-NC-SA 4.0) or
    unconfirmed for commercial use (rohan), and the piper-tts runtime is GPL-3.0. It is not a project dependency and
    live calls refuse it. Text is converted from romanised Hinglish to Devanagari first."""

    name = "piper-hindi"
    VOICES = ("priyamvada", "pratham", "rohan")

    def __init__(self, voice: str = "priyamvada", model_dir: Path | None = None) -> None:
        if voice not in self.VOICES:
            raise ValueError(f"Unknown Piper Hindi voice: {voice}")
        self.voice_name = voice
        self.model_dir = model_dir or default_piper_dir()
        self._voice: Any = None
        self._cache: dict[str, Audio] = {}
        self._lock = threading.Lock()

    @staticmethod
    def available(model_dir: Path | None = None, voice: str = "priyamvada") -> bool:
        import importlib.util

        d = model_dir or default_piper_dir()
        return importlib.util.find_spec("piper") is not None and (d / f"hi_IN-{voice}-medium.onnx").exists()

    def synthesize(self, text: str, language: str) -> Audio:
        import io
        import wave

        from app.voice.hinglish import to_devanagari

        if text in self._cache:
            return self._cache[text]
        with self._lock:
            if self._voice is None:
                from piper import PiperVoice

                self._voice = PiperVoice.load(str(self.model_dir / f"hi_IN-{self.voice_name}-medium.onnx"))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                self._voice.synthesize_wav(to_devanagari(text), wf)
        audio = read_wav(buf.getvalue())
        if len(self._cache) < 500:
            self._cache[text] = audio
        return audio


class KokoroTTS:
    """English voices from Kokoro-82M (weights Apache-2.0), run locally on CPU via ONNX (kokoro-onnx).

    The runtime's phonemizer is espeak-ng (GPL-3.0): kokoro-onnx is installed in the local venv only, not a project
    dependency, until a licence review for production. Output is resampled to the 16 kHz pipeline rate."""

    name = "kokoro-english"
    VOICES = ("af_heart", "af_bella", "bf_emma", "af_nicole")
    MODEL, VOICES_FILE = "kokoro-v1.0.int8.onnx", "voices-v1.0.bin"

    def __init__(self, voice: str = "af_heart", model_dir: Path | None = None, speed: float = 1.0) -> None:
        if voice not in self.VOICES:
            raise ValueError(f"Unknown Kokoro voice: {voice}")
        self.voice_name, self.speed = voice, speed
        self.model_dir = model_dir or default_kokoro_dir()
        self._k: Any = None
        self._cache: dict[str, Audio] = {}
        self._lock = threading.Lock()

    @classmethod
    def available(cls, model_dir: Path | None = None) -> bool:
        import importlib.util

        d = model_dir or default_kokoro_dir()
        return importlib.util.find_spec("kokoro_onnx") is not None and (d / cls.MODEL).exists()

    def synthesize(self, text: str, language: str) -> Audio:
        if text in self._cache:
            return self._cache[text]
        with self._lock:
            if self._k is None:
                from kokoro_onnx import Kokoro

                self._k = Kokoro(str(self.model_dir / self.MODEL), str(self.model_dir / self.VOICES_FILE))
            lang = "en-gb" if self.voice_name.startswith("b") else "en-us"
            samples, sr = self._k.create(text, voice=self.voice_name, speed=self.speed, lang=lang)
        pcm = (np.clip(np.asarray(samples), -1.0, 1.0) * 32767).astype(np.int16)
        audio = to_16k(Audio(pcm, int(sr)))
        if len(self._cache) < 500:
            self._cache[text] = audio
        return audio


class KoyalError(RuntimeError):
    pass


class KoyalTTS:
    """Plivo's Koyal text-to-speech over HTTP (owner's plan B, 2026-12-25). PAID per character: only used when
    KOYAL_ENABLED=true (owner approval). Request format as in Plivo's own Pipecat integration: POST
    /v1/Account/{auth_id}/TTS with Basic auth; JSON {text, model_id, voice_id, language, pace, output_format};
    the reply is raw 16-bit little-endian mono PCM at the requested sample rate."""

    name = "plivo-koyal"
    API = "https://api.plivo.com"

    def __init__(
        self,
        auth_id: str,
        auth_token: str,
        *,
        voice_id: str | None = None,
        language: str = "hi",
        pace: float = 1.0,
        sample_rate: int = SR,
        model_id: str = "koyal-v1",
        base_url: str = API,
        transport: Any = None,
        timeout: float = 15.0,
    ) -> None:
        self.auth_id, self._token = auth_id, auth_token
        self.voice_id, self.language, self.pace = voice_id, language, pace
        self.sample_rate, self.model_id = sample_rate, model_id
        self.url = f"{base_url.rstrip('/')}/v1/Account/{auth_id}/TTS"
        self._transport, self._timeout = transport, timeout
        self._cache: dict[str, Audio] = {}
        self.characters_sent = 0  # for cost tracking (₹ per 1,000 characters)

    def synthesize(self, text: str, language: str) -> Audio:
        import httpx

        if text in self._cache:
            return self._cache[text]
        lang = "en-IN" if language == "en" else self.language
        body: dict[str, Any] = {
            "text": text,
            "model_id": self.model_id,
            "language": lang,
            "pace": self.pace,
            "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": self.sample_rate},
        }
        if self.voice_id:
            body["voice_id"] = self.voice_id
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            try:
                r = client.post(self.url, json=body, auth=(self.auth_id, self._token))
            except httpx.HTTPError as exc:
                raise KoyalError(f"Koyal request failed: {exc!r}") from exc
        if r.status_code != 200:
            raise KoyalError(f"Koyal error (status {r.status_code}): {r.text[:200]}")
        self.characters_sent += len(text)
        data = r.content[: len(r.content) // 2 * 2]
        audio = Audio(np.frombuffer(data, dtype="<i2").astype(np.int16), self.sample_rate)
        if self.sample_rate != SR:
            audio = to_16k(audio)
        if len(self._cache) < 500:
            self._cache[text] = audio
        return audio


class LanguageTTS:
    """Picks the voice by the language of each sentence: English lines in the English voice, Hindi lines in the
    Hindi voice (a call can switch language half-way)."""

    def __init__(self, hindi: TTS, english: TTS) -> None:
        self.hindi, self.english = hindi, english
        self.name = f"{hindi.name}+{english.name}" if hindi is not english else hindi.name

    def synthesize(self, text: str, language: str) -> Audio:
        return (self.english if language == "en" else self.hindi).synthesize(text, language)


def english_voice(voice: dict[str, Any]) -> "KokoroTTS | None":
    """The natural English voice when it is installed (owner's choice 2026-12-24: Heart, af_heart)."""
    name = str(voice.get("english_voice") or "af_heart")
    if not KokoroTTS.available():
        return None
    return KokoroTTS(name if name in KokoroTTS.VOICES else "af_heart")


def default_kokoro_dir() -> Path:
    return Path(os.environ.get("NDR_KOKORO_DIR") or Path.home() / ".ndr-data" / "kokoro")


def default_piper_dir() -> Path:
    return Path(os.environ.get("NDR_PIPER_DIR") or Path.home() / ".ndr-data" / "piper")


class SapiTTS:
    """Windows' built-in voices through PowerShell (no install). This PC has English voices only (David, Zira):
    Hindi needs a Windows language pack or an open TTS model, both owner decisions."""

    name = "windows-sapi"
    # Declared here so the types are known on every platform (on Linux mypy treats __init__ as unreachable).
    voice: str
    rate: int
    cache: Path
    _ps: str

    def __init__(self, voice: str = "Microsoft Zira Desktop", rate: int = 0, cache_dir: Path | None = None) -> None:
        if sys.platform != "win32":
            raise RuntimeError("SapiTTS needs Windows")
        self.voice, self.rate = voice, rate
        self.cache = cache_dir or Path(tempfile.gettempdir()) / "ndr-sapi"
        self.cache.mkdir(parents=True, exist_ok=True)
        ps = shutil.which("powershell")
        if ps is None:
            raise RuntimeError("PowerShell not found")
        self._ps = ps

    def synthesize(self, text: str, language: str) -> Audio:
        key = hashlib.sha256(f"{self.voice}|{self.rate}|{text}".encode()).hexdigest()[:20]
        out = self.cache / f"{key}.wav"
        if not out.exists():
            # The text and paths travel as environment variables, never inside the script: nothing to inject.
            script = (
                "Add-Type -AssemblyName System.Speech;"
                "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                "$s.SelectVoice($env:NDR_TTS_VOICE);$s.Rate=[int]$env:NDR_TTS_RATE;"
                "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
                "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);"
                "$s.SetOutputToWaveFile($env:NDR_TTS_OUT,$f);$s.Speak($env:NDR_TTS_TEXT);$s.Dispose()"
            )
            env = {
                **os.environ,
                "NDR_TTS_VOICE": self.voice,
                "NDR_TTS_RATE": str(int(self.rate)),
                "NDR_TTS_OUT": str(out),
                "NDR_TTS_TEXT": text,
            }
            subprocess.run(  # noqa: S603 - fixed script, inputs via env, resolved executable
                [self._ps, "-NoProfile", "-NonInteractive", "-Command", script],
                check=True,
                capture_output=True,
                timeout=60,
                env=env,
            )
        return read_wav(out.read_bytes())
