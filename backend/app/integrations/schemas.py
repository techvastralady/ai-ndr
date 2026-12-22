"""Common internal order/NDR schema. Every adapter converts its source format INTO these models."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import ActionStatus, ActionType, NdrReason


class NormalizedCustomer(BaseModel):
    name: str = ""
    phone: str  # E.164 after normalisation
    alt_phone: str | None = None
    email: str | None = None
    preferred_language: str | None = None
    external_id: str | None = None


class NormalizedAddress(BaseModel):
    line1: str = ""
    line2: str | None = None
    city: str = ""
    state: str = ""
    pincode: str = ""


class NormalizedOrder(BaseModel):
    external_id: str
    order_number: str
    amount: Decimal = Decimal("0")
    currency: str = "INR"
    payment_mode: str = "prepaid"  # cod | prepaid
    address: NormalizedAddress = Field(default_factory=NormalizedAddress)
    items: list[dict[str, Any]] = Field(default_factory=list)
    placed_at: datetime | None = None


class NormalizedShipment(BaseModel):
    courier: str
    awb: str
    status: str = "ndr"


class NormalizedNdr(BaseModel):
    customer: NormalizedCustomer
    order: NormalizedOrder
    shipment: NormalizedShipment | None = None
    reason: NdrReason = NdrReason.OTHER
    courier_reason_code: str | None = None
    reason_text: str | None = None
    attempt_number: int = 1
    occurred_at: datetime
    is_synthetic: bool = False

    def dedupe_key(self, source: str) -> str:
        ref = f"{self.shipment.courier}:{self.shipment.awb}" if self.shipment else f"order:{self.order.external_id}"
        return f"{source}|{ref}|{self.attempt_number}"


class ActionRequest(BaseModel):
    action_type: ActionType
    order_external_id: str
    awb: str | None = None
    courier: str | None = None
    preferred_date: date | None = None
    new_address: NormalizedAddress | None = None
    new_phone: str | None = None
    note: str | None = None


class ActionResult(BaseModel):
    status: ActionStatus
    message: str = ""
    external_ref: str | None = None
