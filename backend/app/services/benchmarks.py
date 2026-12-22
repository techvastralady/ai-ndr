"""Import benchmark reports, extract headline numbers, and turn a run into a registry entry."""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict
from app.models import BenchmarkRun, CatalogModel, ModelVersion
from app.services import lab as lab_svc
from app.tenancy.repository import TenantRepository

MAX_REPORT_BYTES = 2 * 1024 * 1024
# Engines whose model ids map onto a different catalogue repo (same weights, converted format).
ALIASES = {
    "Systran/faster-whisper-small": "openai/whisper-small",
    "Systran/faster-whisper-large-v3-turbo": "openai/whisper-large-v3-turbo",
    "deepdml/faster-whisper-large-v3-turbo-ct2": "openai/whisper-large-v3-turbo",
    "small": "openai/whisper-small",
}


class EngineInfo(BaseModel):
    engine: str
    model_id: str = ""
    device: str | None = None


class ReportIn(BaseModel):
    report_version: Literal[1]
    run_id: str = Field(min_length=8, max_length=64)
    task: Literal["asr", "tts"]
    is_mock: bool
    engine: EngineInfo
    dataset: dict[str, Any] = Field(default_factory=dict)
    hardware: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    duration_s: float
    model_load_s: float | None = None
    peak_ram_mb: float | None = None
    conditions: dict[str, Any] | None = None  # asr
    languages: dict[str, Any] | None = None  # tts


def headline(r: ReportIn) -> dict[str, Any]:
    h: dict[str, Any] = {"peak_ram_mb": r.peak_ram_mb, "device": r.engine.device}
    if r.task == "asr":
        for cond, body in (r.conditions or {}).items():
            groups = body.get("groups", {})
            overall = groups.get("overall", {})
            h[f"wer_{cond}"] = overall.get("wer", {}).get("rate")
            h[f"cer_{cond}"] = overall.get("cer", {}).get("rate")
            h[f"rtf_{cond}"] = body.get("latency", {}).get("rtf")
            h[f"p95_latency_s_{cond}"] = body.get("latency", {}).get("p95_s")
            for g, gb in groups.items():
                if g.startswith("lang:"):
                    h[f"wer_{g[5:]}_{cond}"] = gb.get("wer", {}).get("rate")
                if g == "code_switched":
                    h[f"wer_code_switched_{cond}"] = gb.get("wer", {}).get("rate")
            h["failures"] = h.get("failures", 0) + int(body.get("failures", 0))
    else:
        for lang, body in (r.languages or {}).items():
            h[f"rtf_{lang}"] = body.get("latency", {}).get("rtf")
            h[f"p95_latency_s_{lang}"] = body.get("latency", {}).get("p95_s")
            h[f"ttfa_p50_s_{lang}"] = body.get("time_to_first_audio_p50_s")
            h[f"intelligibility_cer_{lang}"] = body.get("intelligibility_cer_clean")
            h[f"intelligibility_cer_phone_{lang}"] = body.get("intelligibility_cer_telephone")
    return {k: v for k, v in h.items() if v is not None}


def parse_report(raw: dict[str, Any]) -> ReportIn:
    if len(json.dumps(raw)) > MAX_REPORT_BYTES:
        raise AppError("Report too large (max 2 MB). Upload the summary JSON, not the details file.")
    try:
        return ReportIn.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise AppError(f"Not a valid benchmark report: {'.'.join(map(str, first['loc']))}: {first['msg']}") from exc


async def import_report(
    session: AsyncSession,
    brand_id: uuid.UUID,
    raw: dict[str, Any],
    *,
    catalog_model_id: uuid.UUID | None,
    notes: str,
    user_id: uuid.UUID | None,
) -> BenchmarkRun:
    r = parse_report(raw)
    repo = TenantRepository(session, BenchmarkRun, brand_id)
    if await repo.first(BenchmarkRun.run_id == r.run_id):
        raise Conflict("This report was already imported")
    cat = await session.get(CatalogModel, catalog_model_id) if catalog_model_id else None
    if catalog_model_id and cat is None:
        raise AppError("Unknown catalogue model")
    if cat is None and r.engine.model_id:
        repo_id = ALIASES.get(r.engine.model_id, r.engine.model_id)
        cat = await session.scalar(select(CatalogModel).where(CatalogModel.hf_repo == repo_id))
    if cat is not None and cat.task != r.task:
        raise AppError(f"Catalogue model is a {cat.task} model, this report is {r.task}")
    run = repo.add(
        BenchmarkRun(
            run_id=r.run_id,
            task=r.task,
            engine=r.engine.engine,
            model_id=r.engine.model_id or r.engine.engine,
            catalog_model_id=cat.id if cat else None,
            is_mock=r.is_mock,
            dataset_name=r.dataset.get("dataset_name"),
            dataset_license=r.dataset.get("license"),
            manifest_sha256=r.dataset.get("manifest_sha256"),
            items=int(r.dataset.get("item_count") or _items(r)),
            headline=headline(r),
            hardware=r.hardware,
            report=raw,
            report_sha256=hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest(),
            notes=notes,
            created_by=user_id,
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return run


def _items(r: ReportIn) -> int:
    if r.conditions:
        return max((int(b.get("n", 0)) for b in r.conditions.values()), default=0)
    return sum(int(b.get("n", 0)) for b in (r.languages or {}).values())


async def register_from_run(
    session: AsyncSession, run: BenchmarkRun, name: str, user_id: uuid.UUID | None
) -> ModelVersion:
    if run.is_mock:
        raise AppError("Mock (test) runs cannot be registered as models")
    if run.catalog_model_id is None:
        raise AppError("This run is not linked to a catalogue model; re-import it with catalog_model_id")
    return await lab_svc.register_model(
        session,
        run.brand_id,
        name=name,
        task=run.task,
        base_model_id=run.catalog_model_id,
        dataset_version_id=None,
        training_config={"fine_tuned": False, "engine": run.engine, "model_id": run.model_id},
        metrics={
            **run.headline,
            "benchmark_run_id": run.run_id,
            "eval_dataset": run.dataset_name,
            "eval_manifest_sha256": run.manifest_sha256,
            "eval_items": run.items,
        },
        checkpoint_uri=None,
        checkpoint_sha256=None,
        hardware=run.hardware,
        notes=f"Base model evaluated without fine-tuning (benchmark {run.run_id[:8]})",
        user_id=user_id,
    )
