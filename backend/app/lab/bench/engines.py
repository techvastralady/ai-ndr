"""Engine adapters for benchmarking. Heavy libraries are imported lazily inside `load()`.

Status of each adapter is stated honestly in `VERIFIED`: an adapter is only "verified" once it has produced
results in a real run on this project. Unverified adapters follow the model card's documented usage and may need
small fixes the first time they run (most likely in the Colab/Kaggle notebooks).
"""

import io
import math
import os
import struct
import time
import wave
from abc import ABC, abstractmethod
from typing import Any

LANG_NAMES = {"hi": "hindi", "en": "english"}

# Updated by hand after a real run (see docs/AI_MODEL_EVALUATION.md).
VERIFIED: dict[str, bool] = {
    "mock-asr": True,
    "mock-tts": True,
    "hf-whisper": False,
    "faster-whisper": False,
    "nemo-indicconformer": False,
    "indic-parler-tts": False,
    "maya2-native": False,
}


def _device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def _wav_to_float(wav: bytes) -> tuple[list[float], int]:
    with wave.open(io.BytesIO(wav), "rb") as w:
        rate, n = w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    return [s / 32768 for s in samples], rate


def _float_to_wav(samples: Any, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", max(-32768, min(32767, int(float(v) * 32767)))) for v in samples))
    return buf.getvalue()


class ASREngine(ABC):
    name: str = "asr"
    is_mock = False

    def __init__(self, model_id: str = "", **options: Any) -> None:
        self.model_id = model_id
        self.options = options

    def load(self) -> None:  # noqa: B027 - optional hook
        """Download/load weights. Called once, outside the timed section."""

    @abstractmethod
    def transcribe(self, wav: bytes, language: str | None) -> str: ...

    def info(self) -> dict[str, Any]:
        return {
            "engine": self.name,
            "model_id": self.model_id,
            "device": _device(),
            "verified": VERIFIED.get(self.name),
            "options": self.options,
        }


class TTSEngine(ABC):
    name: str = "tts"
    is_mock = False

    def __init__(self, model_id: str = "", **options: Any) -> None:
        self.model_id = model_id
        self.options = options

    def load(self) -> None:  # noqa: B027
        """Download/load weights."""

    @abstractmethod
    def synthesize(self, text: str, language: str, voice: str | None = None) -> tuple[bytes, float | None]:
        """Returns (wav bytes, time to first audio chunk in seconds if the engine streams, else None)."""

    def info(self) -> dict[str, Any]:
        return {
            "engine": self.name,
            "model_id": self.model_id,
            "device": _device(),
            "verified": VERIFIED.get(self.name),
            "options": self.options,
        }


# ------------------------------------------------------------------------------------------------ mocks


class MockASR(ASREngine):
    """Test double for the harness itself. NOT a model: it returns the reference with deterministic damage."""

    name = "mock-asr"
    is_mock = True

    def __init__(self, model_id: str = "mock", **options: Any) -> None:
        super().__init__(model_id, **options)
        self.expected = ""  # the runner sets the reference before each call (mocks only)
        self.drop_every = int(options.get("drop_every", 0))

    def transcribe(self, wav: bytes, language: str | None) -> str:
        words = self.expected.split()
        if self.drop_every:
            words = [w for i, w in enumerate(words) if (i + 1) % self.drop_every]
        return " ".join(words)


class MockTTS(TTSEngine):
    """Test double: a tone whose length grows with the text. NOT speech."""

    name = "mock-tts"
    is_mock = True

    def synthesize(self, text: str, language: str, voice: str | None = None) -> tuple[bytes, float | None]:
        rate = 16000
        seconds = 0.3 + 0.06 * len(text)
        samples = [0.2 * math.sin(2 * math.pi * 330 * i / rate) for i in range(int(seconds * rate))]
        return _float_to_wav(samples, rate), None


# ------------------------------------------------------------------------------------------------ ASR


class HFWhisper(ASREngine):
    """openai/whisper-* (and IndicWhisper exports) via transformers. Usage per the Whisper model cards."""

    name = "hf-whisper"

    def load(self) -> None:
        import torch
        from transformers import pipeline

        dev = _device()
        self.pipe = pipeline(
            "automatic-speech-recognition",
            model=self.model_id or "openai/whisper-small",
            torch_dtype=torch.float16 if dev == "cuda" else torch.float32,
            device=dev,
        )

    def transcribe(self, wav: bytes, language: str | None) -> str:
        samples, rate = _wav_to_float(wav)
        import numpy as np

        kwargs: dict[str, Any] = {"task": "transcribe"}
        if language in LANG_NAMES:
            kwargs["language"] = LANG_NAMES[language]
        out = self.pipe({"raw": np.asarray(samples, dtype=np.float32), "sampling_rate": rate}, generate_kwargs=kwargs)
        return str(out["text"]).strip()


class FasterWhisper(ASREngine):
    """CTranslate2 Whisper (e.g. Systran/faster-whisper-small); fast on CPU with int8."""

    name = "faster-whisper"

    def load(self) -> None:
        from faster_whisper import WhisperModel

        dev = _device()
        self.model = WhisperModel(
            self.model_id or "small",
            device=dev,
            compute_type=self.options.get("compute_type", "float16" if dev == "cuda" else "int8"),
            cpu_threads=int(self.options.get("cpu_threads", os.cpu_count() or 4)),
        )

    def transcribe(self, wav: bytes, language: str | None) -> str:
        import numpy as np

        # Pass decoded samples directly: avoids faster-whisper's PyAV decoder (version mismatches break it).
        samples, rate = _wav_to_float(wav)
        if rate != 16000:
            raise ValueError(f"expected 16 kHz audio from the benchmark conditions, got {rate}")
        segments, _ = self.model.transcribe(
            np.asarray(samples, dtype=np.float32),
            language=language if language in LANG_NAMES else None,
            beam_size=int(self.options.get("beam_size", 1)),
            vad_filter=False,
        )
        return " ".join(s.text.strip() for s in segments)


class NemoIndicConformer(ASREngine):
    """ai4bharat/indic-conformer-600m-multilingual via NeMo. Needs a GPU notebook (NeMo is not Windows-friendly).
    Per the model card: model.transcribe([...], batch_size=1, language_id='hi') after choosing the decoder."""

    name = "nemo-indicconformer"

    def load(self) -> None:
        import nemo.collections.asr as nemo_asr

        self.model = nemo_asr.models.ASRModel.from_pretrained(
            self.model_id or "ai4bharat/indic-conformer-600m-multilingual"
        )
        self.model.eval()
        if hasattr(self.model, "cur_decoder"):
            self.model.cur_decoder = self.options.get("decoder", "ctc")

    def transcribe(self, wav: bytes, language: str | None) -> str:
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
            path = f.name
        try:
            out = self.model.transcribe([path], batch_size=1, language_id=language or "hi")
        finally:
            os.unlink(path)
        first = out[0] if isinstance(out, list) else out
        if isinstance(first, list):
            first = first[0]
        return str(getattr(first, "text", first)).strip()


# ------------------------------------------------------------------------------------------------ TTS


class IndicParlerTTS(TTSEngine):
    """ai4bharat/indic-parler-tts: text + a natural-language voice description (model card usage)."""

    name = "indic-parler-tts"
    DEFAULT_VOICES = {
        "hi": "Divya's voice is clear and friendly, speaking at a moderate pace with very clear audio.",
        "en": "Mary speaks clearly and politely at a moderate pace with very clear audio.",
    }

    def load(self) -> None:
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer

        mid = self.model_id or "ai4bharat/indic-parler-tts"
        self.dev = _device()
        self.model = ParlerTTSForConditionalGeneration.from_pretrained(mid).to(self.dev)
        self.tok = AutoTokenizer.from_pretrained(mid)
        self.desc_tok = AutoTokenizer.from_pretrained(self.model.config.text_encoder._name_or_path)

    def synthesize(self, text: str, language: str, voice: str | None = None) -> tuple[bytes, float | None]:
        desc = voice or self.DEFAULT_VOICES.get(language, self.DEFAULT_VOICES["en"])
        d = self.desc_tok(desc, return_tensors="pt").to(self.dev)
        p = self.tok(text, return_tensors="pt").to(self.dev)
        audio = self.model.generate(
            input_ids=d.input_ids,
            attention_mask=d.attention_mask,
            prompt_input_ids=p.input_ids,
            prompt_attention_mask=p.attention_mask,
        )
        return _float_to_wav(audio.cpu().numpy().squeeze(), self.model.config.sampling_rate), None


class Maya2Native(TTSEngine):
    """maya-research/maya2-native through its local streaming server (the card documents /v1/tts/stream).
    UNVERIFIED: request/response fields must be confirmed against the card in the GPU notebook before trusting
    results. Measures time-to-first-audio, which is what matters for phone calls."""

    name = "maya2-native"

    def load(self) -> None:
        self.url = self.options.get("server_url", "ws://127.0.0.1:8000/v1/tts/stream")

    def synthesize(self, text: str, language: str, voice: str | None = None) -> tuple[bytes, float | None]:
        import json

        from websockets.sync.client import connect

        start = time.perf_counter()
        first: float | None = None
        chunks: list[bytes] = []
        with connect(self.url) as ws:
            ws.send(json.dumps({"text": text, "language": language, "voice": voice or self.options.get("voice")}))
            for msg in ws:
                if isinstance(msg, bytes):
                    if first is None:
                        first = time.perf_counter() - start
                    chunks.append(msg)
                elif json.loads(msg).get("done"):
                    break
        rate = int(self.options.get("sample_rate", 24000))
        pcm = b"".join(chunks)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        return buf.getvalue(), first


ASR_ENGINES: dict[str, type[ASREngine]] = {e.name: e for e in (MockASR, HFWhisper, FasterWhisper, NemoIndicConformer)}
TTS_ENGINES: dict[str, type[TTSEngine]] = {e.name: e for e in (MockTTS, IndicParlerTTS, Maya2Native)}
