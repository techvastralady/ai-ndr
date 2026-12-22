"""Brand agent settings (script values, voice, languages, cost rates) and usage / cost analytics."""

import math
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.agent.kit import get_kit
from app.api.deps import BrandContext, SessionDep, brand_access, client_ip
from app.core.errors import AppError
from app.core.rbac import Permission
from app.models import Brand, CallAttempt, NdrEvent
from app.services import audit
from app.services import brand_settings as svc
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}", tags=["brand settings & analytics"])
View = Annotated[BrandContext, Depends(brand_access(Permission.BRAND_VIEW))]
Manage = Annotated[BrandContext, Depends(brand_access(Permission.SETTINGS_MANAGE))]
Reports = Annotated[BrandContext, Depends(brand_access(Permission.REPORTS_VIEW))]

SIMULATED_PROVIDERS = {"mock", "simulated"}


class SettingsIn(BaseModel):
    agent: dict[str, str | None] | None = None  # value None = back to the kit default
    voice: dict[str, Any] | None = None
    languages: dict[str, list[str]] | None = None
    rates: dict[str, float | str | None] | None = None
    version: int | None = Field(default=None, description="send the version you edited to avoid overwriting")


async def _view(session: SessionDep, brand: Brand) -> dict[str, Any]:
    bs = await svc.get_or_create(session, brand.id)
    kit = get_kit().settings
    eff = svc.effective_agent_settings(brand, bs, kit)
    return {
        "version": bs.version,
        "updated_at": bs.updated_at,
        "settings": [
            {
                "key": k,
                "label": s.label,
                "kind": s.kind,
                "help": s.help,
                "options": list(s.options),
                "kit_default": kit.get(k, ""),
                "value": (bs.agent or {}).get(k),
                "effective": eff.get(k, ""),
                "missing": k in svc.missing_settings(eff),
            }
            for k, s in svc.SPECS.items()
        ],
        "missing": svc.missing_settings(eff),
        "voice": {**{"engine": "mock", "voice_name": "", "rate": 0}, **(bs.voice or {}), "engines": svc.VOICE_ENGINES},
        "languages": {
            "enabled": svc.enabled_languages(brand, bs),
            "default": brand.default_language,
            "available": svc.LANGUAGES,
        },
        "rates": {**{k: None for k in svc.RATE_KEYS}, **(bs.rates or {}), "labels": svc.RATE_KEYS},
    }


@router.get("/agent-settings")
async def get_settings(ctx: View, session: SessionDep) -> dict[str, Any]:
    brand = await session.get(Brand, ctx.brand_id)
    assert brand is not None
    out = await _view(session, brand)
    await session.commit()
    return out


