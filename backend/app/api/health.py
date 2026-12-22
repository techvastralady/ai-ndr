"""Liveness and readiness endpoints."""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    checks: dict[str, Any] = {}

    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - report any failure
        checks["database"] = f"error: {type(exc).__name__}"

    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url)
            await client.ping()
            await client.aclose()
            checks["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["redis"] = f"error: {type(exc).__name__}"
    else:
        checks["redis"] = "not_configured"

    healthy = all(v in ("ok", "not_configured") for v in checks.values())
    body = {
        "status": "ok" if healthy else "degraded",
        "profile": settings.app_profile,
        "telephony": {
            "provider": settings.telephony_provider,
            "live_calls": settings.telephony_live_calls_enabled,
        },
        "checks": checks,
    }
    return JSONResponse(body, status_code=200 if healthy else 503)
