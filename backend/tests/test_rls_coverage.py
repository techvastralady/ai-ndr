"""Every tenant-owned table must be RLS-protected (and actually is, on PostgreSQL)."""

from fastapi import FastAPI
from sqlalchemy import text

import app.models as models
from app.db.base import Base
from tests.conftest import IS_POSTGRES

APP_FILTERED_ONLY = {"memberships"}  # needed before a brand is chosen; filtered in application code


def test_every_table_with_brand_id_is_listed_for_rls() -> None:
    with_brand = {t.name for t in Base.metadata.sorted_tables if "brand_id" in t.c}
    assert with_brand - APP_FILTERED_ONLY == set(models.RLS_TABLES)


async def test_rls_enabled_and_forced_in_database(app: FastAPI) -> None:
    if not IS_POSTGRES:
        return
    async with app.state.session_factory() as s:
        rows = (
            await s.execute(
                text("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(:t)"),
                {"t": list(models.RLS_TABLES)},
            )
        ).all()
    assert {r[0] for r in rows} == set(models.RLS_TABLES)
    assert all(r[1] and r[2] for r in rows), [r for r in rows if not (r[1] and r[2])]
