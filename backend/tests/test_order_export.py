"""Order exports (Shopify / Unicommerce / simple) give Delhivery NDR rows their phone numbers. Made-up rows only."""

from httpx import AsyncClient
from sqlalchemy import func, select

from app.db.session import set_tenant
from app.integrations.order_export import is_order_export, parse_orders
from app.models import CallTask, Customer, NdrEvent, Order
from tests.conftest import Seed, login
from tests.test_delhivery_report import HEAD, row, xlsx

SHOPIFY = ["Name", "Email", "Financial Status", "Total", "Lineitem name", "Payment Method", "Shipping Name",
           "Shipping Address1", "Shipping City", "Shipping Zip", "Shipping Province", "Shipping Phone"]  # fmt: skip
UNICOMMERCE = ["Display Order Code", "Shipping Address Name", "Shipping Address Phone", "Shipping Address Line 1",
               "Shipping Address City", "Shipping Address State", "Shipping Address Pincode", "Tracking Number",
               "Shipping Provider", "Selling Price", "Item SKU Name", "Payment Mode"]  # fmt: skip


def test_shopify_export_groups_line_items() -> None:
    rows = [
        SHOPIFY,
        ["#1001", "a@example.com", "pending", "1999.00", "Silk saree", "Cash on Delivery (COD)", "Priya S",
         "12 Sample Society", "Surat", "'395007", "Gujarat", "+91 95555 00001"],
        ["#1001", "a@example.com", "", "", "Blouse", "", "", "", "", "", "", ""],  # second item: shipping blank
        ["#1002", "", "paid", "999", "Kurta", "Razorpay", "No Phone", "1 Road", "Pune", "411001", "MH", ""],
    ]  # fmt: skip
    assert is_order_export(rows[0])
    orders, errors = parse_orders(rows)
    [o] = orders
    assert o.order_number == "1001" and o.phone == "+919555500001" and o.name == "Priya S"
    assert o.payment_mode == "cod" and str(o.amount) == "1999.00" and o.pincode == "395007"
    assert [i["name"] for i in o.items] == ["Silk saree", "Blouse"]
    assert errors == [{"row": 4, "errors": ["order 1002: no phone number"]}]


def test_unicommerce_export_columns() -> None:
    rows = [UNICOMMERCE, ["SO-77", "Ravi K", "9555500077", "Flat 4", "Hyderabad", "Telangana", "500001",
                          "DLV123456", "Delhivery", "1499", "Cotton saree", "COD"]]  # fmt: skip
    [o], errors = parse_orders(rows)
    assert not errors and o.awb == "DLV123456" and o.courier == "Delhivery" and o.city == "Hyderabad"
    assert o.items == [{"name": "Cotton saree"}] and o.payment_mode == "cod"


async def test_order_file_then_delhivery_report(client: AsyncClient, seed: Seed, app) -> None:  # type: ignore[no-untyped-def]
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    orders = xlsx([UNICOMMERCE,
                   ["SO-1", "Asha", "9555500101", "A-1", "Surat", "Gujarat", "395007",
                    "DLVW1", "Delhivery", "999", "Saree", "COD"],
                   ["SO-2", "Bina", "9555500102", "B-2", "Pune", "MH", "411001",
                    "", "", "799", "Kurta", "Prepaid"]])  # fmt: skip
    r = await client.post(f"/brands/{a}/imports/csv", headers=h, files={"file": ("orders.xlsx", orders, "x")})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["format"] == "order_export" and j["created"] == 2 and j["matched"]["tracking_numbers_added"] == 1
    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        assert (await s.execute(select(func.count()).select_from(NdrEvent))).scalar_one() == 0  # no NDR, no call
        assert (await s.execute(select(func.count()).select_from(CallTask))).scalar_one() == 0

    report = xlsx([HEAD, row("DLVW1", "999", "Consignee Unavailable"), row("NEWW2", "SO-2", "Consignee Unavailable")])
    r = await client.post(f"/brands/{a}/imports/csv", headers=h, files={"file": ("NDR.xlsx", report, "x")})
    m = r.json()["matched"]
    assert r.json()["created"] == 2 and m["by_waybill"] == 1 and m["by_order_number"] == 1 and m["no_match"] == 0
    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        phones = set((await s.execute(select(Customer.phone).join(Order, Order.customer_id == Customer.id))).scalars())
        assert {"+919555500101", "+919555500102"} <= phones

    # uploading the same order file again updates, never duplicates
    r = await client.post(f"/brands/{a}/imports/csv", headers=h, files={"file": ("orders.xlsx", orders, "x")})
    assert r.json()["created"] == 0 and r.json()["duplicates"] == 2


async def test_order_file_stays_in_its_brand(client: AsyncClient, seed: Seed) -> None:
    hb = await login(client, "admin-b@example.com")
    orders = xlsx([UNICOMMERCE, ["SO-9", "B", "9555500999", "X", "Goa", "Goa", "403001", "DLVB9", "Delhivery",
                                 "1", "S", "COD"]])  # fmt: skip
    await client.post(f"/brands/{seed.brand_b.id}/imports/csv", headers=hb, files={"file": ("o.xlsx", orders, "x")})
    ha = await login(client, "admin-a@example.com")
    report = xlsx([HEAD, row("DLVB9", "SO-9", "Consignee Unavailable")])
    r = await client.post(f"/brands/{seed.brand_a.id}/imports/csv", headers=ha, files={"file": ("n.xlsx", report, "x")})
    assert r.json()["created"] == 0 and r.json()["matched"]["no_match"] == 1
