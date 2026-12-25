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


UC_HEAD = ["Sale Order Item Code", "Display Order Code", "Notification Email", "Notification Mobile", "COD",
           "Shipping Address Name", "Shipping Address Line 1", "Shipping Address City", "Shipping Address State",
           "Shipping Address Pincode", "Shipping Address Phone", "Item SKU Code", "Item Type Name", "Channel Name",
           "Selling Price", "Prepaid Amount", "Sale Order Code", "Sale Order Item Status", "Shipping provider",
           "Tracking Number", "SKU Name", "Seller SKU Code"]  # fmt: skip


def uc_row(
    order: str,
    phone: str,
    awb: str,
    item: str,
    price: str,
    *,
    status: str = "DISPATCHED",
    prepaid: str = "0.00",
    cod: str = "1",
    store: str = "mayasilk",
) -> list[str]:
    return ["1", order, "", phone, cod, "Asha", "A-1", "Surat", "Gujarat", "395007", f" {phone[:5]} {phone[5:]}",
            "SKU1", item, store, price, prepaid, "`12345678901", status, "DELHIVERY", awb, item, "S-1"]  # fmt: skip


def test_unicommerce_sale_orders_export() -> None:
    rows = [UC_HEAD,
            uc_row("#MS10001", "9555500201", "1111222233334", "Temple Silk Saree", "1899.00", prepaid="50.00"),
            uc_row("#MS10001", "9555500201", "1111222233334", "Blouse", "300.00", status="CANCELLED"),
            uc_row("#MS10001", "9555500201", "1111222233334", "Dupatta", "200.00")]  # fmt: skip
    [o], errors = parse_orders(rows)
    assert not errors and o.order_number == "MS10001" and o.phone == "+919555500201" and o.payment_mode == "cod"
    assert [i["name"] for i in o.items] == ["Temple Silk Saree", "Dupatta"]  # the cancelled item is left out
    assert o.items[0]["channel"] == "mayasilk" and o.items[0]["sku"] == "S-1"
    assert str(o.amount) == "2049.00"  # 1899 + 200, minus 50 prepaid
    prepaid = parse_orders([UC_HEAD, uc_row("#MS2", "9555500202", "X1", "Saree", "999.00", cod="0")])[0][0]
    assert prepaid.payment_mode == "prepaid"


async def test_daily_pair_keeps_only_the_reports_customers(client: AsyncClient, seed: Seed, app) -> None:  # type: ignore[no-untyped-def]
    import csv
    import io

    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    buf = io.StringIO()
    csv.writer(buf).writerows([
        UC_HEAD,
        uc_row("#MS10001", "9555500301", "1111000011112", "Temple Silk Saree", "1899.00"),
        uc_row("#AT20002", "9555500302", "2222000022223", "Kanjivaram Saree", "2499.00", store="ananthatextile"),
        uc_row("#VF30003", "9555500303", "3333000033334", "Not in the NDR report", "999.00"),
    ])  # fmt: skip
    report = xlsx([HEAD, row("1111000011112", "#MS10001", "Consignee Unavailable"),
                   row("NEWAWB", "#AT20002", "Consignee Unavailable")])  # fmt: skip
    r = await client.post(
        f"/brands/{a}/imports/ndr-with-orders",
        headers=h,
        files={"report": ("NDR.xlsx", report, "x"), "orders": ("Sale Orders.csv", buf.getvalue(), "text/csv")},
    )
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["format"] == "delhivery_report+orders" and j["created"] == 2
    assert j["matched"]["orders_found_in_export"] == 2 and j["matched"]["by_waybill"] == 1
    assert j["matched"]["by_order_number"] == 1 and j["matched"]["no_match"] == 0
    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        phones = set((await s.execute(select(Customer.phone))).scalars())
        assert phones == {"+919555500301", "+919555500302"}  # the third customer was never stored
        o = (await s.execute(select(Order).where(Order.order_number == "MS10001"))).scalar_one()
        assert o.items[0]["name"] == "Temple Silk Saree" and str(o.amount) == "1949.00"  # Delhivery's COD amount


async def test_daily_pair_rejects_files_in_the_wrong_slots(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    report = xlsx([HEAD, row("W1", "1", "Consignee Unavailable")])
    r = await client.post(
        f"/brands/{seed.brand_a.id}/imports/ndr-with-orders",
        headers=h,
        files={"report": ("orders.csv", "Display Order Code,Shipping Address Phone\n1,9555500999\n", "text/csv"),
               "orders": ("NDR.xlsx", report, "x")},
    )  # fmt: skip
    assert r.status_code >= 400 and "Delhivery NDR report" in r.text
