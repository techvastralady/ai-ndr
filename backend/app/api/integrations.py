"""Integration configs (credentials write-only), manual sync, inbound signed webhooks, outbound endpoints."""

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import ValidationError

from app.api.deps import BrandContext, SessionDep, SettingsDep, brand_access, client_ip
from app.core.config import Settings
from app.core.crypto import decrypt_str, encrypt_json, encrypt_str
from app.core.errors import AppError, NotFound, Unauthorized
from app.core.rbac import Permission
from app.core.webhooks import new_webhook_secret
from app.db.session import set_tenant
from app.integrations.registry import ADAPTERS, build_adapter
from app.models import Brand, IntegrationConfig, WebhookDelivery, WebhookEndpoint
from app.schemas.ndr import (
    IntegrationCreate,
    IntegrationCreated,
    IntegrationOut,
    IntegrationUpdate,
    SyncOut,
    WebhookDeliveryOut,
    WebhookEndpointCreate,
    WebhookEndpointCreated,
    WebhookEndpointOut,
)
from app.services import audit, webhooks_out
from app.services.ingest import ingest_ndrs
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}", tags=["integrations"])
inbound = APIRouter(prefix="/webhooks/inbound", tags=["inbound webhooks"])
Admin = Annotated[BrandContext, Depends(brand_access(Permission.SETTINGS_MANAGE))]
Ops = Annotated[BrandContext, Depends(brand_access(Permission.ORDERS_MANAGE))]


def _out(request: Request, c: IntegrationConfig) -> IntegrationOut:
    return IntegrationOut(
        id=c.id,
        provider=c.provider,
        name=c.name,
        enabled=c.enabled,
        mode=c.mode,
        settings=c.settings,
        has_credentials=bool(c.credentials_encrypted),
        inbound_webhook_url=str(request.base_url).rstrip("/") + f"/webhooks/inbound/{c.id}",
        last_sync_at=c.last_sync_at,
        created_at=c.created_at,
    )


@router.get("/integrations", response_model=list[IntegrationOut])
async def list_integrations(request: Request, ctx: Admin, session: SessionDep) -> list[IntegrationOut]:
    rows = await TenantRepository(session, IntegrationConfig, ctx.brand_id).list(order_by=IntegrationConfig.created_at)
    return [_out(request, c) for c in rows]


@router.post("/integrations", response_model=IntegrationCreated, status_code=status.HTTP_201_CREATED)
async def create_integration(
    body: IntegrationCreate, request: Request, ctx: Admin, session: SessionDep, settings: SettingsDep
) -> IntegrationCreated:
    secret = new_webhook_secret()
    c = TenantRepository(session, IntegrationConfig, ctx.brand_id).add(
        IntegrationConfig(
            provider=body.provider,
            name=body.name,
            settings=body.settings,
            mode="mock",
            credentials_encrypted=encrypt_json(settings, body.credentials) if body.credentials else None,
            inbound_secret_encrypted=encrypt_str(settings, secret),
        )
    )
    await session.flush()
    audit.record(
        session,
        "integration.created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="integration",
        resource_id=c.id,
        ip=client_ip(request),
        details={"provider": c.provider, "name": c.name},
    )
    await session.commit()
    return IntegrationCreated(**_out(request, c).model_dump(), inbound_secret=secret)


