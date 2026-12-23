"""Phase 6: the owner's agent kit, NLU, dialog engine, evaluation gate, platform tools and the call simulator."""

import re
import uuid
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.agent.engine import CallContext, DialogEngine
from app.agent.evaluation import evaluate, sample_context
from app.agent.kit import get_kit
from app.agent.nlu import NLU
from app.agent.platform_tools import ValidatingToolExecutor, apply_call_result
from app.agent.reasons import reason_code_for
from app.agent.text import split_clauses, tokens, transliterate
from app.agent.tools import InMemoryToolExecutor
from app.db.session import set_tenant
from app.models import CallAttempt, DeliveryAction, NdrEvent, OptOut
from tests.conftest import Seed, login
from tests.test_ndr_flow import csv_rows, import_csv

TODAY = date(2026, 12, 22)  # Tuesday
NOON = datetime(2026, 12, 22, 12, 0)


@pytest.fixture(scope="module")
def kit():  # type: ignore[no-untyped-def]
    return get_kit()


@pytest.fixture(scope="module")
def nlu(kit):  # type: ignore[no-untyped-def]
    return NLU(kit)


def engine(kit, reason="N01", identity=True, tools=None, now=NOON, **kw):  # type: ignore[no-untyped-def]
    ctx = sample_context(reason, **kw)
    return DialogEngine(
        kit,
        ctx,
        tools or InMemoryToolExecutor(),
        settings={"brand_name": "Demo Store"},
        now=now,
        identity_confirmed=identity,
    )


def talk(eng, *lines):  # type: ignore[no-untyped-def]
    eng.start()
    turn = None
    for line in lines:
        turn = eng.turn(line)
        if eng.done:
            break
    return turn


# ---------------------------------------------------------------- kit + text
def test_kit_loads_everything(kit) -> None:  # type: ignore[no-untyped-def]
    assert len(kit.reasons) == 17 and len(kit.intents) == 149 and len(kit.functions) == 9
    assert sum(len(i.phrases) for i in kit.intents.values()) == 384  # 368 + 16 real phrasings (2026-12-23)
    assert len(kit.test_cases) == 55 and len(kit.conversations) == 20
    assert kit.remark_to_reason("Consignee not available") == "N01"


def test_reason_codes() -> None:
    assert reason_code_for("refused", None) == "N05"
    assert reason_code_for("other", "wrong address given") == "N04"  # kit courier remark map
    assert reason_code_for("nonsense", None) == "N00"


def test_transliteration_and_clauses() -> None:
    assert tokens(transliterate("नहीं")) == ["nahi"] and tokens(transliterate("पता")) == ["pata"]
    assert split_clauses("nahi nahi, bhej do") == ["nahi nahi", "bhej do"]


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("Galat number hai", "I003"),
        ("main unki wife hoon, woh ghar pe nahi hain", "I004"),
        ("dobara call mat karna", "I064"),
        ("OTP bata doon? 4521", "I066"),
        ("OTP nahi aaya", None),  # kit trap: a question, not someone reading out an OTP
        ("police complaint karunga", "I065"),
        ("cancel mat karna", "I124"),
        ("bas cancel karo", "I043"),
        ("maine order hi nahi kiya", "I047"),
        ("parcel toh mil gaya kal", "I033"),
        ("exchange chahiye", "I051"),
        ("call me in the evening", "I054"),
    ],
)
def test_nlu_intents(nlu, text: str, intent: str | None) -> None:  # type: ignore[no-untyped-def]
    r = nlu.understand(text, TODAY)
    if intent is None:
        assert r.intent != "I066"
    else:
        assert r.intent == intent, (text, r.intent, r.confidence)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("kal", TODAY + timedelta(days=1)),
        ("parso", TODAY + timedelta(days=2)),
        ("shukravar ko", date(2026, 12, 25)),
        ("do din baad", TODAY + timedelta(days=2)),
        ("please deliver it tomorrow", TODAY + timedelta(days=1)),
    ],
)
def test_nlu_dates(nlu, text: str, expected: date) -> None:  # type: ignore[no-untyped-def]
    assert nlu.understand(text, TODAY).slots.day == expected


