"""Phase 8: per-brand agent settings (script values, voice, languages, rates) and usage / cost analytics."""

import math
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.core.errors import AppError
from app.db.session import set_tenant
from app.models import CallAttempt
from app.services.brand_settings import validate
from app.telephony.simulated import Persona
from tests.conftest import Seed, login
from tests.test_voice import _run_one


def url(seed: Seed, path: str, brand: str = "a") -> str:
    b = seed.brand_a.id if brand == "a" else seed.brand_b.id
    return f"/brands/{b}{path}"


@pytest.mark.parametrize(
    ("key", "value", "ok"),
    [
        ("support_number", "98 7654 3210", "+919876543210"),
        ("support_number", "1800123456", "1800123456"),
        ("sunday_delivery", "yes", "Yes"),
        ("human_hours", "10:00 - 18:30", "10:00-18:30"),
        ("max_hold_days", "5", "5"),
    ],
)
def test_validate_accepts_and_normalises(key: str, value: str, ok: str) -> None:
    assert validate(key, value) == ok


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("support_number", "12345"),
        ("calling_window", "08:00-20:00"),  # before 09:00 is not allowed
        ("calling_window", "10:00-21:30"),
        ("human_hours", "18:00-10:00"),
        ("max_hold_days", "9"),
        ("refund_policy", "ADD POLICY"),
        ("agent_gender", "robot"),
        ("not_a_setting", "x"),
    ],
)
def test_validate_rejects(key: str, value: str) -> None:
    with pytest.raises(AppError):
        validate(key, value)


