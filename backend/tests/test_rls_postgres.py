"""Database-level isolation (PostgreSQL row-level security). Runs only against Postgres (CI)."""

import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db.session import set_tenant
from app.models import ApiKey, AuditLog
from tests.conftest import IS_POSTGRES, Seed

pytestmark = pytest.mark.skipif(not IS_POSTGRES, reason="RLS is PostgreSQL-only")


async def test_app_role_is_not_superuser(app: FastAPI) -> None:
    async with app.state.session_factory() as s:
        is_super = await s.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))
    assert is_super is False, "Tests must run as a non-superuser role, or RLS is silently bypassed"


async def test_rls_filters_rows_without_any_where_clause(app: FastAPI, seed: Seed) -> None:
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        keys = (await s.execute(select(ApiKey))).scalars().all()  # deliberately unfiltered
        assert {k.brand_id for k in keys} == {seed.brand_a.id}


async def test_rls_hides_everything_without_tenant(app: FastAPI, seed: Seed) -> None:
    async with app.state.session_factory() as s:
        await set_tenant(s, None)
        assert (await s.execute(select(ApiKey))).scalars().all() == []
        assert (await s.execute(select(AuditLog))).scalars().all() == []


async def test_rls_blocks_writing_rows_for_another_brand(app: FastAPI, seed: Seed) -> None:
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_a.id)
        s.add(AuditLog(brand_id=seed.brand_b.id, action="evil.write", details={}))
        with pytest.raises(DBAPIError, match="row-level security"):
            await s.commit()


async def test_tenant_setting_survives_commit(app: FastAPI, seed: Seed) -> None:
    async with app.state.session_factory() as s:
        await set_tenant(s, seed.brand_b.id)
        await s.commit()  # new transaction must re-apply the brand setting
        keys = (await s.execute(select(ApiKey))).scalars().all()
        assert {k.brand_id for k in keys} == {seed.brand_b.id}
