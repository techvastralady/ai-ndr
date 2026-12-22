import pytest
from httpx import AsyncClient

from tests.conftest import Seed, login


@pytest.mark.parametrize(
    ("email", "method", "path", "expected"),
    [
        # Team management: brand admin only
        ("admin-a@example.com", "GET", "/members", 200),
        ("ops-a@example.com", "GET", "/members", 200),
        ("agent-a@example.com", "GET", "/members", 403),
        ("analyst-a@example.com", "GET", "/members", 403),
        # API keys: brand admin only
        ("admin-a@example.com", "GET", "/api-keys", 200),
        ("ops-a@example.com", "GET", "/api-keys", 403),
        ("analyst-a@example.com", "GET", "/api-keys", 403),
        # Audit logs: brand admin only
        ("admin-a@example.com", "GET", "/audit-logs", 200),
        ("analyst-a@example.com", "GET", "/audit-logs", 403),
        # Everyone in the brand can view brand + overview
        ("agent-a@example.com", "GET", "", 200),
        ("analyst-a@example.com", "GET", "/overview", 200),
    ],
)
async def test_role_matrix(
    client: AsyncClient, seed: Seed, email: str, method: str, path: str, expected: int
) -> None:
    h = await login(client, email)
    r = await client.request(method, f"/brands/{seed.brand_a.id}{path}", headers=h)
    assert r.status_code == expected, r.text


async def test_only_super_admin_creates_brands(client: AsyncClient, seed: Seed) -> None:
    body = {"name": "Brand C", "slug": "brand-c"}
    h = await login(client, "admin-a@example.com")
    assert (await client.post("/brands", json=body, headers=h)).status_code == 403
    hs = await login(client, "super@example.com")
    r = await client.post("/brands", json=body, headers=hs)
    assert r.status_code == 201
    assert (await client.post("/brands", json=body, headers=hs)).status_code == 409


async def test_brand_admin_cannot_change_status(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    r = await client.patch(f"/brands/{seed.brand_a.id}", json={"status": "suspended"}, headers=h)
    assert r.status_code == 403
    r = await client.patch(f"/brands/{seed.brand_a.id}", json={"name": "Brand A Renamed"}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "Brand A Renamed"


async def test_ops_manager_cannot_edit_brand(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "ops-a@example.com")
    r = await client.patch(f"/brands/{seed.brand_a.id}", json={"name": "x" * 5}, headers=h)
    assert r.status_code == 403


async def test_team_lifecycle_and_last_admin_protection(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/members"
    new = await client.post(
        base,
        headers=h,
        json={"email": "new@example.com", "role": "analyst", "initial_password": "Fresh-Start-Password-7"},
    )
    assert new.status_code == 201
    mid = new.json()["membership_id"]
    assert (
        await client.post(base, headers=h, json={"email": "new@example.com", "role": "analyst"})
    ).status_code == 409
    r = await client.patch(f"{base}/{mid}", headers=h, json={"role": "ops_manager"})
    assert r.status_code == 200 and r.json()["role"] == "ops_manager"
    # Last brand admin cannot demote/remove themselves.
    own = seed.membership_ids["admin_a"]
    assert (await client.patch(f"{base}/{own}", headers=h, json={"role": "analyst"})).status_code == 403
    assert (await client.delete(f"{base}/{own}", headers=h)).status_code == 403
    assert (await client.delete(f"{base}/{mid}", headers=h)).status_code == 204


async def test_new_member_needs_strong_initial_password(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/members"
    r = await client.post(base, headers=h, json={"email": "x@example.com", "role": "analyst"})
    assert r.status_code == 400
    r = await client.post(
        base, headers=h, json={"email": "x@example.com", "role": "analyst", "initial_password": "short"}
    )
    assert r.status_code == 422


async def test_api_key_shown_once_works_and_can_be_revoked(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/api-keys"
    created = (await client.post(base, headers=h, json={"name": "shopify sync"})).json()
    assert created["key"].startswith("ndr_")
    assert all("key" not in k for k in (await client.get(base, headers=h)).json())
    who = await client.get("/integration/v1/whoami", headers={"X-API-Key": created["key"]})
    assert who.status_code == 200 and who.json()["brand_slug"] == "brand-a"
    assert (await client.delete(f"{base}/{created['id']}", headers=h)).status_code == 204
    assert (
        await client.get("/integration/v1/whoami", headers={"X-API-Key": created["key"]})
    ).status_code == 401


async def test_bad_api_keys_rejected(client: AsyncClient, seed: Seed) -> None:
    for key in ["", "garbage", seed.key_a[:-2] + "xx", "ndr_000000000000_nope"]:
        r = await client.get("/integration/v1/whoami", headers={"X-API-Key": key})
        assert r.status_code == 401, key


async def test_changes_are_audited(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    await client.post(f"/brands/{seed.brand_a.id}/api-keys", headers=h, json={"name": "k1"})
    logs = (await client.get(f"/brands/{seed.brand_a.id}/audit-logs", headers=h)).json()
    assert logs[0]["action"] == "api_key.created"
    assert logs[0]["actor_user_id"] == str(seed.admin_a.id)
