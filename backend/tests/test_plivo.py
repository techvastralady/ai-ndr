"""Plivo live-call support, tested only against fakes: no request ever reaches Plivo or a phone network."""

import asyncio
import base64
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.agent.engine import DialogEngine
from app.agent.evaluation import NOON, sample_context
from app.agent.kit import get_kit
from app.agent.tools import InMemoryToolExecutor
from app.core.config import Settings
from app.db.session import set_tenant
from app.models import AuditLog
from app.models.enums import CallStatus
from app.telephony.base import CallRequest, CallResult, LiveCallsBlocked
from app.telephony.live import REGISTRY, LiveCall, StreamBridge
from app.telephony.plivo import (
    PlivoClient,
    _sign,
    signature_base,
    stream_signature_base,
    stream_xml,
    valid_signature,
    ws_url,
)
from app.telephony.registry import assert_call_allowed
from app.voice.audio import FRAME, SR, mulaw_encode, resample
from app.voice.customer import Line, SimulatedCustomer, cooperative
from app.voice.services import MockTTS, OracleASR, SpeechLog
from app.voice.session import Guards, VoiceCall
from tests.conftest import Seed, login

TOKEN = "test-auth-token-not-real"
PUBLIC = "https://ndr.example.com"


# ---------------------------------------------------------------- config safety
def _pilot(**kw: object) -> Settings:
    base = dict(
        app_profile="pilot",
        app_secret_key="x" * 40,
        credentials_encryption_key="k" * 44,
        cookie_secure=True,
        telephony_provider="plivo",
        telephony_live_calls_enabled=True,
    )
    return Settings(**{**base, **kw})  # type: ignore[arg-type]


def test_live_plivo_needs_credentials_https_and_allow_list() -> None:
    with pytest.raises(ValidationError, match="PLIVO_AUTH_ID"):
        _pilot()
    full = dict(plivo_auth_id="MA_TEST", plivo_auth_token="t", plivo_from_number="+918000000000")
    with pytest.raises(ValidationError, match="https"):
        _pilot(**full, public_base_url="http://ndr.example.com", telephony_allowed_numbers="+919876543210")
    with pytest.raises(ValidationError, match="TELEPHONY_ALLOWED_NUMBERS"):
        _pilot(**full, public_base_url=PUBLIC)
    s = _pilot(**full, public_base_url=PUBLIC, telephony_allowed_numbers="98765 43210")
    assert s.telephony_allowed_numbers == ["+919876543210"]
    with pytest.raises(ValidationError, match="free_dev"):  # the original rail still holds
        Settings(telephony_provider="plivo", telephony_live_calls_enabled=True)


def test_only_allow_listed_numbers_can_be_dialled() -> None:
    s = Settings()
    s.telephony_live_calls_enabled = True
    s.telephony_allowed_numbers = ["+919876543210"]

    class P:
        name = "plivo"

    req = CallRequest(uuid.uuid4(), uuid.uuid4(), "+919876543211", "hi", 1)
    with pytest.raises(LiveCallsBlocked, match="TELEPHONY_ALLOWED_NUMBERS"):
        assert_call_allowed(s, P(), req)  # type: ignore[arg-type]
    req.to_phone = "+919876543210"
    assert_call_allowed(s, P(), req)  # type: ignore[arg-type]


# ---------------------------------------------------------------- signatures, XML, REST
def test_v3_signature_post_get_and_rotation() -> None:
    url = f"{PUBLIC}/telephony/plivo/answer/abc"
    params = {"To": "919876543210", "CallUUID": "u-1", "From": "918000000000"}
    base = signature_base("POST", url, "n123", params)
    assert base == f"{url}CallUUIDu-1From918000000000To919876543210.n123"
    good = _sign(base, TOKEN)
    assert valid_signature(good, base, TOKEN)
    assert valid_signature(f"old-signature, {good}", base, TOKEN)  # several active tokens
    assert not valid_signature(good, base.replace("u-1", "u-2"), TOKEN)
    assert not valid_signature(None, base, TOKEN)
    assert signature_base("GET", url + "?a=1", "n") == url + "?a=1.n"
    assert stream_signature_base("wss://h/p%20q/s?b=2&a=1", "n") == "wss://h/p q/s?a=1&b=2.n"


