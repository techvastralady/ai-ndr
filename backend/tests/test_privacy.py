"""Data protection: export / erase one customer's data, retention purge, permissions and tenant isolation."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.db.session import set_tenant
from app.models import CallAttempt, Customer, OptOut, Order
from app.services import privacy
from app.telephony.simulated import Persona
from tests.conftest import Seed, login
from tests.test_ndr_flow import csv_rows, import_csv
from tests.test_voice import _run_one

PHONE = "+915555500000"  # the customer _run_one creates (made-up)


async def _call(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _run_one(app, client, seed, Persona("t", ["haan ji", "kal nahi, parso bhejna", "haan"]))


def url(seed: Seed, path: str) -> str:
    return f"/brands/{seed.brand_a.id}/privacy{path}"


async def test_export_then_erase(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _call(app, client, seed)
    h = await login(client, "admin-a@example.com")
    await import_csv(client, h, seed.brand_a.id, csv_rows(1, start=7, prefix="X"))  # someone else, must stay intact

    r = await client.get(url(seed, "/customer"), headers=h, params={"phone": "5555500000"})
    assert r.status_code == 200, r.text
    [cust] = r.json()["customers"]
    [order] = cust["orders"]
    [ndr] = order["ndr_events"]
    assert cust["phone"] == PHONE and ndr["calls"][0]["transcript"]  # what the customer said is included

    bad = await client.post(url(seed, "/customer/erase"), headers=h, json={"phone": PHONE, "confirm": "yes"})
    assert bad.status_code == 422  # the word ERASE must be typed
    r = await client.post(url(seed, "/customer/erase"), headers=h, json={"phone": PHONE, "confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["customers"] == 1 and r.json()["calls"] >= 1 and r.json()["added_to_do_not_call"]

    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        customers = {c.phone: c for c in (await s.execute(select(Customer))).scalars()}
        assert PHONE not in customers and any(p.startswith("erased-") for p in customers)
        assert "+915555500007" in customers and customers["+915555500007"].name  # other customer untouched
        assert all(not a.transcript and a.summary is None for a in (await s.execute(select(CallAttempt))).scalars())
        assert (await s.execute(select(OptOut).where(OptOut.phone == PHONE))).scalar_one().source == "erasure"
        erased = next(c for p, c in customers.items() if p.startswith("erased-"))
        o = (await s.execute(select(Order).where(Order.customer_id == erased.id))).scalar_one()
        assert o.address_line1 == "" and o.pincode == ""

    r = await client.get(url(seed, "/customer"), headers=h, params={"phone": PHONE})
    assert r.json()["customers"] == [] and r.json()["do_not_call"] is True


async def test_only_admins_and_only_their_brand(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _call(app, client, seed)
    analyst = await login(client, "analyst-a@example.com")
    r = await client.post(url(seed, "/customer/erase"), headers=analyst, json={"phone": PHONE, "confirm": "ERASE"})
    assert r.status_code == 403
    other = await login(client, "admin-b@example.com")
    assert (await client.get(url(seed, "/customer"), headers=other, params={"phone": PHONE})).status_code in (403, 404)
    own = await client.get(f"/brands/{seed.brand_b.id}/privacy/customer", headers=other, params={"phone": PHONE})
    assert own.status_code == 200 and own.json()["customers"] == []  # brand A's customer is invisible to brand B


async def test_retention_purge(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _call(app, client, seed)
    now = datetime.now(UTC)
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        soon = await privacy.purge_expired(s, seed.brand_a.id, now=now + timedelta(days=10), retention_days=90)
        assert soon.transcripts_cleared == 0 and soon.customers_anonymised == 0  # nothing old enough yet
        later = await privacy.purge_expired(s, seed.brand_a.id, now=now + timedelta(days=120), retention_days=90)
        await s.commit()
        assert later.transcripts_cleared >= 1 and later.customers_anonymised == 1  # resolved and untouched for 90+ days
        assert all(not a.transcript for a in (await s.execute(select(CallAttempt))).scalars())


async def test_purge_endpoint_uses_the_brand_setting(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await client.put(f"/brands/{seed.brand_a.id}/agent-settings", headers=h, json={"agent": {"retention_days": "30"}})
    r = await client.post(url(seed, "/purge"), headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["retention_days"] == 30
