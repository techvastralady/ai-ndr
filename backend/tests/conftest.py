import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

import app.models  # noqa: F401 - register models
from app.core.config import Settings
from app.core.rbac import Role
from app.core.security import hash_password, new_api_key
from app.db.base import Base
from app.db.session import set_tenant
from app.main import create_app
from app.models import ApiKey, Brand, Membership, User

PASSWORD = "Correct-Horse-Battery-9"  # test-only value


def _test_db_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")


IS_POSTGRES = _test_db_url().startswith("postgresql")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # CI sets TEST_DATABASE_URL / TEST_REDIS_URL to real Postgres/Redis; locally we use in-memory SQLite.
    return Settings(
        _env_file=None,
        database_url=_test_db_url(),
        redis_url=os.environ.get("TEST_REDIS_URL") or None,
        storage_dir=tmp_path / "blobs",
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        engine = application.state.engine
        async with engine.begin() as conn:
            if IS_POSTGRES:
                # Schema comes from Alembic migrations (run in CI before tests); just empty the tables.
                tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
                await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
            else:
                await conn.run_sync(Base.metadata.create_all)
        if settings.redis_url:
            import redis.asyncio as aioredis

            r = aioredis.from_url(settings.redis_url)
            await r.flushdb()
            await r.aclose()
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@dataclass
class Seed:
    brand_a: Brand
    brand_b: Brand
    super_admin: User
    admin_a: User
    admin_b: User
    ops_a: User
    agent_a: User
    analyst_a: User
    key_a: str
    key_b: str
    membership_ids: dict[str, uuid.UUID]
    key_ids: dict[str, uuid.UUID]


@pytest.fixture
async def seed(app: FastAPI) -> Seed:
    """Two brands with one user per role in brand A, an admin in brand B and an API key per brand."""
    async with app.state.session_factory() as s:
        await set_tenant(s, None, bypass=True)  # test setup writes across brands
        a = Brand(name="Brand A", slug="brand-a")
        b = Brand(name="Brand B", slug="brand-b")
        s.add_all([a, b])
        pw = hash_password(PASSWORD)

        def user(email: str, sa: bool = False) -> User:
            u = User(email=email, full_name=email.split("@")[0], password_hash=pw, is_super_admin=sa)
            s.add(u)
            return u

        sup = user("super@example.com", sa=True)
        users = {
            "admin_a": user("admin-a@example.com"),
            "admin_b": user("admin-b@example.com"),
            "ops_a": user("ops-a@example.com"),
            "agent_a": user("agent-a@example.com"),
            "analyst_a": user("analyst-a@example.com"),
        }
        await s.flush()
        roles = {
            "admin_a": (a, Role.BRAND_ADMIN),
            "admin_b": (b, Role.BRAND_ADMIN),
            "ops_a": (a, Role.OPS_MANAGER),
            "agent_a": (a, Role.CALLING_AGENT),
            "analyst_a": (a, Role.ANALYST),
        }
        mems = {k: Membership(user_id=users[k].id, brand_id=br.id, role=r.value) for k, (br, r) in roles.items()}
        s.add_all(mems.values())
        full_a, lk_a, h_a = new_api_key()
        full_b, lk_b, h_b = new_api_key()
        ka = ApiKey(brand_id=a.id, name="key a", lookup=lk_a, key_hash=h_a)
        kb = ApiKey(brand_id=b.id, name="key b", lookup=lk_b, key_hash=h_b)
        s.add_all([ka, kb])
        await s.commit()
        return Seed(
            brand_a=a,
            brand_b=b,
            super_admin=sup,
            key_a=full_a,
            key_b=full_b,
            membership_ids={k: m.id for k, m in mems.items()},
            key_ids={"a": ka.id, "b": kb.id},
            **users,
        )


async def login(client: AsyncClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
