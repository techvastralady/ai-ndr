"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    agent,
    agent_settings,
    api_keys,
    audit_logs,
    auth,
    benchmarks,
    brands,
    calls,
    campaigns,
    health,
    integration,
    integrations,
    lab,
    ndr,
    team,
    telephony_plivo,
)
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import CatchAllMiddleware, RequestContextMiddleware
from app.core.ratelimit import InMemoryRateLimiter, RedisRateLimiter
from app.db.session import create_engine, create_session_factory
from app.lab.storage import LocalStorage


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.storage = LocalStorage(settings.storage_dir)
        redis_limiter = RedisRateLimiter(settings.redis_url) if settings.redis_url else None
        app.state.rate_limiter = redis_limiter or InMemoryRateLimiter()
        yield
        if redis_limiter:
            await redis_limiter.close()
        await engine.dispose()

    app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
    app.state.settings = settings
    install_error_handlers(app)
    app.add_middleware(CatchAllMiddleware)  # innermost: added first
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestContextMiddleware)
    for r in (
        health.router,
        auth.router,
        brands.router,
        team.router,
        api_keys.router,
        audit_logs.router,
        integration.router,
        ndr.router,
        campaigns.router,
        integrations.router,
        integrations.inbound,
        lab.router,
        lab.catalog_router,
        benchmarks.router,
        agent.router,
        calls.router,
        agent_settings.router,
        telephony_plivo.router,
    ):
        app.include_router(r)
    return app


app = create_app()
