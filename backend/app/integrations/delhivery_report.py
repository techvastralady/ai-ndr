"""Delhivery's daily "NDR Report" (Excel or CSV), as downloaded from the Delhivery client panel.

The report says WHICH parcels failed and why (waybill, order number, payment, COD amount, destination, attempts,
remarks) but has NO customer name or phone. The importer (services/courier_report.py) therefore matches each row to an
order the brand's store already sent us (by waybill, then order number) to get the phone number. A report that has a
phone/mobile column (some panels add one) is used directly.

Remarks: the last scan remark is often a courier STATUS ("Maximum attempts reached", "Unlock"), not the NDR reason;
then the reason is taken from return_remarks ("Consignee refused to accept/order cancelled-Call connected...").
Rows the brand should not call are skipped with a reason (customer already confirmed cancellation with an OTP,
re-attempt already instructed).
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.core.phone import normalize_phone
from app.integrations.xlsx import excel_date

REQUIRED = ("waybill", "order #", "last scan remarks")

# Remarks that ARE a non-delivery reason (Delhivery wording, lower case)
NDR_REMARKS = {
    "consignee unavailable",
    "consignee refused to accept/order cancelled",
    "delivery rescheduled by customer",
    "not attempted",
    "consignee will collect from branch",
    "consignee to collect from branch",
    "payment mode / amt dispute",
    "shipment damaged",
    "shipment seized by consignee",
}
SKIP = {
    "code verified cancellation": "customer already confirmed the cancellation with an OTP",
    "reattempt as per client's instruction": "re-attempt already instructed to the courier",
    "reattempt - as per ndr instructions": "re-attempt already instructed to the courier",
}
DONE_STATUSES = {"delivered", "dl", "rto", "rt", "returned", "lost"}


@dataclass
class ReportRow:
    row: int
    awb: str
    order_number: str
    payment_mode: str  # cod | prepaid
    amount: Decimal
    city: str
    state: str
    pincode: str
    attempt: int
    reason_text: str  # the NDR reason we will act on
    status_remark: str  # the last scan remark as given
    occurred_at: datetime | None
    phone: str | None = None  # only if the report has a phone column
    name: str = ""
    skip_reason: str | None = None


def is_delhivery_ndr_report(headers: list[str]) -> bool:
    h = {x.strip().lower() for x in headers}
    return all(c in h for c in REQUIRED)


def _remark(text: str) -> str:
    return text.strip().lower()


def parse_rows(rows: list[list[str]]) -> tuple[list[ReportRow], list[dict[str, object]]]:
    """rows[0] is the header. Returns parsed rows and row errors ({row, errors})."""
    header = [h.strip().lower() for h in rows[0]]
    idx = {h: i for i, h in enumerate(header) if h}
    phone_col = next((i for h, i in idx.items() if "phone" in h or "mobile" in h), None)
    name_col = next((i for h, i in idx.items() if h in ("consignee name", "customer name", "consignee", "name")), None)

    def get(r: list[str], key: str) -> str:
        i = idx.get(key)
        return r[i].strip() if i is not None and i < len(r) else ""

    out: list[ReportRow] = []
    errors: list[dict[str, object]] = []
    for n, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        errs: list[str] = []
        awb, order_no = get(r, "waybill"), get(r, "order #").lstrip("#").strip()
        if not awb:
            errs.append("Waybill is empty")
        if not order_no:
            errs.append("Order # is empty")
        pm = "cod" if get(r, "payment type").lower().replace("-", "") in ("cod", "cash") else "prepaid"
        try:
            raw_amount = get(r, "cod amount") if pm == "cod" else ""
            amount = Decimal(raw_amount or get(r, "amount") or "0")
        except InvalidOperation:
            errs.append("Amount is not a number")
            amount = Decimal("0")
        pin = get(r, "destination pin").split(".")[0]
        if pin and not (len(pin) == 6 and pin.isdigit()):
            pin = ""  # keep the row: the pincode only helps the courier
        attempt_txt = get(r, "attempt count").split(".")[0]
        attempt = int(attempt_txt) if attempt_txt.isdigit() else 1
        attempt = min(max(attempt, 1), 10)
        last = get(r, "last scan remarks")
        ret = get(r, "return_remarks").split("-")[0].strip()
        if _remark(last) in NDR_REMARKS or _remark(last) in SKIP:
            reason = last
        elif ret and (_remark(ret) in NDR_REMARKS or _remark(ret) in SKIP):
            reason = ret
        else:
            reason = last or ret or "Undelivered"
        skip = SKIP.get(_remark(reason))
        status = get(r, "current status").lower()
        if status in DONE_STATUSES:
            skip = f"already {status}"
        phone = normalize_phone(r[phone_col]) if phone_col is not None and phone_col < len(r) else None
        if errs:
            errors.append({"row": n, "errors": errs})
            continue
        out.append(
            ReportRow(
                row=n,
                awb=awb,
                order_number=order_no,
                payment_mode=pm,
                amount=amount,
                city=get(r, "destination city"),
                state=get(r, "destination state"),
                pincode=pin,
                attempt=attempt,
                reason_text=reason[:500],
                status_remark=last[:200],
                occurred_at=excel_date(get(r, "last attempt date")) or excel_date(get(r, "last scan date")),
                phone=phone,
                name=(r[name_col].strip() if name_col is not None and name_col < len(r) else "")[:200],
                skip_reason=skip,
            )
        )
    return out, errors
