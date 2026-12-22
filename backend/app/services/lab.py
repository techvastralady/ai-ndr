"""AI Training Lab rules: item validation + de-duplication, consent/licence gates, immutable versions, registry."""

import csv
import io
import json
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, Conflict
from app.lab.audio import ALLOWED_EXT, analyse_audio, fingerprint_distance, sniff_format
from app.lab.catalog import CATALOG
from app.lab.storage import LocalStorage
from app.lab.text_norm import is_code_switched, normalize_transcript, script_matches_language
from app.models import CatalogModel, ConsentRecord, Dataset, DatasetItem, DatasetVersion, ModelVersion
from app.tenancy.repository import TenantRepository

LANGUAGES = ("hi", "en")  # scope: Hindi, English, Hinglish (owner decision 2026-12-22)
TASKS = ("asr", "tts", "nlu")
SOURCE_TYPES = ("synthetic", "licensed_public", "recorded_with_consent", "customer_calls")
# licence -> commercial use allowed. Anything not listed is rejected until reviewed.
LICENSES: dict[str, bool] = {
    "cc0-1.0": True,
    "cc-by-4.0": True,
    "cc-by-sa-4.0": True,
    "apache-2.0": True,
    "mit": True,
    "brand-owned": True,
    "consented-recordings": True,
    "cc-by-nc-4.0": False,
    "cc-by-nc-sa-4.0": False,
    "research-only": False,
}
USABLE = ("valid", "warning")
SPLITS = ("train", "dev", "test")
NEAR_DUP_THRESHOLD = 0.10
MODEL_STATUSES = ("candidate", "staging", "production", "retired")
TRANSITIONS: dict[str, set[str]] = {
    "candidate": {"staging", "retired"},
    "staging": {"production", "candidate", "retired"},
    "production": {"retired"},
    "retired": set(),
}


def safe_filename(name: str | None) -> str | None:
    if not name:
        return None
    base = PurePath(name.replace("\\", "/")).name
    # Keep letters, digits and combining marks (Devanagari/Gujarati vowel signs, virama); replace the rest.
    cleaned = "".join(
        ch if ch.isalnum() or unicodedata.category(ch).startswith("M") or ch in "._- " else "_" for ch in base
    )
    return cleaned[:200] or None


def _status_from(issues: dict[str, list[str]]) -> str:
    return "invalid" if issues.get("issues") else ("warning" if issues.get("warnings") else "valid")


def _check_language(language: str | None) -> None:
    if language and language not in LANGUAGES:
        raise AppError(f"language must be one of {', '.join(LANGUAGES)}")


def _apply_text(item: DatasetItem, transcript: str | None, language: str | None, task: str) -> None:
    item.transcript = transcript.strip() if transcript and transcript.strip() else None
    item.transcript_normalized = normalize_transcript(item.transcript) if item.transcript else None
    item.language = language
    item.code_switched = bool(item.transcript and is_code_switched(item.transcript))
    warnings = [w for w in (item.issues or {}).get("warnings", []) if not w.startswith(("Transcript", "Language"))]
    if task in ("asr", "tts") and not item.transcript:
        warnings.append("Transcript missing: item will be left out of versions")
    if item.transcript and language and not script_matches_language(item.transcript, language):
        warnings.append(f"Language '{language}' does not match the transcript's script")
    item.issues = {**(item.issues or {}), "warnings": warnings}


