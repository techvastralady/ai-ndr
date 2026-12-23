"""Delhivery's NDR report (Excel/CSV) imported for calling, matched to the store's orders. Made-up rows only."""

import io
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db.session import set_tenant
from app.integrations.delhivery_report import is_delhivery_ndr_report, parse_rows
from app.integrations.xlsx import IST, XlsxError, excel_date, read_first_sheet
from app.models import Customer, NdrEvent, Order
from tests.conftest import Seed, login
from tests.test_ndr_flow import csv_rows, import_csv

HEAD = [
    "Waybill", "Client Name", "Order #", "Payment Type", "Current Status", "Attempt Count", "Amount", "COD Amount",
    "Destination city", "Destination State", "Destination Pin", "last scan remarks", "Last Attempt Date",
    "return_remarks",
]  # fmt: skip


def row(awb: str, order: str, remark: str, *, ret: str = "", attempt: str = "2", status: str = "Pending") -> list[str]:
    return [awb, "DEMO BRAND", order, "COD", status, attempt, "1999", "1949", "Surat", "Gujarat", "395007.0",
            remark, "46379.3276", ret]  # fmt: skip


def xlsx(rows: list[list[str]]) -> bytes:
    """A real .xlsx (inline strings) as Excel would save it."""

    def col(i: int) -> str:
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    body = "".join(
        f'<row r="{n}">'
        + "".join(
            f'<c r="{col(i)}{n}" t="inlineStr"><is><t>{escape(v)}</t></is></c>' for i, v in enumerate(r) if v != ""
        )
        + "</row>"
        for n, r in enumerate(rows, 1)
    )
    m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{m}" xmlns:r="{rel}"><sheets><sheet name="NDR" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{m}"><sheetData>{body}</sheetData></worksheet>')
    return buf.getvalue()


# ---------------------------------------------------------------- parsing
def test_xlsx_reader_and_excel_dates() -> None:
    rows = read_first_sheet(xlsx([HEAD, row("W1", "#1001", "Consignee Unavailable")]))
    assert rows[0] == HEAD and rows[1][0] == "W1"
    when = excel_date("46379.3276")  # 23 Dec 2026, 07:51 IST (Excel stores local time)
    assert when is not None and when.isoformat().startswith("2026-12-23T02:21")
    day = excel_date("2026-12-22")
    assert day is not None and day.astimezone(IST).day == 22 and excel_date("") is None
    with pytest.raises(XlsxError):
        read_first_sheet(b"not a zip")


def test_parse_maps_remarks_and_skips() -> None:
    rows = [
        HEAD,
        row("W1", "#1001", "Consignee Unavailable"),
        row("W2", "1002", "Maximum attempts reached", ret="Consignee refused to accept/order cancelled-Call connected"),
        row("W3", "1003", "Code verified cancellation"),
        row("W4", "1004", "Reattempt as per Client's instruction"),
        row("W5", "1005", "Unlock"),
        row("", "1006", "Consignee Unavailable"),
    ]
    assert is_delhivery_ndr_report(rows[0])
    parsed, errors = parse_rows(rows)
    by = {p.awb: p for p in parsed}
    assert by["W1"].order_number == "1001" and by["W1"].amount == Decimal("1949") and by["W1"].payment_mode == "cod"
    assert by["W1"].pincode == "395007" and by["W1"].attempt == 2 and by["W1"].occurred_at is not None
    assert by["W2"].reason_text.startswith("Consignee refused")  # status remark -> reason from return_remarks
    assert by["W3"].skip_reason and "OTP" in by["W3"].skip_reason
    assert by["W4"].skip_reason and "already instructed" in by["W4"].skip_reason
    assert by["W5"].reason_text == "Unlock" and by["W5"].skip_reason is None  # unknown status: kept, not guessed
    assert errors == [{"row": 7, "errors": ["Waybill is empty"]}]


# ---------------------------------------------------------------- import through the API
async def test_report_is_matched_to_store_orders(client: AsyncClient, seed: Seed, app) -> None:  # type: ignore[no-untyped-def]
    h = await login(client, "admin-a@example.com")
    a = seed.brand_a.id
    await import_csv(client, h, a, csv_rows(3, prefix="S"))  # the "store" orders S0..S2 (phones, addresses, AWBs)
    report = xlsx(
        [
            HEAD,
            row("AWBS0", "999", "Consignee Unavailable"),  # matches by waybill (attempt 2: a new NDR)
            row("NEWAWB1", "S1", "Delivery Rescheduled by Customer"),  # matches by order number
            row("NEWAWB2", "NOPE", "Consignee Unavailable"),  # no order, no phone: reported back
            row("AWBS2", "S2", "Code verified cancellation"),  # skipped on purpose
            row("AWBS0", "999", "Consignee Unavailable", attempt="1"),  # same parcel + attempt as the store's NDR
        ]
    )
    r = await client.post(
        f"/brands/{a}/imports/csv",
        headers=h,
        files={"file": ("NDR 23-12-2026.xlsx", report, "application/vnd.ms-excel")},
    )
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["format"] == "delhivery_report"
    assert j["created"] == 2 and j["duplicates"] == 1
    assert j["matched"] == {"by_waybill": 1, "by_order_number": 1, "phone_in_report": 0, "no_match": 1}
    assert list(j["skipped"].values()) == [1]
    assert j["errors"][0]["awb"] == "NEWAWB2"

    async with app.state.session_factory() as s:
        await set_tenant(s, a)
        new = (await s.execute(select(NdrEvent).where(NdrEvent.source == "delhivery_report"))).scalars().all()
        assert {n.attempt_number for n in new} == {2}
        o = await s.get(Order, new[0].order_id)
        c = await s.get(Customer, o.customer_id)  # type: ignore[union-attr]
        assert c.phone.startswith("+9155555") and o.city == "Surat"  # type: ignore[union-attr]  # store data kept


async def test_report_with_a_phone_column_needs_no_store(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    data = xlsx([[*HEAD, "Consignee Phone"], [*row("W9", "7001", "Consignee Unavailable"), "9876500001"]])
    r = await client.post(f"/brands/{seed.brand_a.id}/imports/csv", headers=h, files={"file": ("ndr.xlsx", data, "x")})
    assert r.status_code == 201 and r.json()["created"] == 1 and r.json()["matched"]["phone_in_report"] == 1


async def test_report_as_csv_is_detected_too(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, "admin-a@example.com")
    text = ",".join(HEAD) + "\n" + ",".join(row("W8", "8001", "Consignee Unavailable")) + "\n"
    r = await client.post(
        f"/brands/{seed.brand_a.id}/imports/csv", headers=h, files={"file": ("ndr.csv", text, "text/csv")}
    )
    assert r.status_code == 201 and r.json()["format"] == "delhivery_report"


async def test_report_never_matches_another_brands_orders(client: AsyncClient, seed: Seed) -> None:
    hb = await login(client, "admin-b@example.com")
    await import_csv(client, hb, seed.brand_b.id, csv_rows(1, prefix="B"))  # brand B has order B0 / AWBB0
    ha = await login(client, "admin-a@example.com")
    data = xlsx([HEAD, row("AWBB0", "B0", "Consignee Unavailable")])
    r = await client.post(f"/brands/{seed.brand_a.id}/imports/csv", headers=ha, files={"file": ("n.xlsx", data, "x")})
    assert r.status_code == 201 and r.json()["created"] == 0 and r.json()["matched"]["no_match"] == 1