@router.patch("/integrations/{integration_id}", response_model=IntegrationOut)
async def update_integration(
    integration_id: uuid.UUID,
    body: IntegrationUpdate,
    request: Request,
    ctx: Admin,
    session: SessionDep,
    settings: SettingsDep,
) -> IntegrationOut:
    c = await TenantRepository(session, IntegrationConfig, ctx.brand_id).get_or_404(integration_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("mode") == "live" and settings.integrations_mode != "live":
        raise AppError("Live integrations are disabled on this platform (owner approval required)")
    if "credentials" in changes:
        creds = changes.pop("credentials") or {}
        c.credentials_encrypted = encrypt_json(settings, creds) if creds else None
    for k, v in changes.items():
        setattr(c, k, v)
    audit.record(
        session,
        "integration.updated",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="integration",
        resource_id=c.id,
        ip=client_ip(request),
        details={"fields": sorted(body.model_dump(exclude_unset=True))},
    )
    await session.commit()
    return _out(request, c)


@router.delete("/integrations/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(integration_id: uuid.UUID, request: Request, ctx: Admin, session: SessionDep) -> Response:
    repo = TenantRepository(session, IntegrationConfig, ctx.brand_id)
    c = await repo.get_or_404(integration_id)
    await repo.delete(c)
    audit.record(
        session,
        "integration.deleted",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="integration",
        resource_id=integration_id,
        ip=client_ip(request),
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/integrations/{integration_id}/sync", response_model=SyncOut)
async def sync_integration(
    integration_id: uuid.UUID, request: Request, ctx: Ops, session: SessionDep, settings: SettingsDep
) -> SyncOut:
    c = await TenantRepository(session, IntegrationConfig, ctx.brand_id).get_or_404(integration_id)
    if not c.enabled:
        raise AppError("Integration is disabled")
    adapter = build_adapter(c, settings)
    items = await adapter.fetch_ndr_events(c.last_sync_at)
    c.settings = dict(adapter.settings)  # adapters may advance cursors
    result = await ingest_ndrs(session, ctx.brand_id, items, source=c.provider, integration_id=c.id)
    c.last_sync_at = datetime.now(UTC)
    for nid in result.ndr_ids:
        await webhooks_out.enqueue(session, ctx.brand_id, "ndr.created", {"ndr_event_id": str(nid)})
    audit.record(
        session,
        "integration.synced",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="integration",
        resource_id=c.id,
        ip=client_ip(request),
        details={"fetched": len(items), "created": result.created},
    )
    await session.commit()
    return SyncOut(fetched=len(items), created=result.created, duplicates=result.duplicates, enrolled=result.enrolled)


@inbound.post("/{integration_id}", status_code=status.HTTP_202_ACCEPTED)
async def receive_webhook(
    integration_id: uuid.UUID, request: Request, session: SessionDep, settings: SettingsDep
) -> dict[str, int]:
    """Public endpoint for courier/OMS webhooks. Authenticated ONLY by the signature; same 404 for every failure
    before the signature check so integration ids cannot be probed."""
    body = await request.body()
    if len(body) > 2 * 1024 * 1024:
        raise AppError("Payload too large")
    await set_tenant(session, None, bypass=True)  # find which brand owns this integration
    c = await session.get(IntegrationConfig, integration_id)
    brand = await session.get(Brand, c.brand_id) if c else None
    if c is None or not c.enabled or brand is None or brand.status != "active":
        raise NotFound("Not found")
    adapter = build_adapter(c, settings)
    secret = decrypt_str(settings, c.inbound_secret_encrypted) if c.inbound_secret_encrypted else None
    if not adapter.verify_webhook(dict(request.headers), body, secret):
        raise Unauthorized("Invalid signature")
    await set_tenant(session, c.brand_id)
    try:
        items = adapter.parse_webhook(json.loads(body or b"{}"))
    except (ValueError, ValidationError) as exc:
        raise AppError(f"Payload could not be parsed: {type(exc).__name__}") from exc
    result = await ingest_ndrs(session, c.brand_id, items, source=c.provider, integration_id=c.id)
    for nid in result.ndr_ids:
        await webhooks_out.enqueue(session, c.brand_id, "ndr.created", {"ndr_event_id": str(nid)})
    audit.record(
        session,
        "integration.webhook_received",
        brand_id=c.brand_id,
        resource_type="integration",
        resource_id=c.id,
        details={"parsed": len(items), "created": result.created},
    )
    await session.commit()
    return {"received": len(items), "created": result.created, "duplicates": result.duplicates}


# --- outbound endpoints ---------------------------------------------------------------------------


def _ep_out(e: WebhookEndpoint) -> WebhookEndpointOut:
    return WebhookEndpointOut(id=e.id, url=e.url, events=e.events, enabled=e.enabled, created_at=e.created_at)


@router.get("/webhook-endpoints", response_model=list[WebhookEndpointOut])
async def list_endpoints(ctx: Admin, session: SessionDep) -> list[WebhookEndpointOut]:
    return [_ep_out(e) for e in await TenantRepository(session, WebhookEndpoint, ctx.brand_id).list()]


@router.post("/webhook-endpoints", response_model=WebhookEndpointCreated, status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    body: WebhookEndpointCreate, request: Request, ctx: Admin, session: SessionDep, settings: SettingsDep
) -> WebhookEndpointCreated:
    bad = [e for e in body.events if e not in webhooks_out.EVENTS]
    if bad:
        raise AppError(f"Unknown events: {', '.join(bad)}. Allowed: {', '.join(webhooks_out.EVENTS)}")
    secret = new_webhook_secret()
    e = TenantRepository(session, WebhookEndpoint, ctx.brand_id).add(
        WebhookEndpoint(url=str(body.url), events=body.events, secret_encrypted=encrypt_str(settings, secret))
    )
    await session.flush()
    audit.record(
        session,
        "webhook_endpoint.created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="webhook_endpoint",
        resource_id=e.id,
        ip=client_ip(request),
        details={"url": e.url},
    )
    await session.commit()
    return WebhookEndpointCreated(**_ep_out(e).model_dump(), secret=secret)


@router.delete("/webhook-endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(endpoint_id: uuid.UUID, request: Request, ctx: Admin, session: SessionDep) -> Response:
    repo = TenantRepository(session, WebhookEndpoint, ctx.brand_id)
    await repo.delete(await repo.get_or_404(endpoint_id))
    audit.record(
        session,
        "webhook_endpoint.deleted",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="webhook_endpoint",
        resource_id=endpoint_id,
        ip=client_ip(request),
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/webhook-deliveries", response_model=list[WebhookDeliveryOut])
async def list_deliveries(ctx: Admin, session: SessionDep) -> list[WebhookDelivery]:
    repo = TenantRepository(session, WebhookDelivery, ctx.brand_id)
    return list(await repo.list(order_by=WebhookDelivery.created_at.desc(), limit=200))


def providers() -> list[str]:
    return sorted(ADAPTERS)


__all__ = ["inbound", "router", "providers", "Settings"]