def test_stream_xml_and_ws_url() -> None:
    u = ws_url(PUBLIC + "/", "/telephony/plivo/stream/tok")
    assert u == "wss://ndr.example.com/telephony/plivo/stream/tok"
    x = stream_xml(u + "?a=1&b=2")
    assert 'bidirectional="true"' in x and 'keepCallAlive="true"' in x and "audio/x-mulaw;rate=8000" in x
    assert "a=1&amp;b=2" in x


async def test_create_call_request_shape() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(url=str(req.url), auth=req.headers["authorization"], body=json.loads(req.content))
        return httpx.Response(201, json={"message": "call fired", "request_uuid": "req-1", "api_id": "a"})

    c = PlivoClient("MA_TEST", TOKEN, transport=httpx.MockTransport(handler))
    rid = await c.create_call(
        from_="+918000000000", to="+919876543210", answer_url=f"{PUBLIC}/a", hangup_url=f"{PUBLIC}/h"
    )
    assert rid == "req-1" and seen["url"] == "https://api.plivo.com/v1/Account/MA_TEST/Call/"
    assert str(seen["auth"]).startswith("Basic ")
    body = seen["body"]
    assert isinstance(body, dict) and body["to"] == "919876543210" and body["from"] == "918000000000"
    assert body["answer_method"] == "POST" and body["time_limit"] == 300


