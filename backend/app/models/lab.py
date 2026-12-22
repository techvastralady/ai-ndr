"""AI Training Lab: datasets, items, consent, immutable versions, model catalog and model registry."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin, UTCDateTime


def brand_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)


class Dataset(IdMixin, TimestampMixin, Base):
    __tablename__ = "datasets"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    name: Mapped[str] = mapped_column(String(200))
    task: Mapped[str] = mapped_column(String(10))  # asr | tts | nlu
    description: Mapped[str] = mapped_column(Text, default="")
    languages: Mapped[list[str]] = mapped_column(JSON, default=list)
    # synthetic | licensed_public | recorded_with_consent | customer_calls
    source_type: Mapped[str] = mapped_column(String(30))
    license: Mapped[str] = mapped_column(String(60))
    license_url: Mapped[str | None] = mapped_column(String(500))
    commercial_use_allowed: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | archived
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DatasetItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "dataset_items"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # audio | text
    original_filename: Mapped[str | None] = mapped_column(String(200))
    audio_key: Mapped[str | None] = mapped_column(String(300))
    audio_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    pcm_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    fingerprint: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str | None] = mapped_column(String(10))
    codec: Mapped[str | None] = mapped_column(String(30))
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    duration_s: Mapped[float | None] = mapped_column(Float)
    rms_dbfs: Mapped[float | None] = mapped_column(Float)
    clipping_ratio: Mapped[float | None] = mapped_column(Float)
    silence_ratio: Mapped[float | None] = mapped_column(Float)
    transcript: Mapped[str | None] = mapped_column(Text)
    transcript_normalized: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(10))
    code_switched: Mapped[bool] = mapped_column(Boolean, default=False)
    speaker_label: Mapped[str | None] = mapped_column(String(100))
    label: Mapped[str | None] = mapped_column(String(60))  # NLU intent
    slots: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    split: Mapped[str] = mapped_column(String(10), default="train")  # train | dev | test
    status: Mapped[str] = mapped_column(String(20))  # valid | warning | invalid | duplicate | excluded
    issues: Mapped[dict[str, list[str]]] = mapped_column(JSON, default=dict)  # issues / warnings / notes
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dataset_items.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ConsentRecord(IdMixin, TimestampMixin, Base):
    """Evidence that a speaker allowed their voice to be recorded / trained on / cloned."""

    __tablename__ = "consent_records"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    speaker_label: Mapped[str] = mapped_column(String(100))
    scopes: Mapped[list[str]] = mapped_column(JSON)  # recording | training | voice_cloning | commercial_use
    granted_by_name: Mapped[str] = mapped_column(String(200))
    evidence: Mapped[str] = mapped_column(Text)  # e.g. "Signed form #12, stored in HR drive", or a consent clip id
    granted_at: Mapped[datetime] = mapped_column(UTCDateTime())
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DatasetVersion(IdMixin, Base):
    """Immutable snapshot: the manifest (item ids, content hashes, transcripts) is stored and hashed."""

    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "version"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    manifest_key: Mapped[str] = mapped_column(String(300))
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    item_count: Mapped[int] = mapped_column(Integer)
    total_duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    commercial_use_allowed: Mapped[bool] = mapped_column(Boolean)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())


class CatalogModel(IdMixin, TimestampMixin, Base):
    """Platform-wide catalogue of open-weight base models (no brand data). Read by all, written by super admins."""

    __tablename__ = "model_catalog"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    task: Mapped[str] = mapped_column(String(10))  # asr | tts | nlu | vad
    hf_repo: Mapped[str | None] = mapped_column(String(200))
    license: Mapped[str] = mapped_column(String(120))
    commercial_use: Mapped[str] = mapped_column(String(10))  # yes | no | review
    languages: Mapped[list[str]] = mapped_column(JSON, default=list)
    supports_gujarati: Mapped[bool] = mapped_column(Boolean, default=False)
    parameters: Mapped[str | None] = mapped_column(String(40))
    hardware: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    streaming: Mapped[bool] = mapped_column(Boolean, default=False)
    fine_tuning: Mapped[str | None] = mapped_column(String(200))
    verdict: Mapped[str] = mapped_column(String(20), default="candidate")  # candidate | selected | rejected
    notes: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str | None] = mapped_column(String(500))


class ModelVersion(IdMixin, TimestampMixin, Base):
    """A brand's model version (fine-tuned or evaluated base). Immutable except status and notes."""

    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("brand_id", "name", "version"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    name: Mapped[str] = mapped_column(String(120))
    task: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer)
    base_model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_catalog.id", ondelete="RESTRICT"))
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dataset_versions.id", ondelete="RESTRICT"))
    training_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    checkpoint_uri: Mapped[str | None] = mapped_column(String(500))
    checkpoint_sha256: Mapped[str | None] = mapped_column(String(64))
    hardware: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="candidate")  # candidate|staging|production|retired
    commercial_use_allowed: Mapped[bool] = mapped_column(Boolean)
    license_notes: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    promoted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class BenchmarkRun(IdMixin, Base):
    """An imported benchmark report (from this PC or a Colab/Kaggle notebook). Immutable once imported."""

    __tablename__ = "benchmark_runs"
    __table_args__ = (UniqueConstraint("brand_id", "run_id"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    run_id: Mapped[str] = mapped_column(String(64))
    task: Mapped[str] = mapped_column(String(10))  # asr | tts
    engine: Mapped[str] = mapped_column(String(60))
    model_id: Mapped[str] = mapped_column(String(200))
    catalog_model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_catalog.id", ondelete="SET NULL"))
    is_mock: Mapped[bool] = mapped_column(Boolean)
    dataset_name: Mapped[str | None] = mapped_column(String(200))
    dataset_license: Mapped[str | None] = mapped_column(String(60))
    manifest_sha256: Mapped[str | None] = mapped_column(String(64))
    items: Mapped[int] = mapped_column(Integer, default=0)
    headline: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # wer_clean, wer_telephone, rtf, ...
    hardware: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    report: Mapped[dict[str, Any]] = mapped_column(JSON)
    report_sha256: Mapped[str] = mapped_column(String(64))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
