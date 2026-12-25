"""Background worker: runs scheduler ticks and outbound webhook deliveries for every brand.

  python -m app.worker            loop forever (every WORKER_INTERVAL seconds, default 30)
  python -m app.worker --once     one pass, then exit

Safe to run several copies: tasks are claimed with row locks on PostgreSQL.
"""

import argparse
import asyncio
import os
import signal
import time
import uuid
from datetime import UTC, date, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.metrics import METRICS
from app.db.session import create_engine, create_session_factory, set_tenant
from app.models import Campaign
from app.models.enums import CampaignStatus
from app.services import brand_settings, privacy, scheduler, webhooks_out
from app.telephony.base import TelephonyProvider
from app.telephony.registry import get_provider

log = structlog.get_logger("worker")
_LAST_PURGE: dict[uuid.UUID, date] = {}  # retention purge: once a day per brand


async def run_once(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider: TelephonyProvider,
    now: datetime | None = None,
) -> list[scheduler.TickReport]:
    now = now or datetime.now(UTC)
    async with factory() as s:
        await set_tenant(s, None, bypass=True)  # system context: find work across brands
        campaigns = [
            (c.id, c.brand_id)
            for c in (await s.execute(select(Campaign).where(Campaign.status == CampaignStatus.ACTIVE))).scalars()
        ]
    reports = []
    brands = {b for _, b in campaigns}
    for campaign_id, brand_id in campaigns:
        async with factory() as s:
            await set_tenant(s, brand_id)  # everything below runs scoped to one brand
            campaign = await s.get(Campaign, campaign_id)
            if campaign is None:
                continue
            try:
                r = await scheduler.run_campaign_tick(s, settings, campaign, provider, now=now)
                reports.append(r)
                if r.claimed:
                    log.info(
                        "tick", campaign=str(campaign_id), **{k: v for k, v in r.__dict__.items() if k != "campaign_id"}
                    )
            except Exception:
                log.exception("tick_failed", campaign=str(campaign_id))
                await s.rollback()
    async with factory() as s:
        await set_tenant(s, None, bypass=True)
        from app.models import WebhookDelivery

        brands |= {
            b
            for (b,) in (
                await s.execute(select(WebhookDelivery.brand_id).where(WebhookDelivery.status == "pending").distinct())
            ).all()
        }
    for brand_id in brands:
        async with factory() as s:
            await set_tenant(s, brand_id)
            await webhooks_out.deliver_due(s, settings, brand_id, now=now)
            await s.commit()
    await purge_daily(factory, now)
    return reports


async def purge_daily(factory: async_sessionmaker[AsyncSession], now: datetime) -> None:
    """Retention (data protection): once a day per brand, clear old transcripts and anonymise closed customers."""
    from app.agent.kit import get_kit
    from app.models import Brand

    async with factory() as s:
        await set_tenant(s, None, bypass=True)
        brand_ids = [b for (b,) in (await s.execute(select(Brand.id))).all()]
    for brand_id in brand_ids:
        if _LAST_PURGE.get(brand_id) == now.date():
            continue
        async with factory() as s:
            await set_tenant(s, brand_id)
            try:
                brand = await s.get(Brand, brand_id)
                if brand is None:
                    continue
                bs = await brand_settings.get_or_create(s, brand_id)
                eff = brand_settings.effective_agent_settings(brand, bs, get_kit().settings)
                days = brand_settings.retention_days(eff)
                r = await privacy.purge_expired(s, brand_id, now=now, retention_days=days)
                await s.commit()
                _LAST_PURGE[brand_id] = now.date()
                if r.transcripts_cleared or r.customers_anonymised:
                    log.info(
                        "retention_purge",
                        brand=str(brand_id),
                        days=days,
                        transcripts=r.transcripts_cleared,
                        customers=r.customers_anonymised,
                    )
            except Exception:
                log.exception("retention_purge_failed", brand=str(brand_id))
                await s.rollback()


async def main_loop(once: bool) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    if settings.telephony_provider == "plivo":
        raise SystemExit(
            "TELEPHONY_PROVIDER=plivo: run the scheduler inside the API instead (WORKER_IN_API=true), "
            "because Plivo's webhooks and audio stream reach the API process."
        )
    provider = get_provider(settings)
    interval = int(os.environ.get("WORKER_INTERVAL", str(settings.worker_interval_seconds)))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass
    log.info("worker_started", provider=provider.name, interval=interval)
    try:
        while True:
            await run_once(factory, settings, provider)
            METRICS.set("ndr_worker_last_tick_timestamp_seconds", time.time())
            if once:
                break
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                break
            except TimeoutError:
                continue
    finally:
        await engine.dispose()
        log.info("worker_stopped")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    asyncio.run(main_loop(p.parse_args().once))
