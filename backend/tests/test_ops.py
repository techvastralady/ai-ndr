"""Phase 10: operations — metrics endpoint, scheduler inside the API, worker guard for live calls."""

import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.metrics import METRICS, Metrics
from app.db.base import Base
from app.main import create_app
from tests.conftest import Seed, login


async def test_metrics_disabled_by_default_and_token_protected(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    assert (await client.get("/metrics")).status_code == 404
    app.state.settings.metrics_token = SecretStr("metrics-test-token-value")
    assert (await client.get("/metrics", headers={"Authorization": "Bearer wrong"})).status_code == 404
    h = await login(client, "admin-a@example.com")
    await client.get(f"/brands/{seed.brand_a.id}/ndr-events", headers=h)
    r = await client.get("/metrics", headers={"Authorization": "Bearer metrics-test-token-value"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert 'route="/brands/{brand_id}/ndr-events"' in body  # route templates only
    assert str(seed.brand_a.id) not in body and "admin-a@example.com" not in body  # no tenant data
    assert "ndr_http_request_seconds_bucket" in body and "ndr_live_calls_in_progress 0" in body


def test_metrics_histogram_counts() -> None:
    m = Metrics()
    m.observe_request("GET", "/x", 200, 0.03)
    m.observe_request("GET", "/x", 503, 3.0)
    out = m.render({"g": 1.5})
    assert 'ndr_http_requests_total{method="GET",route="/x",status="2xx"} 1' in out
    assert 'ndr_http_requests_total{method="GET",route="/x",status="5xx"} 1' in out
    assert 'le="0.05"} 1' in out and 'le="+Inf"} 2' in out and "g 1.5" in out


async def test_scheduler_runs_inside_the_api(tmp_path: Path) -> None:
    s = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'w.db').as_posix()}",
        storage_dir=tmp_path / "b",
        worker_in_api=True,
        worker_interval_seconds=1,
    )
    METRICS.gauges.pop("ndr_worker_last_tick_timestamp_seconds", None)
    app = create_app(s)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        for _ in range(40):  # the first pass may run before the tables exist; a failed pass never stops the loop
            if "ndr_worker_last_tick_timestamp_seconds" in METRICS.gauges:
                break
            await asyncio.sleep(0.1)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/health/live")).status_code == 200
    assert "ndr_worker_last_tick_timestamp_seconds" in METRICS.gauges


async def test_standalone_worker_refuses_live_plivo(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import worker

    s = Settings(_env_file=None, telephony_provider="plivo")
    monkeypatch.setattr(worker, "get_settings", lambda: s)
    with pytest.raises(SystemExit, match="WORKER_IN_API"):
        await worker.main_loop(once=True)
