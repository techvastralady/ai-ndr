"""AI Training Lab API: datasets, items, consent, versions, model catalogue and registry."""

import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import func, select

from app.api.deps import BrandContext, CurrentUser, SessionDep, SettingsDep, SuperAdmin, brand_access, client_ip
from app.core.errors import AppError, Conflict, NotFound
from app.core.rbac import Permission
from app.lab.storage import LocalStorage
from app.lab.synthetic_conversations import generate as generate_synthetic
from app.models import CatalogModel, ConsentRecord, Dataset, DatasetItem, DatasetVersion, ModelVersion
from app.schemas.lab import (
    BulkReport,
    CatalogOut,
    ConsentIn,
    ConsentOut,
    DatasetCreate,
    DatasetOut,
    DatasetSummary,
    GateOut,
    ItemOut,
    ItemUpdate,
    LabSummary,
    ModelIn,
    ModelOut,
    NotesIn,
    StatusIn,
    TextItemsIn,
    VersionIn,
    VersionOut,
)
from app.services import audit
from app.services import lab as svc
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}", tags=["ai lab"])
catalog_router = APIRouter(prefix="/model-catalog", tags=["ai lab"])
Lab = Annotated[BrandContext, Depends(brand_access(Permission.AI_LAB_MANAGE))]
MEDIA = {"wav": "audio/wav", "mp3": "audio/mpeg", "flac": "audio/flac", "ogg": "audio/ogg", "m4a": "audio/mp4"}


def storage(request: Request) -> LocalStorage:
    s: LocalStorage = request.app.state.storage
    return s


StorageDep = Annotated[LocalStorage, Depends(storage)]


async def _dataset(session: SessionDep, ctx: BrandContext, dataset_id: uuid.UUID) -> Dataset:
    return await TenantRepository(session, Dataset, ctx.brand_id).get_or_404(dataset_id)


def _writable(d: Dataset) -> None:
    if d.status != "active":
        raise Conflict("Dataset is archived")


# ------------------------------------------------------------------------------------------ datasets


@router.get("/lab/summary", response_model=LabSummary)
async def lab_summary(ctx: Lab, session: SessionDep, settings: SettingsDep, store: StorageDep) -> LabSummary:
    b = ctx.brand_id
    items = list(await TenantRepository(session, DatasetItem, b).list(limit=1_000_000))
    hours: dict[str, float] = {}
    texts: Counter[str] = Counter()
    for i in items:
        if i.status in svc.USABLE:
            if i.kind == "audio":
                key = i.language or "unknown"
                hours[key] = hours.get(key, 0.0) + (i.duration_s or 0) / 3600
            else:
                texts[i.language or "unknown"] += 1
    models = (
        await session.execute(
            select(ModelVersion.status, func.count()).where(ModelVersion.brand_id == b).group_by(ModelVersion.status)
        )
    ).all()
    return LabSummary(
        datasets=await TenantRepository(session, Dataset, b).count(),
        items_by_status=dict(Counter(i.status for i in items)),
        audio_hours_by_language={k: round(v, 3) for k, v in hours.items()},
        text_items_by_language=dict(texts),
        versions=await TenantRepository(session, DatasetVersion, b).count(),
        models_by_status={s: n for s, n in models},
        storage_used_mb=round(store.brand_usage_bytes(b) / 1024 / 1024, 2),
        storage_quota_mb=settings.brand_storage_quota_mb,
    )


@router.get("/datasets", response_model=list[DatasetSummary])
async def list_datasets(ctx: Lab, session: SessionDep, task: str | None = None) -> list[DatasetSummary]:
    repo = TenantRepository(session, Dataset, ctx.brand_id)
    rows = await repo.list(*([Dataset.task == task] if task else []), order_by=Dataset.created_at.desc())
    out = []
    for d in rows:
        counts = dict(
            (
                await session.execute(
                    select(DatasetItem.status, func.count())
                    .where(DatasetItem.dataset_id == d.id)
                    .group_by(DatasetItem.status)
                )
            ).all()
        )
        dur = await session.scalar(
            select(func.sum(DatasetItem.duration_s)).where(
                DatasetItem.dataset_id == d.id, DatasetItem.status.in_(svc.USABLE)
            )
        )
        versions = await session.scalar(
            select(func.count()).select_from(DatasetVersion).where(DatasetVersion.dataset_id == d.id)
        )
        out.append(
            DatasetSummary(
                **DatasetOut.model_validate(d).model_dump(),
                item_counts=counts,
                total_duration_s=round(float(dur or 0), 2),
                versions=int(versions or 0),
            )
        )
    return out


