"""Brand A must never see or change brand B's data. Unknown/foreign brand → 404 (existence not revealed)."""

import re
import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.conftest import Seed, login


def brand_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every (method, path) containing {brand_id}, read from the OpenAPI schema (covers nested routers)."""
    paths = app.openapi()["paths"]
    return [(m.upper(), p) for p, ops in paths.items() if "{brand_id}" in p for m in ops]


async def test_every_brand_route_hides_other_brands(app: FastAPI, client: AsyncClient, seed: Seed) -> None:
    """Auto-discovers EVERY route with {brand_id}; new endpoints are covered automatically."""
    routes = brand_routes(app)
    assert len(routes) >= 10
    h = await login(client, "admin-a@example.com")
    for method, path in routes:
        url = path.replace("{brand_id}", str(seed.brand_b.id))
        url = re.sub(r"\{[a-z_]+\}", str(uuid.uuid4()), url)
        r = await client.request(method, url, headers=h, json={})
        assert r.status_code == 404, f"{method} {path} leaked: {r.status_code} {r.text}"


async def test_nonexistent_brand_is_404_too(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    r = await client.get(f"/brands/{uuid.uuid4()}", headers=h)
    assert r.status_code == 404


async def test_brand_list_only_shows_own_brand(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    assert [b["slug"] for b in (await client.get("/brands", headers=h)).json()] == ["brand-a"]


async def test_cannot_touch_other_brands_rows_through_own_brand_path(client: AsyncClient, seed: Seed) -> None:
    """Right brand in the URL, but the row id belongs to brand B."""
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    b_member = seed.membership_ids["admin_b"]
    assert (
        await client.patch(f"/brands/{a}/members/{b_member}", headers=h, json={"role": "analyst"})
    ).status_code == 404
    assert (await client.delete(f"/brands/{a}/members/{b_member}", headers=h)).status_code == 404
    assert (await client.delete(f"/brands/{a}/api-keys/{seed.key_ids['b']}", headers=h)).status_code == 404
    hb = await login(client, "admin-b@example.com")
    assert len((await client.get(f"/brands/{seed.brand_b.id}/members", headers=hb)).json()) == 1


async def test_lists_never_include_other_brand_rows(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    keys = (await client.get(f"/brands/{a}/api-keys", headers=h)).json()
    assert {k["id"] for k in keys} == {str(seed.key_ids["a"])}
    emails = {m["email"] for m in (await client.get(f"/brands/{a}/members", headers=h)).json()}
    assert "admin-b@example.com" not in emails
    hb = await login(client, "admin-b@example.com")
    await client.post(f"/brands/{seed.brand_b.id}/api-keys", headers=hb, json={"name": "b-only"})
    logs = (await client.get(f"/brands/{a}/audit-logs", headers=h)).json()
    assert all(entry["brand_id"] == str(a) for entry in logs)


async def test_api_key_is_bound_to_its_brand(client: AsyncClient, seed: Seed) -> None:
    ra = await client.get("/integration/v1/whoami", headers={"X-API-Key": seed.key_a})
    rb = await client.get("/integration/v1/whoami", headers={"X-API-Key": seed.key_b})
    assert ra.json()["brand_slug"] == "brand-a" and rb.json()["brand_slug"] == "brand-b"


@pytest.mark.parametrize("email", ["ops-a@example.com", "agent-a@example.com", "analyst-a@example.com"])
async def test_non_admin_roles_also_isolated(client: AsyncClient, seed: Seed, email: str) -> None:
    h = await login(client, email)
    r = await client.get(f"/brands/{seed.brand_b.id}", headers=h)
    assert r.status_code == 404