@router.put("/agent-settings")
async def put_settings(body: SettingsIn, ctx: Manage, session: SessionDep, request: Request) -> dict[str, Any]:
    brand = await session.get(Brand, ctx.brand_id)
    assert brand is not None
    bs = await svc.get_or_create(session, brand.id)
    if body.version is not None and body.version != bs.version:
        raise AppError("Someone else changed these settings. Reload and try again.")
    changed: list[str] = []
    if body.agent is not None:
        agent = dict(bs.agent or {})
        for k, v in body.agent.items():
            if v is None or str(v).strip() == "":
                if k in agent:
                    agent.pop(k)
                    changed.append(f"agent.{k}")
                continue
            nv = svc.validate(k, v)
            if agent.get(k) != nv:
                agent[k] = nv
                changed.append(f"agent.{k}")
        bs.agent = agent
    if body.voice is not None:
        engine = str(body.voice.get("engine", "mock"))
        meta = next((e for e in svc.VOICE_ENGINES if e["id"] == engine), None)
        if meta is None or not meta["available"]:
            raise AppError("That voice engine is not available on this server")
        rate = int(body.voice.get("rate", 0) or 0)
        if not -5 <= rate <= 5:
            raise AppError("Speaking rate must be between -5 and 5")
        bs.voice = {"engine": engine, "voice_name": str(body.voice.get("voice_name", ""))[:80], "rate": rate}
        changed.append("voice")
    if body.languages is not None:
        enabled = [x for x in body.languages.get("enabled", []) if x in svc.LANGUAGES]
        if not enabled:
            raise AppError("Enable at least one language")
        if brand.default_language not in enabled:
            raise AppError("The brand's default language must stay enabled (change the default first)")
        bs.languages = {"enabled": enabled}
        changed.append("languages")
    if body.rates is not None:
        rates: dict[str, Any] = {}
        for k, rv in body.rates.items():
            if k == "note":
                rates["note"] = str(rv or "")[:300]
            elif k in svc.RATE_KEYS:
                if rv is None or rv == "":
                    continue
                try:
                    f = float(rv)
                except (TypeError, ValueError) as exc:
                    raise AppError(f"{svc.RATE_KEYS[k]}: a number") from exc
                if not (0 <= f <= 1_000_000) or math.isnan(f):
                    raise AppError(f"{svc.RATE_KEYS[k]}: 0 or more")
                rates[k] = f
        bs.rates = rates
        changed.append("rates")
    if changed:
        bs.version += 1
        bs.updated_by = ctx.user.id if ctx.user else None
        audit.record(
            session,
            "brand.settings_updated",
            brand_id=brand.id,
            actor_user_id=bs.updated_by,
            resource_type="brand_settings",
            resource_id=bs.id,
            details={"changed": changed},
            ip=client_ip(request),
        )
    await session.flush()
    out = await _view(session, brand)
    await session.commit()
    return out


# ---------------------------------------------------------------- analytics
def _period(days: int, tz: ZoneInfo) -> tuple[date, datetime, datetime]:
    """The last `days` calendar days in the brand's timezone, today included, nothing after today."""
    today = datetime.now(tz).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime.combine(start_day, datetime.min.time(), tzinfo=tz).astimezone(UTC)
    until = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=tz).astimezone(UTC)
    return start_day, since, until


async def _calls(session: SessionDep, ctx: BrandContext, days: int) -> tuple[Brand, ZoneInfo, date, list[CallAttempt]]:
    brand = await session.get(Brand, ctx.brand_id)
    assert brand is not None
    tz = ZoneInfo(brand.timezone or "Asia/Kolkata")
    start_day, since, until = _period(days, tz)
    rows = await TenantRepository(session, CallAttempt, ctx.brand_id).list(
        CallAttempt.started_at < until, CallAttempt.started_at >= since, limit=100_000
    )
    return brand, tz, start_day, list(rows)


def _billable_minutes(r: CallAttempt) -> int:
    return math.ceil(r.duration_seconds / 60) if r.status == "answered" and r.duration_seconds > 0 else 0


@router.get("/usage")
async def usage(ctx: Reports, session: SessionDep, days: Annotated[int, Query(ge=1, le=90)] = 30) -> dict[str, Any]:
    brand, tz, start_day, rows = await _calls(session, ctx, days)
    per_day: dict[date, dict[str, Any]] = {
        start_day + timedelta(days=i): {"attempts": 0, "answered": 0, "billable_minutes": 0, "talk_seconds": 0}
        for i in range(days)
    }
    for r in rows:
        d = r.started_at.astimezone(tz).date()
        row = per_day.setdefault(d, {"attempts": 0, "answered": 0, "billable_minutes": 0, "talk_seconds": 0})
        row["attempts"] += 1
        if r.status == "answered":
            row["answered"] += 1
            row["talk_seconds"] += r.duration_seconds
            row["billable_minutes"] += _billable_minutes(r)
    answered = [r for r in rows if r.status == "answered"]
    return {
        "days": days,
        "timezone": str(tz),
        "simulated_only": all(r.provider in SIMULATED_PROVIDERS for r in rows),
        "totals": {
            "attempts": len(rows),
            "answered": len(answered),
            "answer_rate": round(len(answered) / len(rows), 3) if rows else None,
            "billable_minutes": sum(_billable_minutes(r) for r in rows),
            "avg_answered_seconds": round(sum(r.duration_seconds for r in answered) / len(answered), 1)
            if answered
            else None,
        },
        "by_provider": dict(Counter(r.provider for r in rows)),
        "by_status": dict(Counter(r.status for r in rows)),
        "outcomes": dict(Counter(r.outcome for r in answered if r.outcome)),
        "daily": [{"day": d.isoformat(), **v} for d, v in sorted(per_day.items())],
    }