async def add_audio_item(
    session: AsyncSession,
    settings: Settings,
    storage: LocalStorage,
    dataset: Dataset,
    data: bytes,
    filename: str | None,
    *,
    transcript: str | None = None,
    language: str | None = None,
    speaker_label: str | None = None,
    split: str = "train",
    user_id: uuid.UUID | None = None,
) -> DatasetItem:
    if dataset.task == "nlu":
        raise AppError("NLU datasets hold text items, not audio")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(f"File larger than {settings.max_upload_mb} MB")
    _check_language(language)
    ext = PurePath(filename or "").suffix.lower()
    if ext not in ALLOWED_EXT or sniff_format(data[:16]) is None:
        raise AppError("Unsupported file: upload wav, mp3, flac, ogg/opus or m4a audio")
    if storage.brand_usage_bytes(dataset.brand_id) + len(data) > settings.brand_storage_quota_mb * 1024 * 1024:
        raise AppError("Brand storage quota exceeded")

    key, digest = storage.put(dataset.brand_id, "audio", data, ext)
    report = analyse_audio(
        storage.path_for(key), min_seconds=settings.lab_min_seconds, max_seconds=settings.lab_max_seconds
    )
    items = TenantRepository(session, DatasetItem, dataset.brand_id)
    item = items.add(
        DatasetItem(
            id=uuid.uuid4(),
            dataset_id=dataset.id,
            kind="audio",
            original_filename=safe_filename(filename),
            audio_key=key,
            audio_sha256=digest,
            pcm_sha256=report.pcm_sha256,
            fingerprint=report.fingerprint,
            format=report.format,
            codec=report.codec,
            sample_rate=report.sample_rate,
            channels=report.channels,
            duration_s=report.duration_s,
            rms_dbfs=report.rms_dbfs,
            clipping_ratio=report.clipping_ratio,
            silence_ratio=report.silence_ratio,
            speaker_label=(speaker_label or "").strip() or None,
            split=split if split in SPLITS else "train",
            status=report.status,
            created_by=user_id,
            issues={"issues": report.issues, "warnings": report.warnings, "notes": report.notes},
        )
    )
    _apply_text(item, transcript, language, dataset.task)
    item.status = _status_from(item.issues)

    if item.status != "invalid":
        # Exclude the new item itself: these queries autoflush it into the database first.
        not_dup = and_(DatasetItem.status != "duplicate", DatasetItem.id != item.id)
        dup = await items.first(DatasetItem.dataset_id == dataset.id, DatasetItem.audio_sha256 == digest, not_dup)
        reason = "Exact duplicate of an existing file"
        if dup is None and report.pcm_sha256:
            dup = await items.first(
                DatasetItem.dataset_id == dataset.id, DatasetItem.pcm_sha256 == report.pcm_sha256, not_dup
            )
            reason = "Same audio content as an existing file (different encoding)"
        if dup is None and report.fingerprint and report.duration_s:
            near = await items.list(
                DatasetItem.dataset_id == dataset.id,
                DatasetItem.status.in_(USABLE),
                DatasetItem.id != item.id,
                DatasetItem.duration_s.between(report.duration_s - 0.3, report.duration_s + 0.3),
                limit=500,
            )
            dup = next(
                (
                    n
                    for n in near
                    if n.fingerprint and fingerprint_distance(n.fingerprint, report.fingerprint) < NEAR_DUP_THRESHOLD
                ),
                None,
            )
            reason = "Near-duplicate of an existing recording (same audio, re-encoded or volume changed)"
        if dup is not None:
            item.status, item.duplicate_of_id = "duplicate", dup.id
            item.issues = {**item.issues, "notes": [*item.issues.get("notes", []), reason]}
    await session.flush()
    return item


def add_text_item(
    session: AsyncSession,
    dataset: Dataset,
    text: str,
    language: str,
    *,
    label: str | None = None,
    slots: dict[str, Any] | None = None,
    split: str = "train",
    user_id: uuid.UUID | None = None,
) -> DatasetItem:
    if language not in LANGUAGES:
        raise AppError(f"language must be one of {', '.join(LANGUAGES)}")
    item = TenantRepository(session, DatasetItem, dataset.brand_id).add(
        DatasetItem(
            dataset_id=dataset.id,
            kind="text",
            label=label,
            slots=slots or {},
            issues={},
            split=split if split in SPLITS else "train",
            status="valid",
            created_by=user_id,
        )
    )
    _apply_text(item, text, language, dataset.task)
    problems = []
    if not item.transcript:
        problems.append("Text is empty")
    if dataset.task == "nlu" and not label:
        problems.append("Intent label missing")
    item.issues = {**item.issues, "issues": problems}
    item.status = _status_from(item.issues)
    return item


