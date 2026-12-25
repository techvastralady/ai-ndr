"""Order exports (Shopify, Unicommerce or a simple sheet) uploaded by the brand: customer contact details for orders.

Used to give a courier NDR report (which has no phone numbers) the customer to call. Columns are recognised by
their names (see ALIASES), case-insensitively. Shopify writes one row per line item and only fills the shipping
fields on the first row of an order: rows are grouped by order number and the first non-empty value wins.
Nothing here starts a call: it only stores customers, orders and tracking numbers.
"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.core.phone import normalize_phone

ALIASES: dict[str, tuple[str, ...]] = {
    "order_number": (
        "order number", "order #", "order_number", "order no", "display order code", "sale order code",
        "order code", "order id", "order_id", "channel order id",
    ),
    "phone": (
        "shipping phone", "shipping address phone", "phone", "customer phone", "billing phone", "mobile",
        "mobile number", "phone number", "contact number", "billing address phone",
    ),
    "name": (
        "shipping name", "shipping address name", "customer name", "billing name", "consignee name",
        "billing address name",
    ),
    "awb": ("tracking number", "awb", "awb number", "waybill", "tracking", "tracking no", "shipping tracking number"),
    "courier": ("shipping provider", "courier", "courier name", "shipping company", "carrier"),
    "address1": (
        "shipping address1", "shipping address line 1", "shipping address line1", "address line 1", "address1",
        "shipping street", "address",
    ),
    "address2": (
        "shipping address2", "shipping address line 2", "shipping address line2", "address line 2", "address2",
    ),
    "city": ("shipping city", "shipping address city", "city"),
    "state": ("shipping province name", "shipping province", "shipping address state", "state"),
    "pincode": ("shipping zip", "shipping address pincode", "pincode", "pin code", "zip", "postal code"),
    # what the customer pays: Shopify "Total" (first row of an order), Unicommerce "Selling Price" (per item, summed)
    "amount": ("total", "order total", "selling price", "total price", "total amount", "amount", "order amount"),
    "prepaid": ("prepaid amount",),
    "payment": ("payment method", "payment mode", "payment type", "cod", "payment gateway names"),
    "item": ("lineitem name", "sku name", "item type name", "item name", "product name", "item sku name", "product",
             "item"),
    "sku": ("seller sku code", "item sku code", "lineitem sku", "sku"),
    "channel": ("channel name", "channel", "store", "source name"),
    "item_status": ("sale order item status", "item status"),
    "alt_phone": ("notification mobile",),
    "email": ("email", "notification email", "customer email", "shipping email"),
}  # fmt: skip
_CLEAN = "`'\" "  # Excel guards in exports: `12345, '395007


@dataclass
class ExportOrder:
    order_number: str
    phone: str
    rows: list[int]
    name: str = ""
    email: str | None = None
    awb: str | None = None
    courier: str = "unknown"
    address1: str = ""
    address2: str | None = None
    city: str = ""
    state: str = ""
    pincode: str = ""
    amount: Decimal = Decimal("0")
    payment_mode: str = "prepaid"
    items: list[dict[str, object]] = field(default_factory=list)
    alt_phone: str | None = None
    prepaid: Decimal = Decimal("0")


def map_columns(headers: list[str]) -> dict[str, int]:
    """Our field -> column index. Shopify's order-number column is called just "Name"."""
    h = [x.strip().lower() for x in headers]
    out: dict[str, int] = {}
    for key, names in ALIASES.items():
        for n in names:
            if n in h:
                out[key] = h.index(n)
                break
    if "order_number" not in out and "name" in h and "lineitem name" in h:  # Shopify orders_export.csv
        out["order_number"] = h.index("name")
    return out


def is_order_export(headers: list[str]) -> bool:
    cols = map_columns(headers)
    return "order_number" in cols and "phone" in cols


