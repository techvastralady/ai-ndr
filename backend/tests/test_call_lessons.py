"""Lessons from the owner's real NDR calls (2026-12-23): working-day re-attempt window, "which product?",
and disputed attempts flagged to the courier."""

from datetime import date

from fastapi import FastAPI
from httpx import AsyncClient

from app.agent.engine import DialogEngine, reattempt_window
from app.agent.evaluation import NOON, sample_context
from app.agent.kit import get_kit
from app.agent.tools import InMemoryToolExecutor
from app.services.scheduler import product_label
from app.telephony.simulated import Persona
from tests.conftest import Seed
from tests.test_voice import _run_one


def test_window_counts_working_days() -> None:
    wed, thu, sat = date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 26)
    assert reattempt_window(wed, 3) == (date(2026, 12, 24), date(2026, 12, 26))  # Thu, Fri, Sat
    assert reattempt_window(thu, 3) == (date(2026, 12, 25), date(2026, 12, 28))  # Fri, Sat, (Sun skipped) Mon
    assert reattempt_window(sat, 3)[1] == date(2026, 12, 30)  # Mon, Tue, Wed
    assert reattempt_window(thu, 3, sunday_delivery=True)[1] == date(2026, 12, 27)


def test_product_label() -> None:
    assert product_label([{"name": "Zebra silk saree", "qty": 1}]) == "Zebra silk saree"
    assert product_label([{"name": "Saree"}, {"name": "Blouse"}, {"name": None}]) == "Saree + 1 more"
    assert product_label([]) == "" and product_label(None) == ""
    assert len(product_label([{"name": "Kanjivaram silk saree with zari border " * 3}])) <= 60


def _ask(product: str, question: str) -> str:
    ctx = sample_context("N01")
    ctx.product_name = product
    eng = DialogEngine(get_kit(), ctx, InMemoryToolExecutor(), settings={"brand_name": "Demo Store"}, now=NOON)
    eng.start()
    return eng.turn(question).say


def test_which_product_names_the_product() -> None:
    assert "Zebra silk saree" in _ask("Zebra silk saree", "kaun sa product hai")


def test_which_product_never_leaves_a_gap() -> None:
    say = _ask("", "kaun sa product hai")
    assert "Demo Store" in say and "  " not in say


async def test_disputed_attempt_is_flagged_first_in_the_courier_note(
    app: FastAPI, client: AsyncClient, seed: Seed
) -> None:
    out, _ = await _run_one(app, client, seed, Persona("t", ["haan ji", "koi aaya hi nahi, kal bhej do", "haan"]))
    [act] = out["detail"]["actions"]
    assert act["payload"]["note"].startswith("DISPUTED: customer says no delivery attempt was made.")


def test_dispute_is_kept_when_another_clause_wins() -> None:
    eng = DialogEngine(get_kit(), sample_context("N01"), InMemoryToolExecutor(), now=NOON)
    eng.start()
    eng.turn("haan ji")
    eng.turn("koi aaya hi nahi, kal bhej do")  # the delivery request wins; the dispute must not be lost
    assert eng.facts.fake_attempt


def test_a_far_sunday_never_escapes_the_window() -> None:
    """Customer asks for a Sunday beyond the courier window: offer the latest date, not the Saturday before."""
    from datetime import timedelta

    from app.agent.engine import reattempt_window

    ctx = sample_context("N01")
    ctx.earliest_date, ctx.latest_date = reattempt_window(ctx.today, 1)
    days_to_sunday = (6 - ctx.today.weekday()) % 7 + 7  # a Sunday more than a week away
    eng = DialogEngine(get_kit(), ctx, InMemoryToolExecutor(), now=NOON)
    eng.start()
    eng.turn("haan ji")
    eng.turn(f"{days_to_sunday} din baad bhejna")
    assert eng.facts.requested_date is not None and eng.facts.requested_date <= ctx.latest_date
    assert ctx.today + timedelta(days=days_to_sunday) > ctx.latest_date


def test_store_display_name() -> None:
    from app.services.scheduler import store_display_name

    items = [{"name": "Temple Silk Saree", "channel": "mayasilk"}]
    assert store_display_name(items, "mayasilk = Maya Silk\nananthatextile=Anantha Textile") == "Maya Silk"
    assert (
        store_display_name([{"name": "S", "channel": "vrindavan fashion"}]) == "Vrindavan Fashion"
    )  # unlisted: tidied
    assert store_display_name([{"name": "S"}]) == "" and store_display_name(None) == ""  # no store: use the brand


def test_greeting_says_the_store_name() -> None:
    eng = DialogEngine(
        get_kit(), sample_context("N01"), InMemoryToolExecutor(), settings={"brand_name": "Maya Silk"}, now=NOON
    )
    assert "Maya Silk" in eng.start().say


async def test_store_names_setting_is_saved(client, seed) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import login

    h = await login(client, "admin-a@example.com")
    r = await client.put(
        f"/brands/{seed.brand_a.id}/agent-settings", headers=h, json={"agent": {"store_names": "mayasilk = Maya Silk"}}
    )
    assert r.status_code == 200, r.text