def parse_manifest(data: bytes) -> dict[str, dict[str, str]]:
    """CSV with columns filename,transcript,language,speaker_label,split -> rows keyed by filename."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError("Manifest must be a UTF-8 CSV") from exc
    rows = list(csv.DictReader(io.StringIO(text)))
    if rows and "filename" not in rows[0]:
        raise AppError("Manifest needs a 'filename' column")
    return {(r.get("filename") or "").strip(): {k: (v or "").strip() for k, v in r.items() if k} for r in rows}


def update_item(item: DatasetItem, task: str, changes: dict[str, Any]) -> None:
    if "transcript" in changes or "language" in changes:
        lang = changes.get("language", item.language)
        _check_language(lang)
        _apply_text(item, changes.get("transcript", item.transcript), lang, task)
    for k in ("speaker_label", "label", "slots"):
        if k in changes:
            setattr(item, k, changes[k])
    if "split" in changes:
        if changes["split"] not in SPLITS:
            raise AppError("split must be train, dev or test")
        item.split = changes["split"]
    if changes.get("excluded") is True:
        item.status = "excluded"
    elif changes.get("excluded") is False and item.status == "excluded":
        item.status = "duplicate" if item.duplicate_of_id else _status_from(item.issues)
    elif item.status in (*USABLE, "invalid") and item.kind == "audio":
        item.status = _status_from(item.issues)


# --------------------------------------------------------------------------------------- versions


def _active(c: ConsentRecord, now: datetime) -> bool:
    return c.revoked_at is None and (c.expires_at is None or c.expires_at > now)


@dataclass
class Gate:
    problems: list[str] = field(default_factory=list)
    commercial: bool = True


async def check_version_gates(
    session: AsyncSession, settings: Settings, dataset: Dataset, items: list[DatasetItem]
) -> Gate:
    """Everything that must be true before a dataset version may be used for training."""
    g = Gate(commercial=dataset.commercial_use_allowed)
    if dataset.source_type == "customer_calls" and not settings.allow_customer_audio_training:
        g.problems.append("Training on customer call audio requires owner approval (see APPROVAL_REQUIRED.md)")
    if dataset.source_type == "licensed_public" and not dataset.license_url:
        g.problems.append("Licensed public data needs a licence URL")
    if dataset.license not in LICENSES:
        g.problems.append(f"Licence '{dataset.license}' is unknown; choose a listed licence")
    if not items:
        g.problems.append("No usable items (valid or warning, with transcript/label as the task requires)")
    if dataset.source_type in ("recorded_with_consent", "customer_calls"):
        now = datetime.now(UTC)
        consents = await TenantRepository(session, ConsentRecord, dataset.brand_id).list(
            ConsentRecord.dataset_id == dataset.id, limit=10000
        )
        by_speaker: dict[str, set[str]] = {}
        for c in consents:
            if _active(c, now):
                by_speaker.setdefault(c.speaker_label, set()).update(c.scopes)
        audio = [i for i in items if i.kind == "audio"]
        unlabeled = sum(1 for i in audio if not i.speaker_label)
        if unlabeled:
            g.problems.append(f"{unlabeled} recording(s) have no speaker label, so consent cannot be checked")
        needed = {"recording", "training"} | ({"voice_cloning"} if dataset.task == "tts" else set())
        for speaker in sorted({i.speaker_label for i in audio if i.speaker_label}):
            missing = needed - by_speaker.get(speaker, set())
            if missing:
                g.problems.append(f"Speaker '{speaker}' has no active consent for: {', '.join(sorted(missing))}")
            if "commercial_use" not in by_speaker.get(speaker, set()):
                g.commercial = False
    return g


def usable_items(dataset: Dataset, items: list[DatasetItem]) -> list[DatasetItem]:
    out = [i for i in items if i.status in USABLE]
    if dataset.task in ("asr", "tts"):
        out = [i for i in out if i.transcript]
    if dataset.task == "nlu":
        out = [i for i in out if i.label]
    return out


async def create_version(
    session: AsyncSession,
    settings: Settings,
    storage: LocalStorage,
    dataset: Dataset,
    *,
    notes: str = "",
    user_id: uuid.UUID | None = None,
) -> DatasetVersion:
    all_items = list(
        await TenantRepository(session, DatasetItem, dataset.brand_id).list(
            DatasetItem.dataset_id == dataset.id, order_by=DatasetItem.created_at, limit=200000
        )
    )
    items = usable_items(dataset, all_items)
    gate = await check_version_gates(session, settings, dataset, items)
    if gate.problems:
        raise AppError("Cannot create version: " + " | ".join(gate.problems))

    last = await session.scalar(select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == dataset.id))
    number = int(last or 0) + 1
    now = datetime.now(UTC)
    header = {
        "type": "header",
        "dataset_id": str(dataset.id),
        "dataset_name": dataset.name,
        "version": number,
        "task": dataset.task,
        "license": dataset.license,
        "source_type": dataset.source_type,
        "commercial_use_allowed": gate.commercial,
        "created_at": now.isoformat(),
        "item_count": len(items),
    }
    lines = [json.dumps(header, ensure_ascii=False)]
    for i in items:
        lines.append(
            json.dumps(
                {
                    "id": str(i.id),
                    "kind": i.kind,
                    "audio_sha256": i.audio_sha256,
                    "audio_key": i.audio_key,
                    "duration_s": i.duration_s,
                    "sample_rate": i.sample_rate,
                    "text": i.transcript,
                    "text_normalized": i.transcript_normalized,
                    "language": i.language,
                    "code_switched": i.code_switched,
                    "speaker": i.speaker_label,
                    "label": i.label,
                    "slots": i.slots,
                    "split": i.split,
                },
                ensure_ascii=False,
            )
        )
    key, digest = storage.put(dataset.brand_id, "manifests", ("\n".join(lines) + "\n").encode(), ".jsonl")
    stats = {
        "languages": dict(Counter(i.language or "unknown" for i in items)),
        "splits": dict(Counter(i.split for i in items)),
        "labels": dict(Counter(i.label for i in items if i.label)),
        "speakers": len({i.speaker_label for i in items if i.speaker_label}),
        "code_switched": sum(1 for i in items if i.code_switched),
        "left_out": len(all_items) - len(items),
    }
    v = TenantRepository(session, DatasetVersion, dataset.brand_id).add(
        DatasetVersion(
            dataset_id=dataset.id,
            version=number,
            manifest_key=key,
            manifest_sha256=digest,
            item_count=len(items),
            total_duration_s=round(sum(i.duration_s or 0 for i in items), 2),
            stats=stats,
            commercial_use_allowed=gate.commercial,
            notes=notes,
            created_by=user_id,
            created_at=now,
        )
    )
    await session.flush()
    return v


# --------------------------------------------------------------------------------------- registry


async def seed_catalog(session: AsyncSession) -> int:
    added = 0
    for entry in CATALOG:
        row = await session.scalar(select(CatalogModel).where(CatalogModel.name == entry["name"]))
        if row is None:
            session.add(CatalogModel(**entry))
            added += 1
        else:
            for k, v in entry.items():
                setattr(row, k, v)
    await session.flush()
    return added


async def register_model(
    session: AsyncSession,
    brand_id: uuid.UUID,
    *,
    name: str,
    task: str,
    base_model_id: uuid.UUID | None,
    dataset_version_id: uuid.UUID | None,
    training_config: dict[str, Any],
    metrics: dict[str, Any],
    checkpoint_uri: str | None,
    checkpoint_sha256: str | None,
    hardware: dict[str, Any],
    notes: str,
    user_id: uuid.UUID | None,
) -> ModelVersion:
    if task not in TASKS:
        raise AppError(f"task must be one of {', '.join(TASKS)}")
    base = await session.get(CatalogModel, base_model_id) if base_model_id else None
    if base_model_id and base is None:
        raise AppError("Unknown base model")
    if base and base.task != task:
        raise AppError(f"Base model is a {base.task} model, not {task}")
    dv = None
    if dataset_version_id:
        dv = await TenantRepository(session, DatasetVersion, brand_id).get(dataset_version_id)
        if dv is None:
            raise AppError("Unknown dataset version")  # also hides other brands' versions
    if checkpoint_uri and not checkpoint_sha256:
        raise AppError("checkpoint_sha256 is required with checkpoint_uri (proves which file was registered)")
    repo = TenantRepository(session, ModelVersion, brand_id)
    if checkpoint_uri and await repo.first(ModelVersion.checkpoint_uri == checkpoint_uri):
        raise Conflict("This checkpoint is already registered; register a new file as a new version")
    last = await session.scalar(
        select(func.max(ModelVersion.version)).where(ModelVersion.brand_id == brand_id, ModelVersion.name == name)
    )
    lic_notes: list[str] = []
    commercial = True
    if base is None:
        commercial = False
        lic_notes.append("No base model recorded: licence unknown")
    elif base.commercial_use != "yes":
        commercial = False
        lic_notes.append(f"Base model licence: {base.license} ({base.commercial_use})")
    if dv is not None and not dv.commercial_use_allowed:
        commercial = False
        lic_notes.append("Training data is not cleared for commercial use")
    mv = repo.add(
        ModelVersion(
            name=name,
            task=task,
            version=int(last or 0) + 1,
            base_model_id=base_model_id,
            dataset_version_id=dataset_version_id,
            training_config=training_config,
            metrics=metrics,
            checkpoint_uri=checkpoint_uri,
            checkpoint_sha256=checkpoint_sha256,
            hardware=hardware,
            commercial_use_allowed=commercial,
            license_notes="; ".join(lic_notes),
            notes=notes,
            created_by=user_id,
        )
    )
    await session.flush()
    return mv


async def change_model_status(session: AsyncSession, mv: ModelVersion, new: str) -> list[ModelVersion]:
    """Returns models retired as a side effect (the previous production model of the same task)."""
    if new not in MODEL_STATUSES:
        raise AppError(f"status must be one of {', '.join(MODEL_STATUSES)}")
    if new not in TRANSITIONS[mv.status]:
        raise AppError(f"Cannot move a {mv.status} model to {new}")
    retired: list[ModelVersion] = []
    if new == "production":
        if not mv.metrics:
            raise AppError("Record evaluation metrics before promoting to production")
        if not mv.commercial_use_allowed:
            raise AppError(f"Not cleared for commercial use: {mv.license_notes or 'licence review needed'}")
        for other in await TenantRepository(session, ModelVersion, mv.brand_id).list(
            ModelVersion.task == mv.task, ModelVersion.status == "production", ModelVersion.id != mv.id
        ):
            other.status = "retired"
            retired.append(other)
        mv.promoted_at = datetime.now(UTC)
    mv.status = new
    await session.flush()
    return retired