async def test_defaults_list_missing_values(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    d = (await client.get(url(seed, "/agent-settings"), headers=h)).json()
    assert d["version"] == 1 and {"support_number", "refund_policy", "call_recording"} <= set(d["missing"])
    row = next(s for s in d["settings"] if s["key"] == "agent_name")
    assert row["kit_default"] == "Riya" and row["value"] is None and row["effective"] == "Riya"
    assert d["languages"] == {
        "enabled": ["hi", "en"],
        "default": "hi",
        "available": {"hi": "Hindi / Hinglish", "en": "English"},
    }
    assert d["voice"]["engine"] == "mock" and all(v is None for k, v in d["rates"].items() if k != "labels")


async def test_update_audits_versions_and_permissions(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    r = await client.put(
        url(seed, "/agent-settings"),
        headers=h,
        json={"agent": {"agent_name": "Pooja", "support_number": "9876543210"}, "version": 1},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["version"] == 2 and "support_number" not in d["missing"]
    stale = await client.put(url(seed, "/agent-settings"), headers=h, json={"agent": {"agent_name": "X"}, "version": 1})
    assert stale.status_code == 400  # someone else saved in between
    back = await client.put(url(seed, "/agent-settings"), headers=h, json={"agent": {"agent_name": None}})
    assert next(s for s in back.json()["settings"] if s["key"] == "agent_name")["effective"] == "Riya"
    logs = (await client.get(url(seed, "/audit-logs"), headers=h)).json()
    assert any(x["action"] == "brand.settings_updated" for x in logs)
    for email in ("analyst-a@example.com", "ops-a@example.com"):  # can read, cannot change
        hx = await login(client, email)
        assert (await client.get(url(seed, "/agent-settings"), headers=hx)).status_code == 200
        assert (await client.put(url(seed, "/agent-settings"), headers=hx, json={"agent": {}})).status_code == 403
    hb = await login(client, "admin-b@example.com")
    assert (
        next(
            s
            for s in (await client.get(url(seed, "/agent-settings", "b"), headers=hb)).json()["settings"]
            if s["key"] == "support_number"
        )["value"]
        is None
    )  # brand B unaffected


async def test_voice_and_language_rules(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    bad = await client.put(url(seed, "/agent-settings"), headers=h, json={"voice": {"engine": "indic-parler-tts"}})
    assert bad.status_code == 400  # not installed: needs approval
    assert (
        await client.put(url(seed, "/agent-settings"), headers=h, json={"languages": {"enabled": ["en"]}})
    ).status_code == 400  # default hi must stay
    r = await client.put(url(seed, "/agent-settings"), headers=h, json={"languages": {"enabled": ["hi"]}})
    assert r.json()["languages"]["enabled"] == ["hi"]
    c = await client.post(url(seed, "/campaigns"), headers=h, json={"name": "English only", "language": "en"})
    assert c.status_code == 400
    sim = (
        await client.post(url(seed, "/agent/sessions"), headers=h, json={"scenario": {"language": "English"}})
    ).json()
    assert sim["language"] == "Hinglish"  # English is off for this brand


async def test_settings_change_what_the_agent_says(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")

    async def ask_employee_id() -> str:
        sid = (await client.post(url(seed, "/agent/sessions"), headers=h, json={})).json()["session_id"]
        r = await client.post(
            url(seed, f"/agent/sessions/{sid}/turns"), headers=h, json={"text": "apna employee id do"}
        )
        return str(r.json()["turn"]["say"])

    before = await ask_employee_id()
    assert "call karke" not in before and "ADD" not in before  # sentence needing the number is skipped
    await client.put(
        url(seed, "/agent-settings"), headers=h, json={"agent": {"agent_name": "Pooja", "support_number": "1800123456"}}
    )
    first = (await client.post(url(seed, "/agent/sessions"), headers=h, json={})).json()["turn"]["say"]
    assert "Pooja" in first and "Brand A" in first
    assert "1800123456" in await ask_employee_id()


async def test_hold_days_limit_the_dates_offered(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await client.put(url(seed, "/agent-settings"), headers=h, json={"agent": {"max_hold_days": "1"}})
    sid = (
        await client.post(url(seed, "/agent/sessions"), headers=h, json={"scenario": {"identity_confirmed": True}})
    ).json()["session_id"]
    r = (
        await client.post(url(seed, f"/agent/sessions/{sid}/turns"), headers=h, json={"text": "10 din baad bhejna"})
    ).json()
    from datetime import date, timedelta

    offered = date.fromisoformat(r["facts"]["requested_date"])
    assert offered <= date.today() + timedelta(days=2)


async def test_campaign_uses_brand_calling_window(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await client.put(url(seed, "/agent-settings"), headers=h, json={"agent": {"calling_window": "11:00-18:00"}})
    c = (await client.post(url(seed, "/campaigns"), headers=h, json={"name": "Default window"})).json()
    assert (c["window_start"], c["window_end"]) == ("11:00", "18:00")
    c2 = (
        await client.post(
            url(seed, "/campaigns"),
            headers=h,
            json={"name": "Own window", "window_start": "10:00", "window_end": "19:00"},
        )
    ).json()
    assert (c2["window_start"], c2["window_end"]) == ("10:00", "19:00")


async def test_usage_and_costs(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    await _run_one(app, client, seed, Persona("t", ["haan ji", "kal nahi, parso bhejna", "haan"]))
    h = await login(client, "admin-a@example.com")
    week = (await client.get(url(seed, "/usage?days=7"), headers=h)).json()
    assert week["totals"]["attempts"] == 0  # the simulated call is dated tomorrow: never counted early
    async with app.state.session_factory() as s:  # move it to now so it falls inside the period
        await set_tenant(s, seed.brand_a.id)
        attempt = (await s.execute(select(CallAttempt))).scalar_one()
        attempt.started_at = datetime.now(UTC)
        await s.commit()
    u = (await client.get(url(seed, "/usage?days=7"), headers=h)).json()
    assert u["totals"]["attempts"] == 1 and u["totals"]["answered"] == 1 and u["simulated_only"]
    dur = (await client.get(url(seed, "/calls"), headers=h)).json()[0]["duration_seconds"]
    assert u["totals"]["billable_minutes"] == math.ceil(dur / 60) and len(u["daily"]) == 7
    c = (await client.get(url(seed, "/costs?days=7"), headers=h)).json()
    assert c["actual_inr"] == 0.0 and c["estimate_inr"] is None and "never guesses" in c["estimate_note"]
    await client.put(
        url(seed, "/agent-settings"),
        headers=h,
        json={"rates": {"telephony_inr_per_min": "0.5", "per_call_inr": 0.1, "note": "test quote"}},
    )
    c = (await client.get(url(seed, "/costs?days=7"), headers=h)).json()
    expected = round(math.ceil(dur / 60) * 0.5 + 1 * 0.1, 2)
    assert c["estimate_inr"] == expected and c["per_connected_call_inr"] == expected
    assert c["per_delivery_saved_inr"] == expected and c["rates_note"] == "test quote"
    assert (
        await client.put(url(seed, "/agent-settings"), headers=h, json={"rates": {"per_call_inr": -1}})
    ).status_code == 400
    hb = await login(client, "admin-b@example.com")
    assert (await client.get(url(seed, "/usage", "b"), headers=hb)).json()["totals"]["attempts"] == 0