# ---------------------------------------------------------------- the audio bridge, with a simulated caller
def _bridge_call(lines: list[Line | str]) -> tuple[VoiceCall, list[dict[str, object]], DialogEngine]:
    log = SpeechLog()
    engine = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    call = VoiceCall(engine, OracleASR(log), MockTTS(), guards=Guards(account_compute=False))
    sent: list[dict[str, object]] = []
    bridge = StreamBridge(call, sent.append)
    customer = SimulatedCustomer(lines, MockTTS(seed=3), log, phone=False, fallback=cooperative)
    bridge.handle({"event": "start", "start": {"streamId": "s-1", "callId": "c-1"}})
    agent = np.zeros(FRAME, dtype=np.int16)
    for _ in range(60_000 // 20 * 5):  # up to 5 minutes of 20 ms frames
        if bridge.finished:
            break
        last = next((x["text"] for x in reversed(call.transcript) if x["speaker"] == "agent"), "")
        pcm16 = customer.frame(call.t_ms, agent, last)
        payload = base64.b64encode(mulaw_encode(resample(pcm16, SR, 8000))).decode()
        frames = bridge.handle({"event": "media", "media": {"track": "inbound", "payload": payload}})
        agent = frames[-1] if frames else np.zeros(FRAME, dtype=np.int16)
    return call, sent, engine


def test_bridge_runs_a_full_call_over_mulaw() -> None:
    call, sent, engine = _bridge_call(["haan main hi hoon", "haan kal bhej do", "haan"])
    assert engine.facts.outcome == "REATTEMPT_CONFIRMED" and call.ended
    plays = [m for m in sent if m["event"] == "playAudio"]
    assert plays and all(m["media"]["contentType"] == "audio/x-mulaw" for m in plays)  # type: ignore[index]
    assert sent[-1] == {"event": "checkpoint", "streamId": "s-1", "name": "end"}  # close after the last words


def test_bridge_clears_plivo_audio_on_barge_in() -> None:
    call, sent, engine = _bridge_call(["haan", Line("ruko, parso bhejna", barge_in_after_ms=1200), "haan"])
    assert any(m["event"] == "clearAudio" for m in sent) and engine.facts.outcome == "RESCHEDULED"


def test_live_call_result_mapping() -> None:
    engine = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    lc = LiveCall(
        "t",
        CallRequest(uuid.uuid4(), uuid.uuid4(), "+919876543210", "hi", 1),
        engine,
        VoiceCall(engine, OracleASR(SpeechLog()), MockTTS()),
    )
    lc.hangup = {"CallStatus": "busy"}
    assert lc.result().status == CallStatus.BUSY
    lc.hangup = {"CallStatus": "no-answer"}
    assert lc.result().status == CallStatus.NO_ANSWER
    lc.answered = True
    assert lc.result().status == CallStatus.ANSWERED


# ---------------------------------------------------------------- webhooks + WebSocket through the app
def _configure(app: FastAPI) -> Settings:
    s: Settings = app.state.settings
    s.plivo_auth_id, s.plivo_auth_token, s.public_base_url = "MA_TEST", SecretStr(TOKEN), PUBLIC
    s.plivo_from_number = "+918000000000"
    return s


def _register() -> LiveCall:
    engine = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    log = SpeechLog()
    lc = LiveCall(
        f"tok-{uuid.uuid4().hex[:8]}",
        CallRequest(uuid.uuid4(), uuid.uuid4(), "+919876543210", "hi", 1),
        engine,
        VoiceCall(engine, OracleASR(log), MockTTS(), guards=Guards(account_compute=False)),
    )
    REGISTRY.add(lc)
    return lc


def _signed_post(kind: str, token: str, params: dict[str, str]) -> dict[str, str]:
    url = f"{PUBLIC}/telephony/plivo/{kind}/{token}"
    return {
        "X-Plivo-Signature-V3-Nonce": "nonce1",
        "X-Plivo-Signature-V3": _sign(signature_base("POST", url, "nonce1", params), TOKEN),
    }


async def test_answer_and_hangup_webhooks_need_signatures(app: FastAPI, client: AsyncClient) -> None:
    _configure(app)
    lc = _register()
    params = {"CallUUID": "cu-1", "From": "918000000000", "To": "919876543210", "CallStatus": "in-progress"}
    r = await client.post(f"/telephony/plivo/answer/{lc.token}", data=params)
    assert r.status_code == 404  # unsigned
    bad = {"X-Plivo-Signature-V3-Nonce": "nonce1", "X-Plivo-Signature-V3": "forged"}
    assert (await client.post(f"/telephony/plivo/answer/{lc.token}", data=params, headers=bad)).status_code == 404
    r = await client.post(
        f"/telephony/plivo/answer/{lc.token}", data=params, headers=_signed_post("answer", lc.token, params)
    )
    assert r.status_code == 200 and f"wss://ndr.example.com/telephony/plivo/stream/{lc.token}" in r.text
    assert lc.call_uuid == "cu-1"
    hp = {"CallUUID": "cu-1", "CallStatus": "completed", "HangupCause": "NORMAL_CLEARING"}
    r = await client.post(f"/telephony/plivo/hangup/{lc.token}", data=hp, headers=_signed_post("hangup", lc.token, hp))
    assert r.status_code == 200 and lc.done.is_set() and lc.hangup["HangupCause"] == "NORMAL_CLEARING"
    REGISTRY.remove(lc.token)


def test_websocket_rejects_unsigned_and_streams_agent_audio(app: FastAPI) -> None:
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    _configure(app)
    lc = _register()
    tc = TestClient(app)
    with pytest.raises(WebSocketDisconnect), tc.websocket_connect(f"/telephony/plivo/stream/{lc.token}") as ws:
        ws.receive_json()
    url = ws_url(PUBLIC, f"/telephony/plivo/stream/{lc.token}")
    headers = {
        "X-Plivo-Signature-V3-Nonce": "n9",
        "X-Plivo-Signature-V3": _sign(stream_signature_base(url, "n9"), TOKEN),
    }
    with tc.websocket_connect(f"/telephony/plivo/stream/{lc.token}", headers=headers) as ws:
        ws.send_json({"event": "start", "start": {"streamId": "s-1", "callId": "cu-1"}})
        silence = base64.b64encode(mulaw_encode(np.zeros(160, dtype=np.int16))).decode()
        for _ in range(50):  # 1 s of caller silence: the agent's greeting should start streaming back
            ws.send_json({"event": "media", "media": {"track": "inbound", "payload": silence}})
        msg = ws.receive_json()
        assert msg["event"] == "playAudio" and msg["media"]["sampleRate"] == 8000
    import time

    for _ in range(100):  # the server finishes its cleanup just after the client disconnects
        if lc.stream_closed:
            break
        time.sleep(0.05)
    assert lc.answered and lc.stream_closed and lc.call.ended
    REGISTRY.remove(lc.token)


# ---------------------------------------------------------------- owner test call endpoint
async def test_test_call_gates_and_flow(
    app: FastAPI, client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import telephony_plivo as tp

    h = await login(client, "admin-a@example.com")
    url = f"/brands/{seed.brand_a.id}/calls/test"
    r = await client.post(url, headers=h, json={"to": "9876543210"})
    assert r.status_code == 400 and "Live calls are off" in r.text
    s = _configure(app)
    s.telephony_provider, s.telephony_live_calls_enabled = "plivo", True
    s.telephony_allowed_numbers = ["+919876543210"]
    monkeypatch.setattr(tp, "_local_now", lambda tz: datetime(2026, 12, 23, 22, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    assert "09:00 and 21:00" in (await client.post(url, headers=h, json={"to": "9876543210"})).text
    monkeypatch.setattr(tp, "_local_now", lambda tz: datetime(2026, 12, 23, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    r = await client.post(url, headers=h, json={"to": "9876543299"})
    assert r.status_code == 400 and "TELEPHONY_ALLOWED_NUMBERS" in r.text
    r = await client.post(url, headers=h, json={"to": "9876543210"})
    assert r.status_code == 400 and "real voice" in r.text  # the mock voice would be noise to a real person
    monkeypatch.setattr(tp, "speech_engines", lambda voice: (None, None))

    class FakePlivo:
        name = "plivo"

        def __init__(self, settings: Settings) -> None:
            pass

        async def place_call(self, req: CallRequest) -> CallResult:
            assert req.to_phone == "+919876543210" and req.context["brand_name"] == "Brand A"
            return CallResult(
                CallStatus.ANSWERED,
                outcome="REATTEMPT_CONFIRMED",
                duration_seconds=31,
                transcript=[{"speaker": "agent", "text": "Hello"}],
            )

    app.state.live_provider_factory = FakePlivo
    try:
        r = await client.post(url, headers=h, json={"to": "+91 98765 43210"})
        assert r.status_code == 202, r.text
        tid = r.json()["test_id"]
        await tp.TEST_CALLS[tid]["task"]
        got = (await client.get(f"{url}/{tid}", headers=h)).json()
        assert got["status"] == "finished" and got["outcome"] == "REATTEMPT_CONFIRMED" and "*" in got["to"]
        hb = await login(client, "admin-b@example.com")
        assert (await client.get(f"/brands/{seed.brand_b.id}/calls/test/{tid}", headers=hb)).status_code == 404
        ha = await login(client, "analyst-a@example.com")
        assert (await client.post(url, headers=ha, json={"to": "9876543210"})).status_code == 403
        async with app.state.session_factory() as ses:
            await set_tenant(ses, seed.brand_a.id)
            actions = {a.action for a in (await ses.execute(select(AuditLog))).scalars()}
            assert {"call.test_requested", "call.test_completed"} <= actions
    finally:
        del app.state.live_provider_factory
        await asyncio.sleep(0)
