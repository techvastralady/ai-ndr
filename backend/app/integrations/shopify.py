"""Shopify integration (order system side).

Shopify itself does not produce NDRs; couriers do. Shopify matters for (a) fulfillment events with status
"attempted_delivery"/"failure", and (b) order-side actions: address/phone change, cancellation.
Webhook authenticity: X-Shopify-Hmac-Sha256 = base64(HMAC-SHA256(app client secret, raw body)).

Mock-first: field mapping is tested against payloads shaped like Shopify's documented REST order/fulfillment-event
JSON. The live Admin API client is intentionally not implemented until a pilot store is approved.
"""

import base64
import hashlib
import hmac
from collections.abc import Mapping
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
from app.models.enums import ActionType, NdrReason

NDR_STATUSES = {"attempted_delivery", "failure"}


def map_order(o: Mapping[str, Any]) -> tuple[NormalizedCustomer, NormalizedOrder] | None:
    ship = o.get("shipping_address") or {}
    cust = o.get("customer") or {}
    phone = normalize_phone(ship.get("phone") or o.get("phone") or cust.get("phone"))
    if not phone:
        return None
    gateways = " ".join(o.get("payment_gateway_names") or []).lower()
    cod = "cod" in gateways or "cash on delivery" in gateways
    name = ship.get("name") or " ".join(filter(None, [cust.get("first_name"), cust.get("last_name")]))
    return (
        NormalizedCustomer(
            name=name or "",
            phone=phone,
            email=o.get("email") or cust.get("email"),
            external_id=str(cust["id"]) if cust.get("id") else None,
        ),
        NormalizedOrder(
            external_id=str(o["id"]),
            order_number=str(o.get("name") or o.get("order_number") or o["id"]),
            amount=Decimal(str(o.get("total_price", "0"))),
            currency=str(o.get("currency", "INR")),
            payment_mode="cod" if cod else "prepaid",
            address=NormalizedAddress(
                line1=ship.get("address1") or "",
                line2=ship.get("address2"),
                city=ship.get("city") or "",
                state=ship.get("province") or "",
                pincode=str(ship.get("zip") or ""),
            ),
            items=[
                {"name": li.get("title"), "qty": li.get("quantity"), "price": li.get("price")}
                for li in o.get("line_items", [])
            ],
            placed_at=datetime.fromisoformat(o["created_at"]) if o.get("created_at") else None,
        ),
    )


class ShopifyAdapter(IntegrationAdapter):
    provider: ClassVar[str] = "shopify"
    capabilities: ClassVar[frozenset[ActionType]] = frozenset(
        {ActionType.UPDATE_ADDRESS, ActionType.UPDATE_PHONE, ActionType.CANCEL}
    )

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, inbound_secret: str | None) -> bool:
        secret = self.credentials.get("client_secret") or inbound_secret
        given = headers.get("X-Shopify-Hmac-Sha256") or headers.get("x-shopify-hmac-sha256")
        if not secret or not given:
            return False
        expected = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        return hmac.compare_digest(expected, given)

    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        """Fulfillment event payload. In mock mode the order JSON must be embedded under "order"
        (live mode would fetch it from the Admin API by payload["order_id"])."""
        if not isinstance(payload, dict) or payload.get("status") not in NDR_STATUSES:
            return []
        order = payload.get("order")
        mapped = map_order(order) if order else None
        if not mapped:
            return []
        customer, norm_order = mapped
        message = payload.get("message") or payload.get("status")
        reason = classify_reason(message)
        return [
            NormalizedNdr(
                customer=customer,
                order=norm_order,
                shipment=NormalizedShipment(
                    courier=str(payload.get("courier") or "shopify-fulfillment"),
                    awb=str(payload.get("tracking_number") or payload.get("fulfillment_id")),
                ),
                reason=reason if reason != NdrReason.OTHER else NdrReason.CUSTOMER_UNAVAILABLE,
                reason_text=message,
                occurred_at=datetime.fromisoformat(payload["happened_at"])
                if payload.get("happened_at")
                else datetime.now(UTC),
            )
        ]
