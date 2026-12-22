from httpx import AsyncClient


async def test_request_id_generated_and_echoed(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert len(r.headers["x-request-id"]) == 32
    r = await client.get("/health/live", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123"
    r = await client.get("/health/live", headers={"X-Request-ID": "bad id with spaces"})
    assert r.headers["x-request-id"] != "bad id with spaces"


async def test_uniform_error_body(client: AsyncClient) -> None:
    r = await client.get("/does-not-exist", headers={"X-Request-ID": "req-1"})
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "not_found", "message": "Not Found", "request_id": "req-1"}}
    r = await client.post("/auth/login", json={"email": "not-an-email"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
