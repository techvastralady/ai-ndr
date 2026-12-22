"""Unicommerce (Uniware) integration.

Maps shipping-package style JSON (field names as in Uniware's public API: saleOrderCode, shippingPackageCode,
trackingNumber, shippingProvider, shippingAddress{...}, cashOnDelivery, totalPrice, items) to the common schema.
NOTE: exact payloads must be verified against a Uniware sandbox before a pilot; field names can be overridden
per brand with settings["field_map"]. The connector attached to the owner's Claude account is NOT used here:
it holds real customer data and needs explicit approval.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar

from app.core.phone import normalize_phone
from app.integrations.base import IntegrationAdapter
from app.integrations.reasons import classify_reason
from app.integrations.schemas import (
    NormalizedAddress,
    NormalizedCustomer,
    NormalizedNdr,
    NormalizedOrder,
    NormalizedShipment,
)
from app.models.enums import ActionType

NDR_STATUSES = {"UNDELIVERED", "DELIVERY_FAILED", "NDR", "RETURN_EXPECTED"}


class UnicommerceAdapter(IntegrationAdapter):
    provider: ClassVar[str] = "unicommerce"
    capabilities: ClassVar[frozenset[ActionType]] = frozenset(
        {ActionType.REATTEMPT, ActionType.UPDATE_ADDRESS, ActionType.CANCEL, ActionType.RTO}
    )

    def _f(self, data: dict[str, Any], key: str, default: Any = None) -> Any:
        return data.get(self.settings.get("field_map", {}).get(key, key), default)

    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        packages = payload.get("shippingPackages", [payload]) if isinstance(payload, dict) else payload
        out = []
        for p in packages:
            if str(self._f(p, "status", "")).upper() not in NDR_STATUSES:
                continue
            addr = self._f(p, "shippingAddress", {}) or {}
            phone = normalize_phone(addr.get("phone"))
            if not phone:
                continue
            reason_text = self._f(p, "ndrReason") or self._f(p, "statusDescription") or "Delivery failed"
            when = self._f(p, "updated")
            out.append(
                NormalizedNdr(
                    customer=NormalizedCustomer(name=addr.get("name", ""), phone=phone, email=addr.get("email")),
                    order=NormalizedOrder(
                        external_id=str(self._f(p, "saleOrderCode")),
                        order_number=str(self._f(p, "displayOrderCode") or self._f(p, "saleOrderCode")),
                        amount=Decimal(str(self._f(p, "totalPrice", 0))),
                        payment_mode="cod" if self._f(p, "cashOnDelivery", False) else "prepaid",
                        address=NormalizedAddress(
                            line1=addr.get("addressLine1", ""),
                            line2=addr.get("addressLine2"),
                            city=addr.get("city", ""),
                            state=addr.get("state", ""),
                            pincode=str(addr.get("pincode", "")),
                        ),
                        items=[
                            {"name": i.get("itemName") or i.get("itemSku"), "qty": i.get("quantity", 1)}
                            for i in self._f(p, "items", []) or []
                        ],
                    ),
                    shipment=NormalizedShipment(
                        courier=str(self._f(p, "shippingProvider", "unknown")),
                        awb=str(self._f(p, "trackingNumber") or self._f(p, "shippingPackageCode")),
                    ),
                    reason=classify_reason(reason_text),
                    reason_text=reason_text,
                    attempt_number=int(self._f(p, "deliveryAttempts", 1) or 1),
                    occurred_at=datetime.fromisoformat(when) if when else datetime.now(UTC),
                )
            )
        return out
