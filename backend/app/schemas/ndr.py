import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.models.enums import ActionType, NdrReason
from app.schemas.common import ORMModel


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    phone: str  # masked unless the caller may contact customers
    preferred_language: str | None
    is_synthetic: bool


class OrderOut(BaseModel):
    id: uuid.UUID
    source: str
    external_id: str
    order_number: str
    amount: Decimal
    currency: str
    payment_mode: str
    city: str
    state: str
    pincode: str
    customer: CustomerOut
    created_at: datetime


class OrderDetail(OrderOut):
    address_line1: str
    address_line2: str | None
    items: list[dict[str, Any]]
    placed_at: datetime | None


class NdrOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    order_number: str
    customer_name: str
    customer_phone: str
    city: str
    payment_mode: str
    amount: Decimal
    source: str
    reason: str
    reason_text: str | None
    attempt_number: int
    occurred_at: datetime
    status: str
    resolution_intent: str | None
    resolution_note: str | None
    preferred_date: date | None


class DeliveryActionOut(ORMModel):
    id: uuid.UUID
    action_type: str
    status: str
    adapter: str
    external_ref: str | None
    result_message: str | None
    requested_via: str
    payload: dict[str, Any]
    created_at: datetime
    confirmed_at: datetime | None


class CallAttemptOut(ORMModel):
    id: uuid.UUID
    attempt_number: int
    provider: str
    status: str
    intent: str | None
    confidence: float | None
    duration_seconds: int
    to_phone_masked: str
    transcript: list[dict[str, Any]]
    started_at: datetime


class NdrDetail(NdrOut):
    actions: list[DeliveryActionOut]
    calls: list[CallAttemptOut]


class AddressIn(BaseModel):
    line1: str = Field(min_length=3, max_length=300)
    line2: str | None = Field(default=None, max_length=300)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    pincode: str = Field(pattern=r"^\d{6}$")


class ActionCreate(BaseModel):
    action_type: ActionType
    preferred_date: date | None = None
    new_address: AddressIn | None = None
    new_phone: str | None = None
    note: str | None = Field(default=None, max_length=300)


class ImportReport(BaseModel):
    import_id: uuid.UUID
    total_rows: int
    created: int
    duplicates: int
    error_count: int
    enrolled: int
    errors: list[dict[str, Any]]
    format: str = "ndr_template"  # ndr_template | delhivery_report
    skipped: dict[str, int] = {}  # rows not imported on purpose, by reason
    matched: dict[str, int] = {}  # delhivery_report: how rows found the customer's phone


class CampaignBase(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    auto_enroll: bool = True
    reasons: list[NdrReason] = Field(default_factory=list)
    language: Literal["hi", "en"] = "hi"
    window_start: str = Field(default="10:00", pattern=r"^\d{2}:\d{2}$")
    window_end: str = Field(default="19:00", pattern=r"^\d{2}:\d{2}$")
    days_of_week: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5])
    max_attempts: int = Field(default=3, ge=1, le=6)
    retry_interval_minutes: int = Field(default=120, ge=15, le=1440)
    max_concurrent_calls: int = Field(default=2, ge=1, le=50)
    daily_call_cap: int = Field(default=200, ge=1, le=5000)

    @field_validator("days_of_week")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("days_of_week must be 0 (Mon) to 6 (Sun)")
        return sorted(set(v))


class CampaignCreate(CampaignBase):
    pass


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    auto_enroll: bool | None = None
    window_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    window_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    max_attempts: int | None = Field(default=None, ge=1, le=6)
    retry_interval_minutes: int | None = Field(default=None, ge=15, le=1440)
    max_concurrent_calls: int | None = Field(default=None, ge=1, le=50)
    daily_call_cap: int | None = Field(default=None, ge=1, le=5000)


class CampaignOut(CampaignBase, ORMModel):
    id: uuid.UUID
    status: str
    created_at: datetime
    reasons: list[NdrReason]


class CampaignStats(BaseModel):
    pending: int = 0
    in_progress: int = 0
    completed: int = 0
    exhausted: int = 0
    cancelled: int = 0
    skipped: int = 0
    calls_today: int = 0


class CampaignWithStats(CampaignOut):
    stats: CampaignStats


class TaskOut(BaseModel):
    id: uuid.UUID
    ndr_event_id: uuid.UUID
    order_number: str
    customer_name: str
    status: str
    attempt_count: int
    next_attempt_at: datetime | None
    last_call_status: str | None
    note: str | None


class TickOut(BaseModel):
    reason: str
    claimed: int
    answered: int
    retry_scheduled: int
    exhausted: int
    skipped: int


class OptOutIn(BaseModel):
    phone: str
    reason: str | None = Field(default=None, max_length=200)


class OptOutOut(BaseModel):
    id: uuid.UUID
    phone: str
    reason: str | None
    source: str
    created_at: datetime


class IntegrationCreate(BaseModel):
    provider: Literal["mock", "generic_rest", "courier", "shopify", "unicommerce"]
    name: str = Field(min_length=2, max_length=100)
    settings: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, str] = Field(default_factory=dict)  # write-only


class IntegrationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    enabled: bool | None = None
    mode: Literal["mock", "live"] | None = None
    settings: dict[str, Any] | None = None
    credentials: dict[str, str] | None = None  # replaces stored credentials


class IntegrationOut(BaseModel):
    id: uuid.UUID
    provider: str
    name: str
    enabled: bool
    mode: str
    settings: dict[str, Any]
    has_credentials: bool
    inbound_webhook_url: str
    last_sync_at: datetime | None
    created_at: datetime


class IntegrationCreated(IntegrationOut):
    inbound_secret: str = Field(description="Shown once. Used to sign inbound webhooks (X-NDR-Signature).")


class SyncOut(BaseModel):
    fetched: int
    created: int
    duplicates: int
    enrolled: int


class WebhookEndpointCreate(BaseModel):
    url: HttpUrl
    events: list[str] = Field(default_factory=list)


class WebhookEndpointOut(BaseModel):
    id: uuid.UUID
    url: str
    events: list[str]
    enabled: bool
    created_at: datetime


class WebhookEndpointCreated(WebhookEndpointOut):
    secret: str


class WebhookDeliveryOut(ORMModel):
    id: uuid.UUID
    endpoint_id: uuid.UUID
    event: str
    status: str
    attempts: int
    last_status_code: int | None
    last_error: str | None
    created_at: datetime
