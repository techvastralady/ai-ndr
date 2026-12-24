"""Hindi voice support: Hinglish → Devanagari, spoken numbers, the simulator speech endpoint, licence gate."""

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.telephony.base import LiveCallsBlocked
from app.telephony.live import speech_engines
from app.voice.audio import SR, Audio, speech_like
from app.voice.hinglish import hindi_number, phonetic, to_devanagari, unknown_words
from tests.conftest import Seed, login


@pytest.mark.parametrize(
    ("n", "spoken"),
    [
        (0, "शून्य"),
        (23, "तेईस"),
        (99, "निन्यानवे"),
        (799, "सात सौ निन्यानवे"),
        (1299, "एक हज़ार दो सौ निन्यानवे"),
        (150000, "एक लाख पचास हज़ार"),
    ],
)
def test_hindi_numbers(n: int, spoken: str) -> None:
    assert hindi_number(n) == spoken


def test_agent_lines_become_natural_devanagari() -> None:
    out = to_devanagari("Toh parcel 23 December ko Shanti Nagar par aayega, aur 799 rupaye ready rakhna hai. Sahi hai?")
    assert out == "तो पार्सल तेईस दिसंबर को शांति नगर पर आएगा, और सात सौ निन्यानवे रुपये रेडी रखना है। सही है?"
    assert to_devanagari("Main baad mein call karti hoon.") == "मैं बाद में कॉल करती हूँ।"
    assert to_devanagari("Number hai 5555501234") == "नंबर है " + " ".join(
        ["पाँच"] * 5 + ["शून्य", "एक", "दो", "तीन", "चार"]
    )  # phone numbers digit by digit


def test_unknown_words_use_phonetic_rules() -> None:
    assert phonetic("Meena") == "मीना" and phonetic("Deepak") == "दीपक"  # spelling decides the vowels
    assert to_devanagari("Kumar") == "कुमार"  # ambiguous spellings of common names come from the lexicon
    assert unknown_words("Kya Deepak ji hain?") == ["Deepak"]


def test_every_kit_reply_converts_without_latin_letters() -> None:
    import re

    from app.agent.kit import get_kit

    for i in get_kit().intents.values():
        text = re.sub(r"\{\{\w+\}\}", "", i.reply_hinglish)
        assert not re.search(r"[A-Za-z]", to_devanagari(text)), i.id


def test_non_commercial_voice_is_refused_for_live_calls() -> None:
    with pytest.raises(LiveCallsBlocked, match="non-commercial"):
        speech_engines({"engine": "piper-hindi", "voice_name": "priyamvada"})


async def test_simulator_speech_endpoint(
    app: FastAPI, client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import agent as agent_api

    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    sid = (await client.post(f"/brands/{a}/agent/sessions", headers=h, json={})).json()["session_id"]
    r = await client.get(f"/brands/{a}/agent/sessions/{sid}/speech/0", headers=h)
    assert r.status_code == 404  # brand voice is the mock: the browser uses a local voice instead

    class FakeTTS:
        def synthesize(self, text: str, language: str) -> Audio:
            assert text.startswith("Namaste")
            return Audio(speech_like(0.5), SR)

    monkeypatch.setattr(agent_api, "server_tts", lambda voice, language="hi": FakeTTS())
    r = await client.get(f"/brands/{a}/agent/sessions/{sid}/speech/0", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert (await client.get(f"/brands/{a}/agent/sessions/{sid}/speech/9", headers=h)).status_code == 404
    hb = await login(client, "admin-b@example.com")
    assert (await client.get(f"/brands/{seed.brand_b.id}/agent/sessions/{sid}/speech/0", headers=hb)).status_code == 404
