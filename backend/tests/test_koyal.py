"""Plivo Koyal voice (plan B). A fake Plivo answers: nothing is sent to the real service and nothing is paid."""

import base64
import json

import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.telephony.base import LiveCallsBlocked
from app.telephony.live import speech_engines
from app.voice.services import KoyalError, KoyalTTS, LanguageTTS


def fake_plivo(seen: list[httpx.Request], status: int = 200) -> httpx.MockTransport:
    pcm = (np.sin(np.arange(1600) / 5) * 8000).astype("<i2").tobytes()  # 0.1 s at 16 kHz

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if status != 200:
            return httpx.Response(status, text='{"error": "invalid voice_id"}')
        return httpx.Response(200, content=pcm, headers={"api-id": "test-1"})

    return httpx.MockTransport(handler)


def test_request_matches_plivos_api() -> None:
    seen: list[httpx.Request] = []
    tts = KoyalTTS("MA_TEST", "secret", voice_id="voice-hi-1", transport=fake_plivo(seen))
    audio = tts.synthesize("Namaste ji", "hi")
    [req] = seen
    assert req.method == "POST" and str(req.url) == "https://api.plivo.com/v1/Account/MA_TEST/TTS"
    assert req.headers["authorization"] == "Basic " + base64.b64encode(b"MA_TEST:secret").decode()
    body = json.loads(req.content)
    assert body["text"] == "Namaste ji" and body["model_id"] == "koyal-v1" and body["voice_id"] == "voice-hi-1"
    assert body["language"] == "hi" and body["pace"] == 1.0
    assert body["output_format"] == {"container": "raw", "encoding": "pcm_s16le", "sample_rate": 16000}
    assert audio.sr == 16000 and len(audio.pcm) == 1600 and tts.characters_sent == len("Namaste ji")


def test_english_lines_ask_for_indian_english_and_repeats_are_free() -> None:
    seen: list[httpx.Request] = []
    tts = KoyalTTS("MA_TEST", "secret", transport=fake_plivo(seen))
    tts.synthesize("Hello", "en")
    tts.synthesize("Hello", "en")  # cached: not sent (and not paid) twice
    assert len(seen) == 1 and json.loads(seen[0].content)["language"] == "en-IN"
    assert "voice_id" not in json.loads(seen[0].content)  # Koyal picks a voice when none is set


def test_errors_are_reported() -> None:
    tts = KoyalTTS("MA_TEST", "secret", transport=fake_plivo([], status=400))
    with pytest.raises(KoyalError, match="400"):
        tts.synthesize("Namaste", "hi")


@pytest.fixture
def plivo_settings(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    s = get_settings()
    monkeypatch.setattr(s, "plivo_auth_id", "MA_TEST")
    monkeypatch.setattr(s, "plivo_auth_token", SecretStr("secret"))
    return s


def test_live_calls_refuse_koyal_until_the_owner_approves(plivo_settings, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plivo_settings, "koyal_enabled", False)
    with pytest.raises(LiveCallsBlocked, match="not approved"):
        speech_engines({"engine": "plivo-koyal"})


def test_live_calls_use_koyal_for_hindi_once_approved(plivo_settings, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plivo_settings, "koyal_enabled", True)
    monkeypatch.setattr(plivo_settings, "koyal_voice_hi", "voice-hi-1")
    _, tts = speech_engines({"engine": "plivo-koyal"})
    assert isinstance(tts, LanguageTTS) and isinstance(tts.hindi, KoyalTTS) and tts.hindi.voice_id == "voice-hi-1"
