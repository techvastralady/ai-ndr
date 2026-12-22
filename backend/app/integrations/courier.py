"""Generic courier / shipping-aggregator NDR webhook.

Expected payload (configurable field names are not needed yet; most aggregators can be mapped to this):
{"awb": "...", "courier": "...", "order_id": "...", "order_number": "...", "ndr_reason_code": "...",
 "ndr_reason": "...", "attempt": 1, "event_time": ISO-8601, "customer": {"name","phone","alt_phone","email"},
 "address": {"line1","line2","city","state","pincode"}, "payment_mode": "cod", "amount": 999}
Reason codes are mapped with the integration's settings["reason_code_map"] (e.g. {"CNA": "customer_unavailable"}).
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

DEFAULT_CODE_MAP = {
    "CNA": "customer_unavailable",
    "CNR": "customer_unavailable",
    "REF": "refused",
    "CR": "refused",
    "ADD": "address_issue",
    "IA": "address_issue",
    "COD": "cod_not_ready",
    "FD": "customer_rescheduled",
    "OC": "premises_closed",
}


class CourierAdapter(IntegrationAdapter):
    provider: ClassVar[str] = "courier"
    capabilities: ClassVar[frozenset[ActionType]] = frozenset(
        {
            ActionType.REATTEMPT,
            ActionType.RESCHEDULE,
            ActionType.UPDATE_ADDRESS,
            ActionType.UPDATE_PHONE,
            ActionType.RTO,
        }
    )

    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        events = payload if isinstance(payload, list) else [payload]
        code_map = {
            **DEFAULT_CODE_MAP,
            **{k.upper(): v for k, v in self.settings.get("reason_code_map", {}).items()},
        }
        out = []
        for e in events:
            cust = e.get("customer", {})
            phone = normalize_phone(cust.get("phone"))
            if not phone or not e.get("awb"):
                continue
            addr = e.get("address", {})
            when = e.get("event_time")
            out.append(
                NormalizedNdr(
                    customer=NormalizedCustomer(
                        name=cust.get("name", ""),
                        phone=phone,
                        alt_phone=normalize_phone(cust.get("alt_phone")),
                        email=cust.get("email"),
                    ),
                    order=NormalizedOrder(
                        external_id=str(e.get("order_id") or e["awb"]),
                        order_number=str(e.get("order_number") or ""),
                        amount=Decimal(str(e.get("amount", 0))),
                        payment_mode=str(e.get("payment_mode", "prepaid")).lower(),
                        address=NormalizedAddress(
                            **{k: str(v) for k, v in addr.items() if k in NormalizedAddress.model_fields}
                        ),
                    ),
                    shipment=NormalizedShipment(
                        courier=str(e.get("courier") or self.settings.get("courier", "courier")),
                        awb=str(e["awb"]),
                    ),
                    reason=classify_reason(e.get("ndr_reason"), e.get("ndr_reason_code"), code_map),
                    courier_reason_code=e.get("ndr_reason_code"),
                    reason_text=e.get("ndr_reason"),
                    attempt_number=int(e.get("attempt", 1)),
                    occurred_at=datetime.fromisoformat(when) if when else datetime.now(UTC),
                )
            )
        return out
