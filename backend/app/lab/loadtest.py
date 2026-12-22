"""Load tests (Phase 9). Every number they print is a measurement on the machine that ran them.

    python -m app.lab.loadtest day --ndrs 1000            # a simulated calling day through scheduler + database
    python -m app.lab.loadtest asr --concurrency 1,2,4    # Whisper latency with several calls at once (CPU)

`day` uses a throw-away SQLite database, synthetic NDRs and the `simulated` voice provider (mock audio, oracle ASR):
it measures the platform (queue, calling window, retries, agent, outcomes, database), not speech engines.
`asr` uses Windows' English voices for test sentences and the approved faster-whisper-small weights.
"""

import argparse
import asyncio
import json
import os
import platform
import statistics
import tempfile
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _rss_mb() -> float:
    import psutil

    return float(round(psutil.Process(os.getpid()).memory_info().rss / 2**20, 1))


# ---------------------------------------------------------------- simulated calling day
async def run_day(ndrs: int, *, tick_minutes: int = 2, db_dir: Path | None = None, seed: int = 7) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.core.config import Settings
    from app.db.base import Base
    from app.db.session import create_engine, create_session_factory, set_tenant
    from app.integrations.synthetic import generate_ndrs
    from app.models import Brand, CallAttempt, CallTask, Campaign, IntegrationConfig, NdrEvent
    from app.services import scheduler
    from app.services.ingest import ingest_ndrs
    from app.telephony.simulated import SimulatedVoiceProvider

    tmp = Path(tempfile.mkdtemp(dir=db_dir))
    settings = Settings(database_url=f"sqlite+aiosqlite:///{(tmp / 'load.db').as_posix()}", app_profile="free_dev")
    engine = create_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(engine)

    day = datetime.now(IST).date() + timedelta(days=1)
    if day.weekday() == 6:
        day += timedelta(days=1)

    def at(h: int, m: int = 0) -> datetime:
        return datetime(day.year, day.month, day.day, h, m, tzinfo=IST).astimezone(UTC)

    async with factory() as s:
        await set_tenant(s, None, bypass=True)
        brand = Brand(name="Load Test Brand", slug="load-test")
        s.add(brand)
        await s.flush()
        await set_tenant(s, brand.id)
        s.add(
            IntegrationConfig(
                brand_id=brand.id, provider="mock", name="Mock courier", settings={"default_for_actions": True}
            )
        )
        camp = Campaign(
            brand_id=brand.id,
            name="Load test",
            status="active",
            window_start="10:00",
            window_end="19:00",
            max_attempts=3,
            retry_interval_minutes=120,
            max_concurrent_calls=50,
            daily_call_cap=5000,
        )
        s.add(camp)
        await s.commit()
        t0 = time.perf_counter()
        res = await ingest_ndrs(
            s, brand.id, generate_ndrs(ndrs, seed=seed, now=at(9, 30)), source="mock", now=at(9, 30)
        )
        await s.commit()
        ingest_s = time.perf_counter() - t0
        brand_id, camp_id = brand.id, camp.id

    provider = SimulatedVoiceProvider()
    cpu0, wall0 = time.process_time(), time.perf_counter()
    peak = _rss_mb()
    errors: list[str] = []
    per_hour: Counter[int] = Counter()
    tick_ms: list[float] = []
    now = at(10, 0)
    while now < at(19, 0):
        t = time.perf_counter()
        async with factory() as s:
            await set_tenant(s, brand_id)
            c = await s.get(Campaign, camp_id)
            assert c is not None
            try:
                rep = await scheduler.run_campaign_tick(s, settings, c, provider, now=now)
                per_hour[now.astimezone(IST).hour] += rep.claimed
            except Exception as exc:  # noqa: BLE001 - a load test records failures instead of stopping
                errors.append(f"{now.isoformat()}: {type(exc).__name__}: {exc}"[:300])
        tick_ms.append((time.perf_counter() - t) * 1000)
        peak = max(peak, _rss_mb())
        now += timedelta(minutes=tick_minutes)
    wall, cpu = time.perf_counter() - wall0, time.process_time() - cpu0

    async with factory() as s:
        await set_tenant(s, brand_id)
        attempts = (await s.execute(select(CallAttempt))).scalars().all()
        ndr_status = Counter((await s.execute(select(NdrEvent.status))).scalars().all())
        task_status = Counter((await s.execute(select(CallTask.status))).scalars().all())
        ndr_count = await s.scalar(select(func.count()).select_from(NdrEvent))
    await engine.dispose()
    answered = [a for a in attempts if a.status == "answered"]
    db_mb = round((tmp / "load.db").stat().st_size / 2**20, 2)
    return {
        "test": "simulated calling day",
        "machine": {"platform": platform.platform(), "cpu": platform.processor(), "cpu_threads": os.cpu_count()},
        "database": "SQLite (throw-away file)",
        "ndrs_ingested": res.created,
        "ndrs_in_db": ndr_count,
        "enrolled": res.enrolled,
        "ingest_seconds": round(ingest_s, 2),
        "calling_window": "10:00-19:00 IST",
        "tick_minutes": tick_minutes,
        "ticks": len(tick_ms),
        "attempts": len(attempts),
        "answered": len(answered),
        "answer_rate": round(len(answered) / len(attempts), 3) if attempts else None,
        "outcomes": dict(Counter(a.outcome for a in answered if a.outcome).most_common()),
        "attempts_per_hour_ist": dict(sorted(per_hour.items())),
        "ndr_status_end_of_day": dict(ndr_status),
        "task_status_end_of_day": dict(task_status),
        "errors": len(errors),
        "error_samples": errors[:5],
        "processing": {
            "wall_seconds": round(wall, 1),
            "cpu_seconds": round(cpu, 1),
            "ms_per_attempt": round(1000 * wall / len(attempts), 1) if attempts else None,
            "slowest_tick_ms": round(max(tick_ms), 1) if tick_ms else None,
            "peak_rss_mb": peak,
            "db_size_mb": db_mb,
        },
        "note": "Mock audio + oracle ASR: measures the platform, not speech engines. Simulated time: a 9-hour day "
        "runs in the wall time shown; it does not model call durations overlapping in real time.",
    }