@router.post("/datasets", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def create_dataset(body: DatasetCreate, request: Request, ctx: Lab, session: SessionDep) -> Dataset:
    if body.license not in svc.LICENSES:
        raise AppError(f"license must be one of: {', '.join(svc.LICENSES)}")
    if body.source_type == "customer_calls":
        # Allowed to exist (for consent bookkeeping) but never usable for training without owner approval.
        pass
    d = TenantRepository(session, Dataset, ctx.brand_id).add(
        Dataset(**body.model_dump(), commercial_use_allowed=svc.LICENSES[body.license], created_by=ctx.user.id)
    )
    await session.flush()
    audit.record(
        session,
        "lab.dataset_created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="dataset",
        resource_id=d.id,
        ip=client_ip(request),
        details={"task": d.task, "source_type": d.source_type, "license": d.license},
    )
    await session.commit()
    return d


@router.post("/datasets/{dataset_id}/archive", response_model=DatasetOut)
async def archive_dataset(dataset_id: uuid.UUID, request: Request, ctx: Lab, session: SessionDep) -> Dataset:
    d = await _dataset(session, ctx, dataset_id)
    d.status = "archived"
    audit.record(
        session,
        "lab.dataset_archived",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="dataset",
        resource_id=d.id,
        ip=client_ip(request),
    )
    await session.commit()
    return d


# ------------------------------------------------------------------------------------------ items


@router.get("/datasets/{dataset_id}/items", response_model=list[ItemOut])
async def list_items(
    dataset_id: uuid.UUID,
    ctx: Lab,
    session: SessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DatasetItem]:
    await _dataset(session, ctx, dataset_id)
    where = [DatasetItem.dataset_id == dataset_id] + ([DatasetItem.status == status_filter] if status_filter else [])
    return list(
        await TenantRepository(session, DatasetItem, ctx.brand_id).list(
            *where, order_by=DatasetItem.created_at.desc(), limit=limit, offset=offset
        )
    )


@router.post("/datasets/{dataset_id}/items/audio", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
async def upload_audio(
    dataset_id: uuid.UUID,
    ctx: Lab,
    session: SessionDep,
    settings: SettingsDep,
    store: StorageDep,
    file: Annotated[UploadFile, File()],
    transcript: Annotated[str | None, Form()] = None,
    language: Annotated[str | None, Form()] = None,
    speaker_label: Annotated[str | None, Form()] = None,
    split: Annotated[str, Form()] = "train",
) -> DatasetItem:
    d = await _dataset(session, ctx, dataset_id)
    _writable(d)
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    item = await svc.add_audio_item(
        session,
        settings,
        store,
        d,
        data,
        file.filename,
        transcript=transcript,
        language=language or None,
        speaker_label=speaker_label,
        split=split,
        user_id=ctx.user.id,
    )
    await session.commit()
    return item


@router.post("/datasets/{dataset_id}/items/bulk", response_model=BulkReport, status_code=status.HTTP_201_CREATED)
async def upload_bulk(
    dataset_id: uuid.UUID,
    request: Request,
    ctx: Lab,
    session: SessionDep,
    settings: SettingsDep,
    store: StorageDep,
    files: Annotated[list[UploadFile], File()],
    manifest: Annotated[UploadFile | None, File()] = None,
) -> BulkReport:
    """Many audio files at once, optionally with a CSV manifest (filename,transcript,language,speaker_label,split)."""
    d = await _dataset(session, ctx, dataset_id)
    _writable(d)
    if len(files) > 200:
        raise AppError("At most 200 files per upload")
    rows = svc.parse_manifest(await manifest.read(2 * 1024 * 1024)) if manifest else {}
    statuses: Counter[str] = Counter()
    rejected = []
    for f in files:
        meta = rows.get(f.filename or "", {})
        try:
            item = await svc.add_audio_item(
                session,
                settings,
                store,
                d,
                await f.read(settings.max_upload_mb * 1024 * 1024 + 1),
                f.filename,
                transcript=meta.get("transcript"),
                language=meta.get("language") or None,
                speaker_label=meta.get("speaker_label"),
                split=meta.get("split") or "train",
                user_id=ctx.user.id,
            )
            statuses[item.status] += 1
        except AppError as exc:
            rejected.append({"filename": svc.safe_filename(f.filename) or "", "error": exc.message})
    audit.record(
        session,
        "lab.items_uploaded",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="dataset",
        resource_id=d.id,
        ip=client_ip(request),
        details={"uploaded": sum(statuses.values()), "rejected": len(rejected)},
    )
    await session.commit()
    return BulkReport(uploaded=sum(statuses.values()), by_status=dict(statuses), rejected=rejected)


@router.post("/datasets/{dataset_id}/items/text", response_model=BulkReport, status_code=status.HTTP_201_CREATED)
async def add_text(dataset_id: uuid.UUID, body: TextItemsIn, ctx: Lab, session: SessionDep) -> BulkReport:
    d = await _dataset(session, ctx, dataset_id)
    _writable(d)
    statuses: Counter[str] = Counter()
    for t in body.items:
        item = svc.add_text_item(
            session, d, t.text, t.language, label=t.label, slots=t.slots, split=t.split, user_id=ctx.user.id
        )
        statuses[item.status] += 1
    await session.commit()
    return BulkReport(uploaded=len(body.items), by_status=dict(statuses), rejected=[])


@router.patch("/datasets/{dataset_id}/items/{item_id}", response_model=ItemOut)
async def update_item(
    dataset_id: uuid.UUID, item_id: uuid.UUID, body: ItemUpdate, ctx: Lab, session: SessionDep
) -> DatasetItem:
    d = await _dataset(session, ctx, dataset_id)
    _writable(d)
    item = await TenantRepository(session, DatasetItem, ctx.brand_id).get_or_404(item_id)
    if item.dataset_id != d.id:
        raise NotFound("Item not found")
    svc.update_item(item, d.task, body.model_dump(exclude_unset=True))
    await session.commit()
    return item


@router.get("/datasets/{dataset_id}/items/{item_id}/audio")
async def item_audio(
    dataset_id: uuid.UUID, item_id: uuid.UUID, ctx: Lab, session: SessionDep, store: StorageDep
) -> FileResponse:
    item = await TenantRepository(session, DatasetItem, ctx.brand_id).get_or_404(item_id)
    if item.dataset_id != dataset_id or not item.audio_key:
        raise NotFound("Audio not found")
    return FileResponse(
        store.path_for(item.audio_key), media_type=MEDIA.get(item.format or "", "application/octet-stream")
    )


# ------------------------------------------------------------------------------------------ consent


@router.get("/datasets/{dataset_id}/consents", response_model=list[ConsentOut])
async def list_consents(dataset_id: uuid.UUID, ctx: Lab, session: SessionDep) -> list[ConsentRecord]:
    await _dataset(session, ctx, dataset_id)
    return list(
        await TenantRepository(session, ConsentRecord, ctx.brand_id).list(
            ConsentRecord.dataset_id == dataset_id, order_by=ConsentRecord.created_at.desc()
        )
    )


@router.post("/datasets/{dataset_id}/consents", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
async def add_consent(
    dataset_id: uuid.UUID, body: ConsentIn, request: Request, ctx: Lab, session: SessionDep
) -> ConsentRecord:
    d = await _dataset(session, ctx, dataset_id)
    if body.expires_at and body.expires_at <= body.granted_at:
        raise AppError("expires_at must be after granted_at")
    c = TenantRepository(session, ConsentRecord, ctx.brand_id).add(
        ConsentRecord(dataset_id=d.id, **body.model_dump(), recorded_by=ctx.user.id)
    )
    await session.flush()
    audit.record(
        session,
        "lab.consent_recorded",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="consent",
        resource_id=c.id,
        ip=client_ip(request),
        details={"speaker": c.speaker_label, "scopes": c.scopes},
    )
    await session.commit()
    return c


@router.post("/datasets/{dataset_id}/consents/{consent_id}/revoke", response_model=ConsentOut)
async def revoke_consent(
    dataset_id: uuid.UUID, consent_id: uuid.UUID, request: Request, ctx: Lab, session: SessionDep
) -> ConsentRecord:
    c = await TenantRepository(session, ConsentRecord, ctx.brand_id).get_or_404(consent_id)
    if c.dataset_id != dataset_id:
        raise NotFound("Consent not found")
    if c.revoked_at is None:
        c.revoked_at = datetime.now(UTC)
        audit.record(
            session,
            "lab.consent_revoked",
            brand_id=ctx.brand_id,
            actor_user_id=ctx.user.id,
            resource_type="consent",
            resource_id=c.id,
            ip=client_ip(request),
            details={"speaker": c.speaker_label},
        )
        await session.commit()
    return c


# ------------------------------------------------------------------------------------------ versions


@router.get("/datasets/{dataset_id}/readiness", response_model=GateOut)
async def readiness(dataset_id: uuid.UUID, ctx: Lab, session: SessionDep, settings: SettingsDep) -> GateOut:
    d = await _dataset(session, ctx, dataset_id)
    items = svc.usable_items(
        d,
        list(
            await TenantRepository(session, DatasetItem, ctx.brand_id).list(
                DatasetItem.dataset_id == d.id, limit=200000
            )
        ),
    )
    g = await svc.check_version_gates(session, settings, d, items)
    return GateOut(
        ready=not g.problems, usable_items=len(items), problems=g.problems, commercial_use_allowed=g.commercial
    )


@router.get("/datasets/{dataset_id}/versions", response_model=list[VersionOut])
async def list_versions(dataset_id: uuid.UUID, ctx: Lab, session: SessionDep) -> list[DatasetVersion]:
    await _dataset(session, ctx, dataset_id)
    return list(
        await TenantRepository(session, DatasetVersion, ctx.brand_id).list(
            DatasetVersion.dataset_id == dataset_id, order_by=DatasetVersion.version.desc()
        )
    )


@router.post("/datasets/{dataset_id}/versions", response_model=VersionOut, status_code=status.HTTP_201_CREATED)
async def create_version(
    dataset_id: uuid.UUID,
    body: VersionIn,
    request: Request,
    ctx: Lab,
    session: SessionDep,
    settings: SettingsDep,
    store: StorageDep,
) -> DatasetVersion:
    d = await _dataset(session, ctx, dataset_id)
    v = await svc.create_version(session, settings, store, d, notes=body.notes, user_id=ctx.user.id)
    audit.record(
        session,
        "lab.version_created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="dataset_version",
        resource_id=v.id,
        ip=client_ip(request),
        details={"dataset": d.name, "version": v.version, "items": v.item_count, "sha256": v.manifest_sha256},
    )
    await session.commit()
    return v


@router.get("/datasets/{dataset_id}/versions/{version_id}/manifest", response_class=PlainTextResponse)
async def version_manifest(
    dataset_id: uuid.UUID, version_id: uuid.UUID, ctx: Lab, session: SessionDep, store: StorageDep
) -> PlainTextResponse:
    v = await TenantRepository(session, DatasetVersion, ctx.brand_id).get_or_404(version_id)
    if v.dataset_id != dataset_id:
        raise NotFound("Version not found")
    return PlainTextResponse(
        store.read(v.manifest_key).decode(),
        media_type="application/x-ndjson",
        headers={
            "X-Manifest-SHA256": v.manifest_sha256,
            "Content-Disposition": f'attachment; filename="dataset-v{v.version}.jsonl"',
        },
    )


@router.post("/datasets/synthetic-nlu", response_model=VersionOut, status_code=status.HTTP_201_CREATED)
async def create_synthetic_nlu(
    request: Request, ctx: Lab, session: SessionDep, settings: SettingsDep, store: StorageDep
) -> DatasetVersion:
    """Creates the AI-written NDR intent dataset (Hindi, English, Hinglish) as a dataset with version 1."""
    d = TenantRepository(session, Dataset, ctx.brand_id).add(
        Dataset(
            name=f"Synthetic NDR intents ({datetime.now(UTC):%Y-%m-%d %H:%M})",
            task="nlu",
            description="AI-written labelled customer replies (Hindi, English, Hinglish / code-switched). "
            "Needs native-speaker review before it is trusted.",
            languages=["hi", "en"],
            source_type="synthetic",
            license="brand-owned",
            commercial_use_allowed=True,
            created_by=ctx.user.id,
        )
    )
    await session.flush()
    for r in generate_synthetic():
        svc.add_text_item(
            session,
            d,
            r["text"],
            r["language"],
            label=r["intent"],
            slots={**r["slots"], "style": r["style"], "difficulty": r["difficulty"]},
            split=r["split"],
            user_id=ctx.user.id,
        )
    await session.flush()
    v = await svc.create_version(session, settings, store, d, notes="Generated synthetic set v1", user_id=ctx.user.id)
    audit.record(
        session,
        "lab.synthetic_dataset_created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="dataset",
        resource_id=d.id,
        ip=client_ip(request),
        details={"items": v.item_count},
    )
    await session.commit()
    return v


# ------------------------------------------------------------------------------------------ catalogue & registry


@catalog_router.get("", response_model=list[CatalogOut])
async def list_catalog(user: CurrentUser, session: SessionDep, task: str | None = None) -> list[CatalogModel]:
    q = select(CatalogModel).order_by(CatalogModel.task, CatalogModel.verdict.desc(), CatalogModel.name)
    if task:
        q = q.where(CatalogModel.task == task)
    return list((await session.execute(q)).scalars().all())


@catalog_router.post("/seed", status_code=status.HTTP_200_OK)
async def seed_catalog(user: SuperAdmin, session: SessionDep) -> dict[str, int]:
    added = await svc.seed_catalog(session)
    await session.commit()
    return {"added": added}


@router.get("/models", response_model=list[ModelOut])
async def list_models(ctx: Lab, session: SessionDep, task: str | None = None) -> list[ModelVersion]:
    return list(
        await TenantRepository(session, ModelVersion, ctx.brand_id).list(
            *([ModelVersion.task == task] if task else []), order_by=ModelVersion.created_at.desc()
        )
    )


@router.post("/models", response_model=ModelOut, status_code=status.HTTP_201_CREATED)
async def register_model(body: ModelIn, request: Request, ctx: Lab, session: SessionDep) -> ModelVersion:
    mv = await svc.register_model(session, ctx.brand_id, **body.model_dump(), user_id=ctx.user.id)
    audit.record(
        session,
        "lab.model_registered",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="model_version",
        resource_id=mv.id,
        ip=client_ip(request),
        details={"name": mv.name, "version": mv.version, "commercial": mv.commercial_use_allowed},
    )
    await session.commit()
    return mv


@router.post("/models/{model_id}/status", response_model=ModelOut)
async def model_status(
    model_id: uuid.UUID, body: StatusIn, request: Request, ctx: Lab, session: SessionDep
) -> ModelVersion:
    mv = await TenantRepository(session, ModelVersion, ctx.brand_id).get_or_404(model_id)
    old = mv.status
    retired = await svc.change_model_status(session, mv, body.status)
    audit.record(
        session,
        "lab.model_status_changed",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="model_version",
        resource_id=mv.id,
        ip=client_ip(request),
        details={"from": old, "to": mv.status, "retired": [str(r.id) for r in retired]},
    )
    await session.commit()
    return mv


@router.patch("/models/{model_id}", response_model=ModelOut)
async def model_notes(model_id: uuid.UUID, body: NotesIn, ctx: Lab, session: SessionDep) -> ModelVersion:
    """Only notes are editable: everything else about a registered version is immutable."""
    mv = await TenantRepository(session, ModelVersion, ctx.brand_id).get_or_404(model_id)
    mv.notes = body.notes
    await session.commit()
    return mv


__all__ = ["catalog_router", "router", "Response"]
