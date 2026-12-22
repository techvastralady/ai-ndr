"""Per-brand settings for the conversation agent: script values, voice, languages and cost rates."""

import uuid
from typing import Any

from sqlalchemy import JSON, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class BrandSettings(IdMixin, TimestampMixin, Base):
    __tablename__ = "brand_settings"

    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), unique=True, index=True)
    # Overrides of the owner's kit settings (agent_name, support_number, refund_policy...). Missing = kit default.
    agent: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # {"engine": "mock", "voice_name": "", "rate": 0}
    voice: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # {"enabled": ["hi", "en"]}; the default language stays on brands.default_language
    languages: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Brand-entered provider prices used for estimates only, in INR. Never filled in by the app.
    rates: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
