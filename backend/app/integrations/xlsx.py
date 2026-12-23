"""Minimal, dependency-free reader for the first sheet of an .xlsx file (courier reports exported from Excel).

Guards: the upload size is checked by the caller; here the unzipped size and the row count are capped so a crafted
file (zip bomb, millions of rows) cannot exhaust memory. Values come back as strings exactly as stored: dates stay
Excel serial numbers (see `excel_date`).
"""

import re
import zipfile
from datetime import UTC, datetime, timedelta
from io import BytesIO
from xml.etree import ElementTree as ET  # noqa: S405 - parses only the workbook's own XML parts, size-capped
from zoneinfo import ZoneInfo

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
MAX_UNZIPPED = 60 * 1024 * 1024
IST = ZoneInfo("Asia/Kolkata")
_REF = re.compile(r"[A-Z]+")


class XlsxError(ValueError):
    pass


def _col(ref: str) -> int:
    m = _REF.match(ref)
    if not m:
        raise XlsxError("bad cell reference")
    n = 0
    for ch in m.group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _parse(z: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        return ET.fromstring(z.read(name))  # noqa: S314 - size-capped part of the uploaded workbook
    except (KeyError, ET.ParseError) as exc:
        raise XlsxError(f"not a readable Excel file ({name})") from exc


def read_first_sheet(data: bytes, *, max_rows: int = 5001) -> list[list[str]]:
    """Rows of the first worksheet as lists of strings (row 1 = header). Raises XlsxError if unreadable."""
    try:
        z = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise XlsxError("not an .xlsx file") from exc
    if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
        raise XlsxError("file is too large once unzipped")
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in _parse(z, "xl/sharedStrings.xml").findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    wb = _parse(z, "xl/workbook.xml")
    rels = {r.get("Id"): r.get("Target") or "" for r in _parse(z, "xl/_rels/workbook.xml.rels")}
    sheets = wb.find("m:sheets", NS)
    if sheets is None or not len(sheets):
        raise XlsxError("the workbook has no sheets")
    target = rels.get(sheets[0].get(f"{{{NS['r']}}}id"), "").lstrip("/")
    target = target if target.startswith("xl/") else "xl/" + target
    rows: list[list[str]] = []
    for row in _parse(z, target).iter(f"{{{NS['m']}}}row"):
        vals: dict[int, str] = {}
        for c in row.findall("m:c", NS):
            typ, v = c.get("t"), c.find("m:v", NS)
            if typ == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            elif v is None or v.text is None:
                continue
            elif typ == "s":
                idx = int(v.text)
                val = shared[idx] if 0 <= idx < len(shared) else ""
            else:
                val = v.text
            vals[_col(c.get("r") or "A1")] = val.strip()
        if vals:
            rows.append([vals.get(i, "") for i in range(max(vals) + 1)])
            if len(rows) >= max_rows:
                break
    return rows


def excel_date(value: str, tz: ZoneInfo = IST) -> datetime | None:
    """Excel serial day number (e.g. '46379.33') or an ISO/Indian date string, written in local time (Indian
    couriers: IST) -> aware datetime in UTC."""
    v = (value or "").strip()
    if not v:
        return None
    try:
        serial = float(v)
        if 20_000 < serial < 80_000:  # 1954..2119: a plausible Excel date
            local = datetime(1899, 12, 30) + timedelta(days=serial)
            return local.replace(tzinfo=tz).astimezone(UTC)
        return None
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d-%m-%Y %H:%M", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v[:19], fmt).replace(tzinfo=tz).astimezone(UTC)
        except ValueError:
            continue
    return None
