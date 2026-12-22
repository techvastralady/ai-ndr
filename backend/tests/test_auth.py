from httpx import AsyncClient

from tests.conftest import PASSWORD, Seed, login


async def test_login_returns_token_and_httponly_refresh_cookie(client: AsyncClient, seed: Seed) -> None:
    r = await client.post("/auth/login", json={"email": "ADMIN-A@example.com", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"
    cookie = r.headers["set-cookie"]
    assert "ndr_refresh=" in cookie and "HttpOnly" in cookie and "Path=/auth" in cookie
    assert "refresh_token" not in r.json()  # never exposed to JavaScript


async def test_wrong_password_and_unknown_user_look_identical(client: AsyncClient, seed: Seed) -> None:
    r1 = await client.post("/auth/login", json={"email": "admin-a@example.com", "password": "wrong-password"})
    r2 = await client.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["error"]["message"] == r2.json()["error"]["message"]


async def test_me_lists_only_own_brands_with_permissions(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "analyst-a@example.com")
    me = (await client.get("/auth/me", headers=h)).json()
    assert [b["brand_slug"] for b in me["brands"]] == ["brand-a"]
    assert me["brands"][0]["role"] == "analyst"
    assert "team:manage" not in me["brands"][0]["permissions"]


async def test_super_admin_me_lists_all_brands(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "super@example.com")
    me = (await client.get("/auth/me", headers=h)).json()
    assert {b["brand_slug"] for b in me["brands"]} == {"brand-a", "brand-b"}


async def test_missing_and_bad_tokens_rejected(client: AsyncClient, seed: Seed) -> None:
    assert (await client.get("/auth/me")).status_code == 401
    r = await client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


async def test_refresh_rotates_and_reuse_revokes_family(client: AsyncClient, seed: Seed) -> None:
    await login(client, "admin-a@example.com")
    old = client.cookies.get("ndr_refresh")
    r = await client.post("/auth/refresh")
    assert r.status_code == 200 and r.json()["access_token"]
    new = client.cookies.get("ndr_refresh")
    assert new and new != old

    # Replay the old (rotated) token: treated as theft, whole family revoked.
    client.cookies.set("ndr_refresh", old, path="/auth")
    assert (await client.post("/auth/refresh")).status_code == 401
    client.cookies.set("ndr_refresh", new, path="/auth")
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_logout_revokes_refresh_token(client: AsyncClient, seed: Seed) -> None:
    await login(client, "admin-a@example.com")
    token = client.cookies.get("ndr_refresh")
    assert (await client.post("/auth/logout")).status_code == 204
    client.cookies.set("ndr_refresh", token, path="/auth")
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_login_rate_limited(client: AsyncClient, seed: Seed) -> None:
    for _ in range(5):
        await client.post("/auth/login", json={"email": "admin-a@example.com", "password": "nope-nope"})
    r = await client.post("/auth/login", json={"email": "admin-a@example.com", "password": PASSWORD})
    assert r.status_code == 429
    assert r.headers.get("retry-after")


async def test_inactive_user_cannot_log_in_or_use_token(client: AsyncClient, seed: Seed, app) -> None:  # type: ignore[no-untyped-def]
    h = await login(client, "ops-a@example.com")
    async with app.state.session_factory() as s:
        from app.models import User

        u = await s.get(User, seed.ops_a.id)
        u.is_active = False
        await s.commit()
    assert (await client.get("/auth/me", headers=h)).status_code == 401
    r = await client.post("/auth/login", json={"email": "ops-a@example.com", "password": PASSWORD})
    assert r.status_code == 401


async def test_change_password_enforces_policy_and_signs_out_sessions(
    client: AsyncClient, seed: Seed
) -> None:
    h = await login(client, "agent-a@example.com")
    weak = await client.post(
        "/auth/change-password", headers=h, json={"current_password": PASSWORD, "new_password": "short"}
    )
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "weak_password"
    ok = await client.post(
        "/auth/change-password",
        headers=h,
        json={"current_password": PASSWORD, "new_password": "A-much-better-passphrase-42"},
    )
    assert ok.status_code == 204
    assert (await client.post("/auth/refresh")).status_code == 401
    await login(client, "agent-a@example.com", "A-much-better-passphrase-42")


async def test_login_events_are_audited(client: AsyncClient, seed: Seed) -> None:
    await client.post("/auth/login", json={"email": "admin-a@example.com", "password": "bad-password"})
    await login(client, "admin-a@example.com")
    h = await login(client, "super@example.com")
    actions = [e["action"] for e in (await client.get("/admin/audit-logs", headers=h)).json()]
    assert "auth.login_failed" in actions and actions.count("auth.login") >= 2