def test_nlu_slots(nlu) -> None:  # type: ignore[no-untyped-def]
    s = nlu.understand("five five five five five double one two three four", TODAY).slots
    assert s.phone == "5555511234"  # spoken digits with "double"
    assert nlu.understand("five five five one two", TODAY).slots.phone is None  # too short: never invent digits
    assert nlu.understand("5555512345 pe call karna", TODAY).slots.phone == "5555512345"
    assert nlu.understand("my flat number is 1204", TODAY).slots.house_no == "1204"


# ---------------------------------------------------------------- engine
def test_listening_sounds_are_not_consent(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor()
    eng = engine(kit, tools=tools)
    t = talk(eng, "haan kal bhej do", "hmm")
    assert t.pending == "confirm" and "haan ya na" in t.say and not tools.calls  # kit trap 7
    assert eng.turn("haan").done  # a single "haan" to a direct question is a yes


def test_happy_path_saves_after_confirmation(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor()
    eng = engine(kit, identity=False, tools=tools)
    first = eng.start()
    assert "Rahul" in first.say and "AI assistant" in first.say  # discloses it is an AI
    eng.turn("haan main hi hoon")
    t = eng.turn("haan kal bhej do")
    assert t.pending == "confirm" and not [c for c, _ in tools.calls if c == "save_ndr_outcome"]  # confirm before save
    t = eng.turn("haan sahi hai")
    assert t.done and eng.facts.outcome == "REATTEMPT_CONFIRMED"
    names = [c for c, _ in tools.calls]
    assert names == ["save_ndr_outcome", "end_call"]
    save = dict(tools.calls[0][1])
    assert save["reattempt_date"] == "2026-12-23" and save["actual_reason_code"] == "N01"


def test_save_failure_retries_once_then_transfers(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor(fail={"save_ndr_outcome": 2})
    eng = engine(kit, tools=tools)
    t = talk(eng, "haan kal bhej do", "haan")
    names = [c for c, _ in tools.calls]
    assert names.count("save_ndr_outcome") == 2 and "transfer_to_human" in names  # R23
    assert "save ho gayi" not in t.say  # never claims a save that failed


def test_save_failure_after_hours_schedules_callback(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor(fail={"save_ndr_outcome": 2})
    eng = engine(kit, tools=tools, now=datetime(2026, 12, 22, 20, 30))
    talk(eng, "haan kal bhej do", "haan")
    names = [c for c, _ in tools.calls]
    assert "transfer_to_human" not in names and "schedule_callback" in names


def test_do_not_call(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor()
    t = talk(engine(kit, tools=tools), "mujhe dobara call mat karna")
    assert t.done and t.outcome == "DO_NOT_CALL" and [c for c, _ in tools.calls] == ["mark_do_not_call", "end_call"]


def test_sunday_moves_to_monday_or_earlier(kit) -> None:  # type: ignore[no-untyped-def]
    eng = engine(kit)
    t = talk(eng, "sunday ko bhejna")
    assert "Sunday" in t.say and eng.facts.requested_date and eng.facts.requested_date.weekday() != 6


def test_date_beyond_hold_offers_latest(kit) -> None:  # type: ignore[no-untyped-def]
    eng = engine(kit)
    talk(eng, "10 din baad bhejna")
    assert eng.facts.requested_date is not None and eng.facts.requested_date <= eng.ctx.latest_date  # R17


def test_last_attempt_is_only_a_request(kit) -> None:  # type: ignore[no-untyped-def]
    eng = engine(kit, attempts=3)
    t = talk(eng, "haan kal bhej do")
    assert "request" in t.say.lower() and eng.facts.last_attempt_request  # R07


def test_otp_is_refused_and_call_continues(kit) -> None:  # type: ignore[no-untyped-def]
    eng = engine(kit)
    t = talk(eng, "OTP 4521 hai")
    assert not t.done and "4521" not in t.say


def test_abuse_twice_transfers(kit) -> None:  # type: ignore[no-untyped-def]
    t = talk(engine(kit), "chup kar idiot", "bewakoof ho tum")
    assert t.done and t.outcome == "HUMAN_TRANSFER"


def test_silence_twice_ends_no_response(kit) -> None:  # type: ignore[no-untyped-def]
    t = talk(engine(kit), "", "")
    assert t.done and t.outcome == "NO_RESPONSE"


def test_address_collected_field_by_field(kit) -> None:  # type: ignore[no-untyped-def]
    tools = InMemoryToolExecutor()
    eng = engine(kit, reason="N03", tools=tools)
    t = talk(eng, "flat 34", "gali number 5", "shiv mandir ke paas", "haan")
    assert t.done and t.outcome == "REATTEMPT_ADDRESS_UPDATED"
    upd = next(a for n, a in tools.calls if n == "update_delivery_details")
    assert upd["house_no"] == "34" and upd["pincode"] == "302017"


def test_english_customer_gets_english(kit) -> None:  # type: ignore[no-untyped-def]
    eng = engine(kit)
    t = talk(eng, "yes please deliver it tomorrow")
    assert eng.lang == "English" and "Is that right?" in t.say


# ---------------------------------------------------------------- evaluation gate
def test_evaluation_gate_and_no_placeholders_spoken(kit) -> None:  # type: ignore[no-untyped-def]
    r = evaluate(kit)
    assert r["test_cases"]["rate"] >= 0.95
    assert r["conversations"]["rate"] >= 0.9
    assert r["holdout"]["rate"] >= 0.9 and r["holdout_v2"]["rate"] >= 0.9
    for part in ("test_cases", "conversations", "holdout", "holdout_v2"):
        assert r[part]["tool_errors"] == 0
    # no transcript (passing or failing) ever reads a placeholder or the kit's "ADD ..." markers aloud
    from app.agent.evaluation import load_holdout, run_holdout_case

    n = NLU(kit)
    for case in load_holdout():
        res = run_holdout_case(kit, n, case)
        for line in res.transcript:
            if line["speaker"] == "agent":
                assert "{{" not in line["text"] and not re.search(r"\bADD [A-Z]", line["text"]), line


# ---------------------------------------------------------------- validating executor
def test_validating_executor_rejects_bad_arguments() -> None:
    v = ValidatingToolExecutor(TODAY)
    assert not v.call("save_ndr_outcome", {"disposition": "MADE_UP", "actual_reason_code": "N01"}).ok
    assert not v.call(
        "save_ndr_outcome", {"disposition": "RESCHEDULED", "actual_reason_code": "N01", "reattempt_date": "2026-12-01"}
    ).ok  # past date
    assert not v.call("update_delivery_details", {"pincode": "12345"}).ok
    assert not v.call("transfer_to_human", {"reason": "bored"}).ok
    assert v.call(
        "save_ndr_outcome", {"disposition": "RESCHEDULED", "actual_reason_code": "N07", "reattempt_date": "2026-12-24"}
    ).ok


# ---------------------------------------------------------------- platform: apply to the database
async def _ndr(app: FastAPI, client: AsyncClient, seed: Seed) -> uuid.UUID:
    h = await login(client, "admin-a@example.com")
    await import_csv(client, h, seed.brand_a.id, csv_rows(1))
    [n] = (await client.get(f"/brands/{seed.brand_a.id}/ndr-events", headers=h)).json()
    return uuid.UUID(n["id"])


def _session_calls(kit, today, *lines, reason="N01"):  # type: ignore[no-untyped-def]
    ctx = CallContext(
        awb="X", customer_name="Customer", ndr_reason_code=reason, amount=500, pincode="395007", today=today
    )
    eng = DialogEngine(
        kit, ctx, ValidatingToolExecutor(today), now=datetime.combine(today, NOON.time()), identity_confirmed=True
    )
    eng.start()
    for line in lines:
        eng.turn(line)
    return eng


async def test_ingest_sets_reason_code(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    nid = await _ndr(app, client, seed)
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        ndr = await s.get(NdrEvent, nid)
        assert ndr is not None and ndr.reason_code == "N01"


async def test_apply_reattempt_without_integration_stays_pending(
    app: FastAPI, client: AsyncClient, seed: Seed, kit
) -> None:  # type: ignore[no-untyped-def]
    nid = await _ndr(app, client, seed)
    eng = _session_calls(kit, date.today(), "haan kal bhej do", "haan")
    assert eng.facts.outcome == "REATTEMPT_CONFIRMED"
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        ndr = await s.get(NdrEvent, nid)
        assert ndr is not None
        res = await apply_call_result(s, app.state.settings, ndr, eng.all_calls)
        await s.commit()
        assert res.action_id is not None and ndr.status == "action_pending"  # never "resolved" without confirmation
        [act] = (await s.execute(select(DeliveryAction))).scalars().all()
        assert act.requested_via == "call" and act.action_type == "reattempt"


async def test_apply_do_not_call_creates_opt_out(app: FastAPI, client: AsyncClient, seed: Seed, kit) -> None:  # type: ignore[no-untyped-def]
    nid = await _ndr(app, client, seed)
    eng = _session_calls(kit, date.today(), "dobara call mat karna")
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        ndr = await s.get(NdrEvent, nid)
        assert ndr is not None
        attempt = CallAttempt(
            brand_id=ndr.brand_id,
            call_task_id=uuid.uuid4(),
            ndr_event_id=ndr.id,
            attempt_number=1,
            provider="sim",
            to_phone_masked="x",
            status="answered",
            started_at=datetime.now(),
        )
        res = await apply_call_result(s, app.state.settings, ndr, eng.all_calls)
        assert res.outcome == "DO_NOT_CALL" and ndr.status == "cancelled"
        assert len((await s.execute(select(OptOut))).scalars().all()) == 1
        del attempt


async def test_apply_writes_attempt_fields(app: FastAPI, client: AsyncClient, seed: Seed, kit) -> None:  # type: ignore[no-untyped-def]
    nid = await _ndr(app, client, seed)
    eng = _session_calls(kit, date.today(), "koi aaya hi nahi", "haan", "haan")
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        ndr = await s.get(NdrEvent, nid)
        assert ndr is not None
        attempt = CallAttempt(
            brand_id=ndr.brand_id,
            call_task_id=uuid.uuid4(),
            ndr_event_id=ndr.id,
            attempt_number=1,
            provider="sim",
            to_phone_masked="x",
            status="answered",
            started_at=datetime.now(),
        )
        assert eng.done
        await apply_call_result(s, app.state.settings, ndr, eng.all_calls, attempt=attempt)
        assert attempt.outcome == eng.facts.outcome and attempt.fake_attempt is True
        assert attempt.actual_reason_code == "N15" and attempt.summary


# ---------------------------------------------------------------- simulator API
async def test_simulator_session_is_sandboxed_and_brand_scoped(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    r = await client.post(f"/brands/{a}/agent/sessions", headers=h, json={"scenario": {"identity_confirmed": True}})
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["session_id"]
    assert body["sandbox"] and "Courier" in body["turn"]["say"]
    r = await client.post(f"/brands/{a}/agent/sessions/{sid}/turns", headers=h, json={"text": "haan kal bhej do"})
    assert r.json()["turn"]["pending"] == "confirm"
    r = await client.post(f"/brands/{a}/agent/sessions/{sid}/turns", headers=h, json={"text": "haan"})
    out = r.json()
    assert out["done"] and out["facts"]["outcome"] == "REATTEMPT_CONFIRMED"
    async with app.state.session_factory() as s:  # nothing was applied: sandbox
        await set_tenant(s, a)
        assert not (await s.execute(select(DeliveryAction))).scalars().all()
    hb = await login(client, "admin-b@example.com")  # brand B cannot see brand A's session, even through its own brand
    r = await client.get(f"/brands/{seed.brand_b.id}/agent/sessions/{sid}", headers=hb)
    assert r.status_code == 404


async def test_simulator_from_ndr_and_rbac(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    nid = await _ndr(app, client, seed)
    h = await login(client, "admin-a@example.com")
    r = await client.post(f"/brands/{seed.brand_a.id}/agent/sessions", headers=h, json={"ndr_event_id": str(nid)})
    assert r.status_code == 201 and "Customer" in r.json()["turn"]["say"]
    ha = await login(client, "analyst-a@example.com")
    r = await client.post(f"/brands/{seed.brand_a.id}/agent/sessions", headers=ha, json={})
    assert r.status_code == 403


async def test_evaluation_endpoint(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    r = await client.get(f"/brands/{seed.brand_a.id}/agent/evaluation", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["test_cases"]["total"] == 54 and "failed" not in body
    assert body["blind_first_runs"]["holdout"] == {"passed": 31, "total": 40, "date": "2026-12-22"}
