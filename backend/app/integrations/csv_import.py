"""CSV import of NDRs. Validates every row and reports errors by row number; never imports half a row."""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from app.core.phone import normalize_phone
from app.integrations.reasons import classify_reason
from app.integrations.schemas import (
    NormalizedAddress,
    NormalizedCustomer,
    NormalizedNdr,
    NormalizedOrder,
    NormalizedShipment,
)

COLUMNS = [
    "order_id",
    "order_number",
    "customer_name",
    "phone",
    "alt_phone",
    "email",
    "language",
    "address_line1",
    "address_line2",
    "city",
    "state",
    "pincode",
    "payment_mode",
    "amount",
    "courier",
    "awb",
    "ndr_reason",
    "ndr_reason_code",
    "ndr_date",
    "attempt",
]
REQUIRED = ["order_id", "customer_name", "phone", "ndr_reason"]
MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024


class RowError(BaseModel):
    row: int
    errors: list[str]


def template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    w.writerow(
        [
            "SO-1001",
            "#1001",
            "Priya Sharma",
            "+915000000001",
            "",
            "",
            "hi",
            "12 Sample Society",
            "",
            "Jaipur",
            "Rajasthan",
            "302017",
            "cod",
            "799",
            "mock-express",
            "MK1234567890",
            "Customer not available",
            "CNA",
            date.today().isoformat(),
            "1",
        ]
    )
    return buf.getvalue()


def _parse_date(v: str) -> datetime | None:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def parse_csv(data: bytes) -> tuple[list[tuple[int, NormalizedNdr]], list[RowError]]:
    if len(data) > MAX_BYTES:
        return [], [RowError(row=0, errors=[f"File too large (max {MAX_BYTES // 1024 // 1024} MB)"])]
    try:
        text = data.decode("utf-8-sig")  # Excel adds a BOM
    except UnicodeDecodeError:
        return [], [RowError(row=0, errors=["File must be UTF-8 encoded CSV"])]
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        return [], [RowError(row=1, errors=[f"Missing required column(s): {', '.join(missing)}"])]
    reader.fieldnames = headers

    good: list[tuple[int, NormalizedNdr]] = []
    bad: list[RowError] = []
    for n, raw in enumerate(reader, start=2):  # row 1 is the header
        if n - 1 > MAX_ROWS:
            bad.append(RowError(row=n, errors=[f"Too many rows (max {MAX_ROWS}); remaining rows ignored"]))
            break
        row: dict[str, Any] = {k: (v or "").strip() for k, v in raw.items() if k}
        if not any(row.values()):
            continue
        errs = [f"{c} is required" for c in REQUIRED if not row.get(c)]
        phone = normalize_phone(row.get("phone"))
        if row.get("phone") and not phone:
            errs.append("phone is not a valid number")
        try:
            amount = Decimal(row.get("amount") or "0")
        except InvalidOperation:
            errs.append("amount must be a number")
            amount = Decimal("0")
        pm = (row.get("payment_mode") or "prepaid").lower()
        if pm not in ("cod", "prepaid"):
            errs.append("payment_mode must be cod or prepaid")
        when = _parse_date(row["ndr_date"]) if row.get("ndr_date") else datetime.now(UTC)
        if when is None:
            errs.append("ndr_date must be YYYY-MM-DD or DD-MM-YYYY")
        attempt = row.get("attempt") or "1"
        if not attempt.isdigit() or not 1 <= int(attempt) <= 10:
            errs.append("attempt must be 1-10")
        pin = row.get("pincode", "")
        if pin and not (len(pin) == 6 and pin.isdigit()):
            errs.append("pincode must be 6 digits")
        lang = row.get("language") or None
        if lang and lang not in ("hi", "en"):
            errs.append("language must be hi or en (Hinglish counts as hi)")
        if errs or phone is None or when is None:
            bad.append(RowError(row=n, errors=errs or ["invalid row"]))
            continue
        good.append(
            (
                n,
                NormalizedNdr(
                    customer=NormalizedCustomer(
                        name=row["customer_name"],
                        phone=phone,
                        alt_phone=normalize_phone(row.get("alt_phone")),
                        email=row.get("email") or None,
                        preferred_language=lang,
                    ),
                    order=NormalizedOrder(
                        external_id=row["order_id"],
                        order_number=row.get("order_number") or row["order_id"],
                        amount=amount,
                        payment_mode=pm,
                        address=NormalizedAddress(
                            line1=row.get("address_line1", ""),
                            line2=row.get("address_line2") or None,
                            city=row.get("city", ""),
                            state=row.get("state", ""),
                            pincode=pin,
                        ),
                    ),
                    shipment=NormalizedShipment(courier=row.get("courier") or "unknown", awb=row["awb"])
                    if row.get("awb")
                    else None,
                    reason=classify_reason(row["ndr_reason"]),
                    courier_reason_code=row.get("ndr_reason_code") or None,
                    reason_text=row["ndr_reason"],
                    attempt_number=int(attempt),
                    occurred_at=when,
                ),
            )
        )
    return good, bad
