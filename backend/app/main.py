"""FastAPI application factory."""

import asyncio
import contextlib
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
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
    privacy,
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


async def _scheduler_loop(app: FastAPI) -> None:
    """The scheduler inside the API process (WORKER_IN_API=true). One failed pass never stops the loop."""
    from app.core.metrics import METRICS
    from app.telephony.registry import get_provider
    from app.worker import run_once

    settings = app.state.settings
    provider = get_provider(settings)
    log = structlog.get_logger("scheduler")
    log.info("scheduler_in_api_started", provider=provider.name, interval=settings.worker_interval_seconds)
    while True:
        try:
            await run_once(app.state.session_factory, settings, provider)
            METRICS.set("ndr_worker_last_tick_timestamp_seconds", time.time())
        except Exception:  # noqa: BLE001
            log.exception("scheduler_pass_failed")
        await asyncio.sleep(settings.worker_interval_seconds)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if settings.ndr_asr_model:  # the speech services read it from the environment
        os.environ.setdefault("NDR_ASR_MODEL", settings.ndr_asr_model)
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.storage = LocalStorage(settings.storage_dir)
        redis_limiter = RedisRateLimiter(settings.redis_url) if settings.redis_url else None
        app.state.rate_limiter = redis_limiter or InMemoryRateLimiter()
        worker_task = asyncio.create_task(_scheduler_loop(app)) if settings.worker_in_api else None
        yield
        if worker_task:
            worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker_task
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
        privacy.router,
    ):
        app.include_router(r)
    return app


app = create_app()