@router.get("/costs")
async def costs(ctx: Reports, session: SessionDep, days: Annotated[int, Query(ge=1, le=90)] = 30) -> dict[str, Any]:
    brand, tz, start_day, rows = await _calls(session, ctx, days)
    bs = await svc.get_or_create(session, brand.id)
    await session.commit()
    rates = {k: v for k, v in (bs.rates or {}).items() if k in svc.RATE_KEYS and v is not None}
    simulated_only = all(r.provider in SIMULATED_PROVIDERS for r in rows)
    minutes = sum(_billable_minutes(r) for r in rows)
    answered = sum(1 for r in rows if r.status == "answered")
    delivery_saves = sum(
        1
        for r in rows
        if r.outcome in ("REATTEMPT_CONFIRMED", "RESCHEDULED", "REATTEMPT_ADDRESS_UPDATED", "REATTEMPT_PHONE_UPDATED")
    )
    ndrs = await TenantRepository(session, NdrEvent, brand.id).list(NdrEvent.status == "resolved", limit=100_000)
    resolved = len([n for n in ndrs if n.updated_at and n.updated_at.astimezone(tz).date() >= start_day])
    lines: list[dict[str, Any]] = []
    if "telephony_inr_per_min" in rates:
        lines.append(
            {
                "item": "Phone minutes",
                "quantity": minutes,
                "rate": rates["telephony_inr_per_min"],
                "inr": round(minutes * rates["telephony_inr_per_min"], 2),
            }
        )
    if "per_call_inr" in rates:
        lines.append(
            {
                "item": "Call attempts",
                "quantity": len(rows),
                "rate": rates["per_call_inr"],
                "inr": round(len(rows) * rates["per_call_inr"], 2),
            }
        )
    if "monthly_fixed_inr" in rates:
        lines.append(
            {
                "item": f"Fixed costs ({days} of 30 days)",
                "quantity": round(days / 30, 3),
                "rate": rates["monthly_fixed_inr"],
                "inr": round(rates["monthly_fixed_inr"] * days / 30, 2),
            }
        )
    estimate = round(sum(x["inr"] for x in lines), 2) if lines else None
    per_day: defaultdict[str, int] = defaultdict(int)
    for r in rows:
        per_day[r.started_at.astimezone(tz).date().isoformat()] += _billable_minutes(r)
    return {
        "days": days,
        # Mock and simulated calls cost nothing: no paid service is connected. Real spend would come from invoices.
        "actual_inr": 0.0 if simulated_only else None,
        "actual_note": "All calls in this period were mock or simulated: no paid service was used."
        if simulated_only
        else "Real provider invoices are not connected yet, so actual spend is unknown.",
        "estimate_inr": estimate,
        "estimate_lines": lines,
        "estimate_note": "Estimate using the rates your brand entered: what this period would have cost with a live "
        "line."
        if lines
        else "Enter your provider's rates in Cost Analytics to see an estimate. The app never guesses prices.",
        "rates_note": (bs.rates or {}).get("note", ""),
        "per_connected_call_inr": round(estimate / answered, 2) if estimate is not None and answered else None,
        "per_delivery_saved_inr": round(estimate / delivery_saves, 2)
        if estimate is not None and delivery_saves
        else None,
        "volume": {
            "attempts": len(rows),
            "answered": answered,
            "billable_minutes": minutes,
            "delivery_saves": delivery_saves,
            "ndrs_resolved": resolved,
        },
        "daily_minutes": dict(sorted(per_day.items())),
    }
