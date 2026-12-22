"""Liveness and readiness endpoints."""

import hmac
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select, text

from app.core.metrics import METRICS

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


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """Prometheus metrics. Disabled unless METRICS_TOKEN is set; requires `Authorization: Bearer <token>`.

    Only totals across the platform: no brand names, no customer data."""
    settings = request.app.state.settings
    token = settings.metrics_token.get_secret_value() if settings.metrics_token else None
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(given, token):
        return JSONResponse({"error": {"code": "not_found", "message": "Not Found"}}, status_code=404)
    from app.db.session import set_tenant
    from app.models import CallTask, NdrEvent, WebhookDelivery
    from app.telephony.live import REGISTRY

    extra: dict[str, float] = {}
    async with request.app.state.session_factory() as s:
        await set_tenant(s, None, bypass=True)  # platform-wide counts only
        for status, n in (await s.execute(select(CallTask.status, func.count()).group_by(CallTask.status))).all():
            extra[f"ndr_call_tasks_{status}"] = n
        for status, n in (await s.execute(select(NdrEvent.status, func.count()).group_by(NdrEvent.status))).all():
            extra[f"ndr_ndr_events_{status}"] = n
        for status, n in (
            await s.execute(select(WebhookDelivery.status, func.count()).group_by(WebhookDelivery.status))
        ).all():
            extra[f"ndr_webhook_deliveries_{status}"] = n
    extra["ndr_live_calls_in_progress"] = len(REGISTRY._calls)
    return Response(METRICS.render(extra), media_type="text/plain; version=0.0.4")
