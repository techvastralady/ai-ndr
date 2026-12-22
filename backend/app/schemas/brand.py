import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

LanguageCode = Literal["hi", "gu", "en"]


class BrandCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    timezone: str = "Asia/Kolkata"
    default_language: LanguageCode = "hi"


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    timezone: str | None = None
    default_language: LanguageCode | None = None
    status: Literal["active", "suspended"] | None = None  # super admin only


class BrandOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    status: str
    timezone: str
    default_language: str
    created_at: datetime


class OverviewMetrics(BaseModel):
    """Dashboard headline metrics. All zero until the NDR engine (Phase 3+) produces data."""

    data_available: bool
    total_ndr_orders: int = 0
    calls_attempted: int = 0
    calls_connected: int = 0
    calls_not_answered: int = 0
    successful_confirmations: int = 0
    reschedule_requests: int = 0
    refusal_cases: int = 0
    human_escalations: int = 0
    average_call_duration_seconds: float | None = None
    intent_accuracy: float | None = None
    cost_per_connected_call_inr: float | None = None
    cost_per_resolved_ndr_inr: float | None = None
    recovery_rate: float | None = None
