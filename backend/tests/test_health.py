import os

from httpx import AsyncClient


async def test_live(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_ready_reports_database_ok(client: AsyncClient) -> None:
    r = await client.get("/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["checks"]["database"] == "ok"
    assert body["profile"] == "free_dev"
    assert body["telephony"] == {"provider": "mock", "live_calls": False}
    expected_redis = "ok" if os.environ.get("TEST_REDIS_URL") else "not_configured"
    assert body["checks"]["redis"] == expected_redis


async def test_cors_allows_dashboard_origin(client: AsyncClient) -> None:
    r = await client.get("/health/live", headers={"Origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


async def test_cors_rejects_unknown_origin(client: AsyncClient) -> None:
    r = await client.get("/health/live", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