# ---------------------------------------------------------------- ASR under concurrency
SENTENCES = [
    "yes speaking",
    "please deliver it tomorrow",
    "not tomorrow, deliver on friday please",
    "yes that's right",
    "I don't want it anymore",
    "I'm in a meeting, call me in the evening",
    "the address is wrong, my flat is 1204",
    "yes, cancel it",
    "wait, deliver it on thursday",
    "my brother will take it",
    "no one came to my house",
    "can I pay online instead",
]


def _drive(model: Any, audio: list[Any], jobs: list[int], parallel: int) -> tuple[list[float], float]:
    """Run `jobs` through the model from `parallel` threads; returns per-request latencies and wall time."""
    lat: list[float] = []
    lock = threading.Lock()

    def worker() -> None:
        while True:
            with lock:
                if not jobs:
                    return
                i = jobs.pop()
            t0 = time.perf_counter()
            segs, _ = model.transcribe(
                audio[i],
                language="en",
                beam_size=1,
                temperature=0.0,
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            " ".join(seg.text for seg in segs)  # decoding happens lazily while iterating
            with lock:
                lat.append(time.perf_counter() - t0)

    t0 = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(parallel)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return lat, time.perf_counter() - t0


def run_asr(levels: list[int], *, repeats: int = 2, cpu_threads: int = 8) -> dict[str, Any]:
    import psutil
    from faster_whisper import WhisperModel

    from app.voice.audio import phone_line
    from app.voice.services import SapiTTS

    tts = SapiTTS("Microsoft Zira Desktop")
    clips = [phone_line(tts.synthesize(t, "en")) for t in SENTENCES]
    audio = [c.pcm.astype("float32") / 32768.0 for c in clips]
    results = []
    for c in levels:
        model = WhisperModel(
            "Systran/faster-whisper-small",
            device="cpu",
            compute_type="int8",
            cpu_threads=max(1, cpu_threads // c),
            num_workers=c,
        )
        model.transcribe(audio[0], language="en", beam_size=1)  # warm-up
        jobs = [i % len(audio) for i in range(len(audio) * repeats)]
        psutil.cpu_percent(None)
        lat, wall = _drive(model, audio, jobs, c)
        cpu = psutil.cpu_percent(None)
        lat.sort()
        results.append(
            {
                "parallel_calls": c,
                "requests": len(lat),
                "wall_s": round(wall, 2),
                "throughput_req_per_s": round(len(lat) / wall, 2),
                "latency_s": {
                    "p50": round(statistics.median(lat), 2),
                    "p95": round(lat[int(0.95 * (len(lat) - 1))], 2),
                    "max": round(lat[-1], 2),
                },
                "cpu_percent_avg": cpu,
                "rss_mb": _rss_mb(),
            }
        )
        del model
    return {
        "test": "Whisper small int8 on CPU, several calls at once",
        "machine": {"platform": platform.platform(), "cpu": platform.processor(), "cpu_threads": os.cpu_count()},
        "clips": {
            "count": len(clips),
            "avg_seconds": round(sum(c.seconds for c in clips) / len(clips), 2),
            "source": "Windows Zira voice, English, through a simulated 8 kHz phone line",
        },
        "levels": results,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("day")
    d.add_argument("--ndrs", type=int, default=1000)
    d.add_argument("--tick-minutes", type=int, default=2)
    a = sub.add_parser("asr")
    a.add_argument("--concurrency", default="1,2,4")
    a.add_argument("--repeats", type=int, default=2)
    for p in (d, a):
        p.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.cmd == "day":
        report = asyncio.run(run_day(args.ndrs, tick_minutes=args.tick_minutes))
    else:
        report = run_asr([int(x) for x in args.concurrency.split(",")], repeats=args.repeats)
    report["measured_at"] = datetime.now(UTC).isoformat()
    text = json.dumps(report, indent=1, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
