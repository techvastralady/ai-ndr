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


async def test_unexpected_errors_are_json_with_cors(app, client: AsyncClient) -> None:  # type: ignore[no-untyped-def]
    @app.get("/__boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    r = await client.get("/__boom", headers={"Origin": "http://localhost:3000", "X-Request-ID": "boom-1"})
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "Internal server error", "request_id": "boom-1"}}
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "kaboom" not in r.text  # internals never leak
