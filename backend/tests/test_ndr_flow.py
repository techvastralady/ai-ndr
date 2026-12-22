import json
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.core.webhooks import sign, verify
from app.db.session import set_tenant
from app.models import CallAttempt, Campaign, NdrEvent, WebhookDelivery
from app.models.enums import CallStatus, Intent
from app.services import scheduler, webhooks_out
from app.telephony.base import CallResult
from app.telephony.mock import MockTelephonyProvider
from app.worker import run_once
from tests.conftest import Seed, login

IST = ZoneInfo("Asia/Kolkata")


def _next_monday() -> date:
    d = datetime.now(IST).date() + timedelta(days=1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


MONDAY = _next_monday()  # always in the future, so freshly queued tasks are due


def at(day_offset: int, hh: int, mm: int = 0) -> datetime:
    return (
        datetime.combine(MONDAY + timedelta(days=day_offset), datetime.min.time(), tzinfo=IST)
        .replace(hour=hh, minute=mm)
        .astimezone(UTC)
    )


MON_11 = at(0, 11)  # Monday 11:00 IST
HEADER = "order_id,customer_name,phone,ndr_reason,city,pincode,payment_mode,amount,courier,awb,language\n"


def csv_rows(n: int, start: int = 0, prefix: str = "O") -> bytes:
    rows = [
        f"{prefix}{i},Customer {i},+9155555{i:05d},Customer not available,Surat,395007,cod,500,mock-express,"
        f"AWB{prefix}{i},gu"
        for i in range(start, start + n)
    ]
    return (HEADER + "\n".join(rows)).encode()


async def import_csv(client: AsyncClient, h: dict[str, str], brand: uuid.UUID, data: bytes) -> dict:  # type: ignore[type-arg]
    r = await client.post(f"/brands/{brand}/imports/csv", headers=h, files={"file": ("ndr.csv", data, "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def make_campaign(client: AsyncClient, h: dict[str, str], brand: uuid.UUID, **kw: object) -> str:
    body = {"name": "NDR follow-up", "max_attempts": 3, "retry_interval_minutes": 120, **kw}
    r = await client.post(f"/brands/{brand}/campaigns", headers=h, json=body)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert (await client.post(f"/brands/{brand}/campaigns/{cid}/activate", headers=h)).status_code == 200
    return str(cid)


async def tick(
    app: FastAPI, brand: uuid.UUID, cid: str, provider: MockTelephonyProvider, now: datetime
) -> scheduler.TickReport:
    async with app.state.session_factory() as s:
        await set_tenant(s, brand)
        c = await s.get(Campaign, uuid.UUID(cid))
        return await scheduler.run_campaign_tick(s, app.state.settings, c, provider, now=now)


def tomorrow_weekday() -> date:
    d = date.today() + timedelta(days=1)
    return d + timedelta(days=1) if d.weekday() == 6 else d


async def test_csv_import_creates_ndrs_and_dedupes(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    rep = await import_csv(client, h, a, csv_rows(3))
    assert (rep["created"], rep["duplicates"], rep["error_count"]) == (3, 0, 0)
    rep = await import_csv(client, h, a, csv_rows(4))
    assert (rep["created"], rep["duplicates"]) == (1, 3)
    ndrs = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert len(ndrs) == 4 and {n["status"] for n in ndrs} == {"new"}
    assert ndrs[0]["reason"] == "customer_unavailable"
    orders = (await client.get(f"/brands/{a}/orders?q=Customer 2", headers=h)).json()
    assert [o["external_id"] for o in orders] == ["O2"]


async def test_import_reports_bad_rows(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    data = HEADER.encode() + b"X1,,123,refused,Surat,1,card,x,c,a,zz\n"
    rep = await import_csv(client, h, seed.brand_a.id, data)
    assert rep["created"] == 0 and rep["error_count"] == 1 and rep["errors"][0]["row"] == 2


async def test_analyst_sees_masked_phones_and_cannot_import(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await import_csv(client, h, seed.brand_a.id, csv_rows(1))
    ha = await login(client, "analyst-a@example.com")
    [n] = (await client.get(f"/brands/{seed.brand_a.id}/ndr-events", headers=ha)).json()
    assert "*" in n["customer_phone"]
    [n] = (await client.get(f"/brands/{seed.brand_a.id}/ndr-events", headers=h)).json()
    assert "*" not in n["customer_phone"]
    r = await client.post(
        f"/brands/{seed.brand_a.id}/imports/csv", headers=ha, files={"file": ("x.csv", csv_rows(1), "text/csv")}
    )
    assert r.status_code == 403


@pytest.mark.parametrize(("start", "end"), [("08:00", "12:00"), ("10:00", "22:00")])
async def test_campaign_rejects_illegal_calling_hours(client: AsyncClient, seed: Seed, start: str, end: str) -> None:
    h = await login(client, "admin-a@example.com")
    r = await client.post(
        f"/brands/{seed.brand_a.id}/campaigns",
        headers=h,
        json={"name": "x" * 3, "window_start": start, "window_end": end},
    )
    assert r.status_code == 400


async def test_retries_then_exhausted(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    phone = "+915555500000"
    p = MockTelephonyProvider(
        script={
            phone: [CallResult(CallStatus.NO_ANSWER), CallResult(CallStatus.BUSY), CallResult(CallStatus.NO_ANSWER)]
        }
    )
    r = await tick(app, a, cid, p, MON_11)
    assert (r.claimed, r.retry_scheduled) == (1, 1)
    assert (await tick(app, a, cid, p, MON_11)).claimed == 0  # not due yet
    [task] = (await client.get(f"/brands/{a}/campaigns/{cid}/tasks", headers=h)).json()
    assert task["attempt_count"] == 1 and task["status"] == "pending"
    assert datetime.fromisoformat(task["next_attempt_at"]) == MON_11 + timedelta(hours=2)
    await tick(app, a, cid, p, MON_11 + timedelta(hours=2))
    r = await tick(app, a, cid, p, MON_11 + timedelta(hours=4))
    assert r.exhausted == 1
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert n["status"] == "unreachable"
    detail = (await client.get(f"/brands/{a}/ndr-events/{n['id']}", headers=h)).json()
    assert [c["status"] for c in detail["calls"]] == ["no_answer", "busy", "no_answer"]
    assert all("*" in c["to_phone_masked"] for c in detail["calls"])


async def test_retry_moves_into_next_calling_window(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    late = at(5, 18, 30)  # Saturday 18:30
    p = MockTelephonyProvider(script={"+915555500000": [CallResult(CallStatus.NO_ANSWER)]})
    await tick(app, a, cid, p, late)
    [task] = (await client.get(f"/brands/{a}/campaigns/{cid}/tasks", headers=h)).json()
    expected = at(7, 10)  # following Monday 10:00 (no Sunday calls)
    assert datetime.fromisoformat(task["next_attempt_at"]) == expected


async def test_no_calls_outside_window(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await import_csv(client, h, seed.brand_a.id, csv_rows(1))
    cid = await make_campaign(client, h, seed.brand_a.id)
    p = MockTelephonyProvider()
    night = at(0, 22)
    r = await tick(app, seed.brand_a.id, cid, p, night)
    assert r.reason == "outside calling window" and p.calls == []


async def test_concurrency_and_daily_cap(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(5))
    cid = await make_campaign(client, h, a, max_concurrent_calls=2, daily_call_cap=3)
    script = {f"+9155555{i:05d}": [CallResult(CallStatus.NO_ANSWER)] * 3 for i in range(5)}
    p = MockTelephonyProvider(script=script)
    assert (await tick(app, a, cid, p, MON_11)).claimed == 2
    assert (await tick(app, a, cid, p, MON_11)).claimed == 1
    r = await tick(app, a, cid, p, MON_11)
    assert r.claimed == 0 and r.reason == "daily cap reached"
    nxt = at(1, 11)
    assert (await tick(app, a, cid, p, nxt)).claimed == 2  # new day, cap resets


async def test_answered_reschedule_confirmed_by_integration(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    r = await client.post(
        f"/brands/{a}/integrations",
        headers=h,
        json={"provider": "mock", "name": "Mock courier", "settings": {"default_for_actions": True}},
    )
    assert r.status_code == 201
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    p = MockTelephonyProvider(
        script={
            "+915555500000": [
                CallResult(
                    CallStatus.ANSWERED,
                    intent=Intent.RESCHEDULE_DELIVERY,
                    confidence=0.92,
                    preferred_date=tomorrow_weekday(),
                    duration_seconds=48,
                    transcript=[{"speaker": "customer", "text": "Kal bhej dena."}],
                )
            ]
        }
    )
    r2 = await tick(app, a, cid, p, MON_11)
    assert r2.answered == 1
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert n["status"] == "resolved" and n["resolution_intent"] == "RESCHEDULE_DELIVERY"
    detail = (await client.get(f"/brands/{a}/ndr-events/{n['id']}", headers=h)).json()
    [act] = detail["actions"]
    assert act["status"] == "confirmed" and act["requested_via"] == "call" and act["external_ref"].startswith("MOCK-")
    ov = (await client.get(f"/brands/{a}/overview", headers=h)).json()
    assert ov["data_available"] and ov["calls_attempted"] == 1 and ov["calls_connected"] == 1
    assert ov["reschedule_requests"] == 1 and ov["recovery_rate"] == 1.0
    assert ov["intent_accuracy"] is None and ov["cost_per_connected_call_inr"] is None  # never invented


async def test_without_integration_action_stays_pending_not_resolved(
    app: FastAPI, client: AsyncClient, seed: Seed
) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    p = MockTelephonyProvider(
        script={
            "+915555500000": [
                CallResult(CallStatus.ANSWERED, intent=Intent.CUSTOMER_CONFIRMED_DELIVERY, confidence=0.9)
            ]
        }
    )
    await tick(app, a, cid, p, MON_11)
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert n["status"] == "action_pending"  # nobody confirmed the re-attempt, so it is NOT resolved


@pytest.mark.parametrize(
    ("intent", "status"),
    [
        (Intent.DELIVERY_REFUSED, "resolved"),
        (Intent.ADDRESS_ISSUE, "escalated"),
        (Intent.CUSTOMER_CANCEL_REQUEST, "escalated"),
        (Intent.HUMAN_AGENT_REQUIRED, "escalated"),
        (Intent.UNKNOWN_INTENT, "escalated"),
        (Intent.REQUEST_CALLBACK, "queued"),
    ],
)
async def test_intent_outcomes(app: FastAPI, client: AsyncClient, seed: Seed, intent: Intent, status: str) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    p = MockTelephonyProvider(script={"+915555500000": [CallResult(CallStatus.ANSWERED, intent=intent)]})
    await tick(app, a, cid, p, MON_11)
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert n["status"] == status


async def test_opt_out_stops_calls(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(2))
    cid = await make_campaign(client, h, a)
    r = await client.post(f"/brands/{a}/opt-outs", headers=h, json={"phone": "+91 55555 00000", "reason": "asked"})
    assert r.status_code == 201
    assert (await client.post(f"/brands/{a}/opt-outs", headers=h, json={"phone": "5555500000"})).status_code == 409
    p = MockTelephonyProvider(script={"+915555500001": [CallResult(CallStatus.NO_ANSWER)]})
    await tick(app, a, cid, p, MON_11)
    assert [c.to_phone for c in p.calls] == ["+915555500001"]
    tasks = {t["customer_name"]: t for t in (await client.get(f"/brands/{a}/campaigns/{cid}/tasks", headers=h)).json()}
    assert tasks["Customer 0"]["status"] == "skipped"
    # New NDRs for an opted-out number are enrolled as skipped, never called.
    await import_csv(
        client, h, a, csv_rows(1, prefix="NEW").replace(b"NEW0,", b"NEW0,").replace(b"+915555500000", b"+915555500000")
    )
    statuses = [
        t["status"]
        for t in (await client.get(f"/brands/{a}/campaigns/{cid}/tasks", headers=h)).json()
        if t["customer_name"] == "Customer 0"
    ]
    assert set(statuses) == {"skipped"}


async def test_manual_actions(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await client.post(
        f"/brands/{a}/integrations",
        headers=h,
        json={"provider": "mock", "name": "Mock", "settings": {"default_for_actions": True}},
    )
    await import_csv(client, h, a, csv_rows(2))
    n0, n1 = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    bad = await client.post(
        f"/brands/{a}/ndr-events/{n0['id']}/actions",
        headers=h,
        json={"action_type": "reschedule", "preferred_date": (date.today() + timedelta(days=30)).isoformat()},
    )
    assert bad.status_code == 201 and bad.json()["status"] == "rejected"
    assert (await client.get(f"/brands/{a}/ndr-events/{n0['id']}", headers=h)).json()["status"] == "escalated"
    ok = await client.post(f"/brands/{a}/ndr-events/{n1['id']}/actions", headers=h, json={"action_type": "reattempt"})
    assert ok.json()["status"] == "confirmed"
    again = await client.post(f"/brands/{a}/ndr-events/{n1['id']}/actions", headers=h, json={"action_type": "rto"})
    assert again.status_code == 409
    missing = await client.post(
        f"/brands/{a}/ndr-events/{n0['id']}/actions", headers=h, json={"action_type": "reschedule"}
    )
    assert missing.status_code == 400
    ha = await login(client, "analyst-a@example.com")
    r = await client.post(f"/brands/{a}/ndr-events/{n0['id']}/actions", headers=ha, json={"action_type": "reattempt"})
    assert r.status_code == 403


async def test_integration_credentials_never_returned_and_live_blocked(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    r = await client.post(
        f"/brands/{a}/integrations",
        headers=h,
        json={
            "provider": "generic_rest",
            "name": "OMS",
            "settings": {"base_url": "https://oms.example.com"},
            "credentials": {"api_token": "super-secret-token"},
        },
    )
    assert r.status_code == 201 and "super-secret-token" not in r.text
    assert r.json()["has_credentials"] is True and r.json()["inbound_secret"].startswith("whsec_")
    iid = r.json()["id"]
    listing = await client.get(f"/brands/{a}/integrations", headers=h)
    assert "super-secret-token" not in listing.text and "whsec_" not in listing.text
    live = await client.patch(f"/brands/{a}/integrations/{iid}", headers=h, json={"mode": "live"})
    assert live.status_code == 400
    ho = await login(client, "ops-a@example.com")
    assert (await client.get(f"/brands/{a}/integrations", headers=ho)).status_code == 403


async def test_mock_sync_generates_synthetic_ndrs(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    iid = (
        await client.post(
            f"/brands/{a}/integrations",
            headers=h,
            json={"provider": "mock", "name": "Demo", "settings": {"batch_size": 5}},
        )
    ).json()["id"]
    r1 = (await client.post(f"/brands/{a}/integrations/{iid}/sync", headers=h)).json()
    r2 = (await client.post(f"/brands/{a}/integrations/{iid}/sync", headers=h)).json()
    assert r1["created"] == 5 and r2["created"] == 5  # cursor advances, no duplicates
    orders = (await client.get(f"/brands/{a}/orders?limit=200", headers=h)).json()
    assert len(orders) == 10 and all(o["customer"]["is_synthetic"] for o in orders)


async def test_inbound_webhook_signature(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    created = (
        await client.post(f"/brands/{a}/integrations", headers=h, json={"provider": "courier", "name": "Courier"})
    ).json()
    url, secret = f"/webhooks/inbound/{created['id']}", created["inbound_secret"]
    body = json.dumps(
        {
            "awb": "C1",
            "courier": "mock-express",
            "order_id": "W1",
            "ndr_reason_code": "REF",
            "customer": {"name": "Parth Shah", "phone": "+915555512345"},
        }
    ).encode()
    ok = await client.post(url, content=body, headers={"X-NDR-Signature": sign(secret, body)})
    assert ok.status_code == 202 and ok.json()["created"] == 1
    dup = await client.post(url, content=body, headers={"X-NDR-Signature": sign(secret, body)})
    assert dup.json()["duplicates"] == 1
    assert (await client.post(url, content=body, headers={"X-NDR-Signature": sign("wrong", body)})).status_code == 401
    assert (await client.post(url, content=body)).status_code == 401
    assert (await client.post(f"/webhooks/inbound/{uuid.uuid4()}", content=body)).status_code == 404
    await client.patch(f"/brands/{a}/integrations/{created['id']}", headers=h, json={"enabled": False})
    assert (await client.post(url, content=body, headers={"X-NDR-Signature": sign(secret, body)})).status_code == 404
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    assert n["reason"] == "refused" and n["source"] == "courier"
    hb = await login(client, "admin-b@example.com")
    assert (await client.get(f"/brands/{seed.brand_b.id}/ndr-events", headers=hb)).json() == []


async def test_outbound_webhooks_signed_and_mock_mode_holds_external(
    app: FastAPI, client: AsyncClient, seed: Seed
) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    local = (
        await client.post(
            f"/brands/{a}/webhook-endpoints",
            headers=h,
            json={"url": "http://localhost:9999/hook", "events": ["ndr.action_updated"]},
        )
    ).json()
    await client.post(f"/brands/{a}/webhook-endpoints", headers=h, json={"url": "https://brand.example.com/hook"})
    bad = await client.post(
        f"/brands/{a}/webhook-endpoints", headers=h, json={"url": "http://localhost:1/x", "events": ["nope"]}
    )
    assert bad.status_code == 400
    await import_csv(client, h, a, csv_rows(1))
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    await client.post(f"/brands/{a}/ndr-events/{n['id']}/actions", headers=h, json={"action_type": "reattempt"})

    received: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        received.append(req)
        return httpx.Response(200)

    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        await webhooks_out.deliver_due(s, app.state.settings, a, transport=httpx.MockTransport(handler))
        await s.commit()
        rows = (await s.execute(select(WebhookDelivery))).scalars().all()
    assert len(received) == 1
    assert verify(local["secret"], received[0].content, received[0].headers["X-NDR-Signature"])
    assert json.loads(received[0].content)["event"] == "ndr.action_updated"
    assert sorted(r.status for r in rows) == ["delivered", "held"]


async def test_outbound_webhook_retries_with_backoff(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await client.post(f"/brands/{a}/webhook-endpoints", headers=h, json={"url": "http://127.0.0.1:9/h"})
    await import_csv(client, h, a, csv_rows(1))
    [n] = (await client.get(f"/brands/{a}/ndr-events", headers=h)).json()
    await client.post(f"/brands/{a}/ndr-events/{n['id']}/actions", headers=h, json={"action_type": "reattempt"})
    fail = httpx.MockTransport(lambda r: httpx.Response(503))
    now = datetime.now(UTC)
    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        for minutes in (0, 1, 6, 36, 156, 516):
            await webhooks_out.deliver_due(
                s, app.state.settings, a, now=now + timedelta(minutes=minutes + 0.5), transport=fail
            )
        await s.commit()
        [d] = (await s.execute(select(WebhookDelivery))).scalars().all()
    assert d.status == "failed" and d.attempts == webhooks_out.MAX_ATTEMPTS and d.last_status_code == 503


async def test_worker_processes_each_brand_in_its_own_scope(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    ha, hb = await login(client, "admin-a@example.com"), await login(client, "admin-b@example.com")
    await import_csv(client, ha, seed.brand_a.id, csv_rows(2, prefix="A"))
    await import_csv(client, hb, seed.brand_b.id, csv_rows(3, start=10, prefix="B"))
    await make_campaign(client, ha, seed.brand_a.id, max_concurrent_calls=5)
    await make_campaign(client, hb, seed.brand_b.id, max_concurrent_calls=5)
    provider = MockTelephonyProvider()
    reports = await run_once(app.state.session_factory, app.state.settings, provider, now=MON_11)
    assert sorted(r.claimed for r in reports) == [2, 3]
    async with app.state.session_factory() as s:
        await set_tenant(s, None, bypass=True)
        attempts = (await s.execute(select(CallAttempt))).scalars().all()
        ndr_brand = {n.id: n.brand_id for n in (await s.execute(select(NdrEvent))).scalars()}
    assert len(attempts) == 5 and all(ndr_brand[x.ndr_event_id] == x.brand_id for x in attempts)
    assert {c.brand_id for c in provider.calls} == {seed.brand_a.id, seed.brand_b.id}


async def test_api_timestamps_always_carry_a_timezone(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await import_csv(client, h, seed.brand_a.id, csv_rows(1))
    [n] = (await client.get(f"/brands/{seed.brand_a.id}/ndr-events", headers=h)).json()
    assert datetime.fromisoformat(n["occurred_at"]).tzinfo is not None
    [o] = (await client.get(f"/brands/{seed.brand_a.id}/orders", headers=h)).json()
    assert o["created_at"].endswith(("Z", "+00:00"))


async def test_refusals_do_not_count_as_recovery(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(1))
    cid = await make_campaign(client, h, a)
    p = MockTelephonyProvider(
        script={"+915555500000": [CallResult(CallStatus.ANSWERED, intent=Intent.DELIVERY_REFUSED)]}
    )
    await tick(app, a, cid, p, MON_11)
    ov = (await client.get(f"/brands/{a}/overview", headers=h)).json()
    assert ov["refusal_cases"] == 1 and ov["recovery_rate"] == 0.0
