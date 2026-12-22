"""Phase 9: the simulated calling-day load test runs end to end without errors."""

from pathlib import Path

from app.lab.loadtest import run_day


async def test_small_simulated_day(tmp_path: Path) -> None:
    r = await run_day(30, tick_minutes=10, db_dir=tmp_path)
    assert r["ndrs_ingested"] == 30 and r["enrolled"] == 30 and r["errors"] == 0
    assert r["attempts"] >= 30 and r["answered"] > 0
    assert sum(r["ndr_status_end_of_day"].values()) == 30
    assert "queued" not in r["ndr_status_end_of_day"] or r["task_status_end_of_day"].get("pending", 0) > 0
    assert r["processing"]["peak_rss_mb"] > 0
