from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.models import Campaign
from app.services.scheduler import in_window, next_window_open, validate_window

IST = ZoneInfo("Asia/Kolkata")


def camp(**kw: object) -> Campaign:
    c = Campaign(name="t", window_start="10:00", window_end="19:00", days_of_week=[0, 1, 2, 3, 4, 5])
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def ist(y: int, m: int, d: int, hh: int, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(UTC)


def test_window_boundaries() -> None:
    c = camp()
    assert not in_window(ist(2026, 12, 21, 9, 59), c, IST)
    assert in_window(ist(2026, 12, 21, 10, 0), c, IST)
    assert in_window(ist(2026, 12, 21, 18, 59), c, IST)
    assert not in_window(ist(2026, 12, 21, 19, 0), c, IST)
    assert not in_window(ist(2026, 12, 27, 12, 0), c, IST)  # Sunday


def test_next_window_rolls_to_next_allowed_day() -> None:
    c = camp()
    assert next_window_open(ist(2026, 12, 21, 20, 0), c, IST) == ist(2026, 12, 22, 10, 0)  # Mon night -> Tue
    assert next_window_open(ist(2026, 12, 26, 19, 30), c, IST) == ist(2026, 12, 28, 10, 0)  # Sat night -> Mon
    assert next_window_open(ist(2026, 12, 21, 7, 0), c, IST) == ist(2026, 12, 21, 10, 0)  # early morning same day
    now = ist(2026, 12, 21, 12, 0)
    assert next_window_open(now, c, IST) == now


def test_window_uses_brand_timezone() -> None:
    c = camp()
    noon_utc = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)  # 17:30 IST, 07:00 New York
    assert in_window(noon_utc, c, IST)
    assert not in_window(noon_utc, c, ZoneInfo("America/New_York"))


@pytest.mark.parametrize(("start", "end"), [("08:00", "12:00"), ("10:00", "21:30"), ("15:00", "11:00")])
def test_invalid_windows_rejected(start: str, end: str) -> None:
    with pytest.raises(ValueError):
        validate_window(start, end)


def test_widest_legal_window_ok() -> None:
    validate_window("09:00", "21:00")