def parse_orders(
    rows: list[list[str]], *, keep_awbs: set[str] | None = None, keep_orders: set[str] | None = None
) -> tuple[list[ExportOrder], list[dict[str, object]]]:
    """rows[0] is the header. One ExportOrder per order number; errors as {row, errors}.

    keep_awbs / keep_orders: when given, only orders with one of these tracking numbers or order numbers are kept
    (an NDR report's parcels), so a full store export never stores every customer."""
    cols = map_columns(rows[0])
    filtering = keep_awbs is not None or keep_orders is not None
    missing = [k for k in ("order_number", "phone") if k not in cols]
    if missing:
        return [], [{"row": 1, "errors": [f"Missing column for: {', '.join(missing)} (see the import help)"]}]

    def get(r: list[str], key: str) -> str:
        i = cols.get(key)
        return r[i].strip().lstrip(_CLEAN).strip() if i is not None and i < len(r) else ""

    def money(v: str) -> Decimal:
        try:
            return Decimal(v.replace(",", "")) if v else Decimal("0")
        except InvalidOperation:
            return Decimal("0")

    orders: dict[str, ExportOrder] = {}
    errors: list[dict[str, object]] = []
    pending_phone: dict[str, list[int]] = {}
    for n, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        number = get(r, "order_number").lstrip("#").strip()
        if filtering and number not in (keep_orders or set()) and get(r, "awb") not in (keep_awbs or set()):
            continue
        if not number:
            errors.append({"row": n, "errors": ["order number is empty"]})
            continue
        raw_phone = get(r, "phone")
        phone = normalize_phone(raw_phone.replace("'", "")) if raw_phone else None
        o = orders.get(number)
        if o is None:
            if not phone:
                pending_phone.setdefault(number, []).append(n)  # a later row of the same order may have it
                if raw_phone:
                    errors.append({"row": n, "errors": ["phone is not a valid number"]})
                continue
            o = orders[number] = ExportOrder(order_number=number, phone=phone, rows=[])
        o.rows.append(n)
        o.name = o.name or get(r, "name")[:200]
        o.email = o.email or (get(r, "email") or None)
        o.awb = o.awb or (get(r, "awb") or None)
        alt = normalize_phone(get(r, "alt_phone")) if get(r, "alt_phone") else None
        if alt and alt != o.phone:
            o.alt_phone = o.alt_phone or alt
        if o.courier == "unknown" and get(r, "courier"):
            o.courier = get(r, "courier")[:60]
        o.address1 = o.address1 or get(r, "address1")[:300]
        o.address2 = o.address2 or (get(r, "address2")[:300] or None)
        o.city = o.city or get(r, "city")[:100]
        o.state = o.state or get(r, "state")[:100]
        pin = get(r, "pincode").split(".")[0]
        if not o.pincode and len(pin) == 6 and pin.isdigit():
            o.pincode = pin
        cancelled = get(r, "item_status").upper() in ("CANCELLED", "CANCELED")
        if get(r, "amount") and money(get(r, "amount")) == 0 and get(r, "amount") not in ("0", "0.0", "0.00"):
            errors.append({"row": n, "errors": ["amount is not a number (kept 0)"]})
        if not cancelled:  # one row per item (Unicommerce) or the total on the first row (Shopify): add them up
            o.amount += money(get(r, "amount"))
            o.prepaid += money(get(r, "prepaid"))
        pay = get(r, "payment").lower()
        pay_header = rows[0][cols["payment"]].strip().lower() if "payment" in cols else ""
        if "cod" in pay or "cash" in pay or (pay_header == "cod" and pay in ("1", "true", "yes", "y")):
            o.payment_mode = "cod"
        if get(r, "item") and not cancelled:
            item: dict[str, object] = {"name": get(r, "item")[:200]}
            if get(r, "sku"):
                item["sku"] = get(r, "sku")[:100]
            if get(r, "channel"):
                item["channel"] = get(r, "channel")[:100]  # the store the customer ordered from
            o.items.append(item)
    for o in orders.values():
        if o.payment_mode == "cod" and 0 < o.prepaid < o.amount:
            o.amount -= o.prepaid  # partly prepaid: the rider collects the rest
    for number, rs in pending_phone.items():
        if number not in orders:
            errors.append({"row": rs[0], "errors": [f"order {number}: no phone number"]})
    return list(orders.values()), errors
