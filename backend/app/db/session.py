"""Async engine, session factory and per-transaction tenant settings for PostgreSQL RLS."""

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, SessionTransaction
from sqlalchemy.pool import StaticPool

from app.core.config import Settings

BRAND_KEY = "brand_id"
BYPASS_KEY = "rls_bypass"


def sqlite_path(url: str) -> str | None:
    """File path of a SQLite URL, None for in-memory or non-SQLite URLs."""
    if not url.startswith("sqlite"):
        return None
    path = url.split(":///", 1)[1] if ":///" in url else ""
    return None if path in ("", ":memory:") else path


def ensure_sqlite_dir(url: str) -> None:
    path = sqlite_path(url)
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)


def create_engine(settings: Settings) -> AsyncEngine:
    kwargs: dict[str, Any] = {}
    if settings.is_sqlite:
        if sqlite_path(settings.database_url) is None:
            # One shared connection, otherwise every connection sees its own empty in-memory DB.
            kwargs.update(poolclass=StaticPool, connect_args={"check_same_thread": False})
        ensure_sqlite_dir(settings.database_url)
    else:
        kwargs["pool_pre_ping"] = True
    return create_async_engine(settings.database_url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def _apply_settings_sql(connection: Connection, info: dict[str, Any]) -> None:
    if connection.dialect.name != "postgresql":
        return
    brand = info.get(BRAND_KEY)
    connection.execute(
        text("SELECT set_config('app.brand_id', :b, true), set_config('app.rls_bypass', :x, true)"),
        {"b": str(brand) if brand else "", "x": "on" if info.get(BYPASS_KEY) else "off"},
    )


@event.listens_for(Session, "after_begin")
def _on_begin(session: Session, transaction: SessionTransaction, connection: Connection) -> None:
    _apply_settings_sql(connection, session.info)


async def set_tenant(session: AsyncSession, brand_id: uuid.UUID | None, *, bypass: bool = False) -> None:
    """Scope the session to one brand (PostgreSQL RLS). Applies now and to every later transaction."""
    session.info[BRAND_KEY] = brand_id
    session.info[BYPASS_KEY] = bypass
    if session.in_transaction():
        conn = await session.connection()
        await conn.run_sync(lambda c: _apply_settings_sql(c, session.info))
