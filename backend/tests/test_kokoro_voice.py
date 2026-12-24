"""Kokoro English voice + Whisper base for English turns (owner approved 2026-12-23). No model is loaded here."""

from pathlib import Path

import pytest

from app.telephony.base import LiveCallsBlocked
from app.telephony.live import speech_engines
from app.voice.audio import Audio
from app.voice.services import KokoroTTS, LanguageTTS, WhisperASR


def test_kokoro_not_available_without_model_files(tmp_path: Path) -> None:
    assert not KokoroTTS.available(tmp_path)
    with pytest.raises(ValueError):
        KokoroTTS("not-a-voice")


def test_live_call_refuses_kokoro_when_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(KokoroTTS, "available", classmethod(lambda cls, model_dir=None: False))
    with pytest.raises(LiveCallsBlocked, match="Kokoro"):
        speech_engines({"engine": "kokoro-english", "voice_name": "af_heart"})


def test_live_call_uses_kokoro_and_fast_english_recognition(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(KokoroTTS, "available", classmethod(lambda cls, model_dir=None: True))
    asr, tts = speech_engines({"engine": "kokoro-english", "voice_name": "bf_emma"})
    assert isinstance(tts, LanguageTTS) and isinstance(tts.english, KokoroTTS) and tts.english.voice_name == "bf_emma"
    assert isinstance(asr, WhisperASR) and asr.english_model_id == "Systran/faster-whisper-base"
    _, tts2 = speech_engines({"engine": "kokoro-english", "voice_name": "unknown"})
    assert tts2.english.voice_name == "af_heart"  # type: ignore[attr-defined]


def test_each_sentence_uses_the_voice_of_its_language() -> None:
    import numpy as np

    class Voice:
        def __init__(self, name: str) -> None:
            self.name, self.said = name, []  # type: list[str]

        def synthesize(self, text, language):  # type: ignore[no-untyped-def]
            self.said.append(text)
            return Audio(np.zeros(160, dtype=np.int16))

    hindi, english = Voice("hindi"), Voice("english")
    tts = LanguageTTS(hindi, english)  # type: ignore[arg-type]
    tts.synthesize("Namaste ji", "hi")
    tts.synthesize("Hello, this is Riya", "en")
    assert hindi.said == ["Namaste ji"] and english.said == ["Hello, this is Riya"]


def test_english_turns_use_the_english_model() -> None:
    import numpy as np

    class Fake:
        def __init__(self, tag: str) -> None:
            self.tag, self.calls = tag, 0

        def transcribe(self, x, **kw):  # type: ignore[no-untyped-def]
            self.calls += 1
            return iter([type("S", (), {"text": self.tag})()]), type("I", (), {"language": kw.get("language")})()

    asr = WhisperASR(english_model_id="base")
    asr._model, asr._en_model = Fake("hindi-model"), Fake("english-model")
    audio = Audio(np.zeros(16000, dtype=np.int16))
    assert asr.transcribe(audio, "en").text == "english-model"
    assert asr.transcribe(audio, "hi").text == "hindi-model"


def test_asr_model_can_point_to_a_local_private_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NDR_ASR_MODEL", raising=False)
    assert WhisperASR().model_id == "Systran/faster-whisper-small"
    monkeypatch.setenv("NDR_ASR_MODEL", "/models/whisper-small-ndr-v1")
    assert WhisperASR().model_id == "/models/whisper-small-ndr-v1"
    assert WhisperASR("explicit").model_id == "explicit"
