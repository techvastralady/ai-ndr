import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

Task = Literal["asr", "tts", "nlu"]
Lang = Literal["hi", "gu", "en"]
SourceType = Literal["synthetic", "licensed_public", "recorded_with_consent", "customer_calls"]
Scope = Literal["recording", "training", "voice_cloning", "commercial_use"]


class DatasetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    task: Task
    description: str = Field(default="", max_length=2000)
    languages: list[Lang] = Field(default_factory=list)
    source_type: SourceType
    license: str = Field(max_length=60)
    license_url: str | None = Field(default=None, max_length=500)


class DatasetOut(ORMModel):
    id: uuid.UUID
    name: str
    task: str
    description: str
    languages: list[str]
    source_type: str
    license: str
    license_url: str | None
    commercial_use_allowed: bool
    status: str
    created_at: datetime


class DatasetSummary(DatasetOut):
    item_counts: dict[str, int]
    total_duration_s: float
    versions: int


class ItemOut(ORMModel):
    id: uuid.UUID
    kind: str
    original_filename: str | None
    format: str | None
    codec: str | None
    sample_rate: int | None
    channels: int | None
    duration_s: float | None
    rms_dbfs: float | None
    transcript: str | None
    transcript_normalized: str | None
    language: str | None
    code_switched: bool
    speaker_label: str | None
    label: str | None
    slots: dict[str, Any]
    split: str
    status: str
    issues: dict[str, list[str]]
    duplicate_of_id: uuid.UUID | None
    created_at: datetime


class ItemUpdate(BaseModel):
    transcript: str | None = Field(default=None, max_length=5000)
    language: Lang | None = None
    speaker_label: str | None = Field(default=None, max_length=100)
    split: Literal["train", "dev", "test"] | None = None
    label: str | None = Field(default=None, max_length=60)
    excluded: bool | None = None


class TextItemIn(BaseModel):
    text: str = Field(max_length=5000)
    language: Lang
    label: str | None = Field(default=None, max_length=60)
    slots: dict[str, Any] = Field(default_factory=dict)
    split: Literal["train", "dev", "test"] = "train"


class TextItemsIn(BaseModel):
    items: list[TextItemIn] = Field(min_length=1, max_length=5000)


class BulkReport(BaseModel):
    uploaded: int
    by_status: dict[str, int]
    rejected: list[dict[str, str]]


class ConsentIn(BaseModel):
    speaker_label: str = Field(min_length=1, max_length=100)
    scopes: list[Scope] = Field(min_length=1)
    granted_by_name: str = Field(min_length=2, max_length=200)
    evidence: str = Field(min_length=5, max_length=2000)
    granted_at: datetime
    expires_at: datetime | None = None


class ConsentOut(ORMModel):
    id: uuid.UUID
    speaker_label: str
    scopes: list[str]
    granted_by_name: str
    evidence: str
    granted_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class VersionIn(BaseModel):
    notes: str = Field(default="", max_length=2000)


class VersionOut(ORMModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    version: int
    manifest_sha256: str
    item_count: int
    total_duration_s: float
    stats: dict[str, Any]
    commercial_use_allowed: bool
    notes: str
    created_at: datetime


class GateOut(BaseModel):
    ready: bool
    usable_items: int
    problems: list[str]
    commercial_use_allowed: bool


class CatalogOut(ORMModel):
    id: uuid.UUID
    name: str
    task: str
    hf_repo: str | None
    license: str
    commercial_use: str
    languages: list[str]
    supports_gujarati: bool
    parameters: str | None
    hardware: dict[str, Any]
    streaming: bool
    fine_tuning: str | None
    verdict: str
    notes: str
    source_url: str | None


class ModelIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    task: Task
    base_model_id: uuid.UUID | None = None
    dataset_version_id: uuid.UUID | None = None
    training_config: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    checkpoint_uri: str | None = Field(default=None, max_length=500)
    checkpoint_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    hardware: dict[str, Any] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=2000)


class ModelOut(ORMModel):
    id: uuid.UUID
    name: str
    task: str
    version: int
    base_model_id: uuid.UUID | None
    dataset_version_id: uuid.UUID | None
    training_config: dict[str, Any]
    metrics: dict[str, Any]
    checkpoint_uri: str | None
    checkpoint_sha256: str | None
    hardware: dict[str, Any]
    status: str
    commercial_use_allowed: bool
    license_notes: str
    notes: str
    created_at: datetime
    promoted_at: datetime | None


class StatusIn(BaseModel):
    status: Literal["candidate", "staging", "production", "retired"]


class NotesIn(BaseModel):
    notes: str = Field(max_length=2000)


class LabSummary(BaseModel):
    datasets: int
    items_by_status: dict[str, int]
    audio_hours_by_language: dict[str, float]
    text_items_by_language: dict[str, int]
    versions: int
    models_by_status: dict[str, int]
    storage_used_mb: float
    storage_quota_mb: int
