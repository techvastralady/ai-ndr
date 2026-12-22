"""Orders, NDR events, delivery actions, campaigns and the call queue. All tenant-owned (brand_id + RLS)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin, UTCDateTime


def brand_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)


class Customer(IdMixin, TimestampMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("brand_id", "phone"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    external_id: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(20))  # E.164
    alt_phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320))
    preferred_language: Mapped[str | None] = mapped_column(String(10))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class Order(IdMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("brand_id", "source", "external_id"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(40))  # shopify | unicommerce | csv | api | mock | courier
    external_id: Mapped[str] = mapped_column(String(100))
    order_number: Mapped[str] = mapped_column(String(100))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    payment_mode: Mapped[str] = mapped_column(String(20), default="prepaid")  # cod | prepaid
    address_line1: Mapped[str] = mapped_column(String(300), default="")
    address_line2: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str] = mapped_column(String(100), default="")
    state: Mapped[str] = mapped_column(String(100), default="")
    pincode: Mapped[str] = mapped_column(String(10), default="")
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    placed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    customer: Mapped[Customer] = relationship(lazy="joined")


class Shipment(IdMixin, TimestampMixin, Base):
    __tablename__ = "shipments"
    __table_args__ = (UniqueConstraint("brand_id", "courier", "awb"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    courier: Mapped[str] = mapped_column(String(60))
    awb: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(40), default="in_transit")


class NdrEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "ndr_events"
    __table_args__ = (
        UniqueConstraint("brand_id", "dedupe_key"),
        Index("ix_ndr_events_brand_status", "brand_id", "status"),
    )

    brand_id: Mapped[uuid.UUID] = brand_fk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shipments.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(40))
    integration_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("integration_configs.id", ondelete="SET NULL"), index=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(40))  # NdrReason
    courier_reason_code: Mapped[str | None] = mapped_column(String(60))
    reason_text: Mapped[str | None] = mapped_column(String(500))
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(20), default="new")  # NdrStatus
    resolution_intent: Mapped[str | None] = mapped_column(String(40))  # Intent
    resolution_note: Mapped[str | None] = mapped_column(String(500))
    preferred_date: Mapped[date | None] = mapped_column(Date)
    reason_code: Mapped[str | None] = mapped_column(String(4))  # agent kit N-code (N00-N16)

    order: Mapped[Order] = relationship(lazy="joined")


class DeliveryAction(IdMixin, TimestampMixin, Base):
    """Something we asked the courier/OMS to do. `confirmed` only when the adapter confirms it."""

    __tablename__ = "delivery_actions"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    ndr_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_events.id", ondelete="CASCADE"), index=True)
    action_type: Mapped[str] = mapped_column(String(30))  # ActionType
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # ActionStatus
    adapter: Mapped[str] = mapped_column(String(40))
    external_ref: Mapped[str | None] = mapped_column(String(100))
    result_message: Mapped[str | None] = mapped_column(String(500))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    requested_via: Mapped[str] = mapped_column(String(20), default="dashboard")  # dashboard | call | api
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Campaign(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # CampaignStatus
    auto_enroll: Mapped[bool] = mapped_column(Boolean, default=True)  # new NDRs join automatically
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)  # empty = all reasons
    language: Mapped[str] = mapped_column(String(10), default="hi")
    window_start: Mapped[str] = mapped_column(String(5), default="10:00")  # HH:MM, brand timezone
    window_end: Mapped[str] = mapped_column(String(5), default="19:00")
    days_of_week: Mapped[list[int]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5])  # Mon=0
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    retry_interval_minutes: Mapped[int] = mapped_column(Integer, default=120)
    max_concurrent_calls: Mapped[int] = mapped_column(Integer, default=2)
    daily_call_cap: Mapped[int] = mapped_column(Integer, default=200)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CallTask(IdMixin, TimestampMixin, Base):
    """One NDR inside one campaign: the queue item the scheduler works through."""

    __tablename__ = "call_tasks"
    __table_args__ = (
        UniqueConstraint("campaign_id", "ndr_event_id"),
        Index("ix_call_tasks_due", "status", "next_attempt_at"),
    )

    brand_id: Mapped[uuid.UUID] = brand_fk()
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    ndr_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_events.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # TaskStatus
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_call_status: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))


class CallAttempt(IdMixin, Base):
    __tablename__ = "call_attempts"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    call_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("call_tasks.id", ondelete="CASCADE"), index=True)
    ndr_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_events.id", ondelete="CASCADE"), index=True)
    attempt_number: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(40))
    provider_call_id: Mapped[str | None] = mapped_column(String(100))
    to_phone_masked: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # CallStatus
    intent: Mapped[str | None] = mapped_column(String(40))
    confidence: Mapped[float | None] = mapped_column()
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    transcript: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # Saved by the conversation agent (save_ndr_outcome). outcome = kit outcome, e.g. RESCHEDULED.
    outcome: Mapped[str | None] = mapped_column(String(40))
    actual_reason_code: Mapped[str | None] = mapped_column(String(4))
    fake_attempt: Mapped[bool] = mapped_column(Boolean, default=False)
    emotion: Mapped[str | None] = mapped_column(String(20))
    reattempt_date: Mapped[date | None] = mapped_column(Date)
    time_preference: Mapped[str | None] = mapped_column(String(20))
    receiver_name: Mapped[str | None] = mapped_column(String(100))
    summary: Mapped[str | None] = mapped_column(String(300))
    last_attempt_request: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class OptOut(IdMixin, TimestampMixin, Base):
    __tablename__ = "opt_outs"
    __table_args__ = (UniqueConstraint("brand_id", "phone"),)

    brand_id: Mapped[uuid.UUID] = brand_fk()
    phone: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(30), default="dashboard")  # dashboard | call | api


class IntegrationConfig(IdMixin, TimestampMixin, Base):
    __tablename__ = "integration_configs"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    provider: Mapped[str] = mapped_column(String(40))  # mock | generic_rest | shopify | unicommerce | courier
    name: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    mode: Mapped[str] = mapped_column(String(10), default="mock")  # mock | live (live needs approval)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # non-secret config
    credentials_encrypted: Mapped[str | None] = mapped_column(Text)  # Fernet, never returned by the API
    inbound_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    last_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class WebhookEndpoint(IdMixin, TimestampMixin, Base):
    """Outbound: we notify the brand's systems about NDR outcomes."""

    __tablename__ = "webhook_endpoints"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    url: Mapped[str] = mapped_column(String(500))
    events: Mapped[list[str]] = mapped_column(JSON, default=list)
    secret_encrypted: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class WebhookDelivery(IdMixin, Base):
    __tablename__ = "webhook_deliveries"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    endpoint_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | delivered | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(300))
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())


class ImportJob(IdMixin, Base):
    __tablename__ = "import_jobs"

    brand_id: Mapped[uuid.UUID] = brand_fk()
    source: Mapped[str] = mapped_column(String(40))  # csv | sync:<integration>
    filename: Mapped[str | None] = mapped_column(String(200))
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
