"""Run ASR / TTS benchmarks over a manifest and produce a self-describing JSON report.

Manifest format = the platform's dataset-version JSONL (header line + one item per line). External test sets
(e.g. FLEURS, prepared by scripts/prepare_fleurs.py) use the same format with an `audio_path` field.
"""

import hashlib
import io
import json
import platform
import time
import uuid
import wave
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.lab.bench import conditions as cond
from app.lab.bench.engines import ASREngine, TTSEngine
from app.lab.bench.metrics import EditCounts, MemorySampler, char_counts, latency_summary, summarize, word_counts
from app.lab.storage import fs_path

REPORT_VERSION = 1


@dataclass
class Item:
    id: str
    text: str
    language: str
    code_switched: bool
    audio: Path | None
    duration_s: float | None


def load_manifest(path: Path, audio_root: Path | None = None) -> tuple[dict[str, Any], list[Item]]:
    raw = path.read_bytes()
    header: dict[str, Any] = {}
    items: list[Item] = []
    for line in raw.decode("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("type") == "header":
            header = row
            continue
        audio = None
        if row.get("audio_path"):
            audio = Path(row["audio_path"])
            if not audio.is_absolute():
                audio = path.parent / audio
        elif row.get("audio_key") and audio_root:
            audio = audio_root / row["audio_key"]
        text = row.get("text") or ""
        if not text:
            continue
        items.append(
            Item(
                id=str(row.get("id") or len(items)),
                text=text,
                language=row.get("language") or "hi",
                code_switched=bool(row.get("code_switched")),
                audio=audio,
                duration_s=row.get("duration_s"),
            )
        )
    header["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    return header, items


def hardware() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu": platform.processor() or platform.machine(),
    }
    try:
        import psutil

        info |= {
            "cpu_cores": psutil.cpu_count(logical=False),
            "cpu_threads": psutil.cpu_count(),
            "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        }
    except ImportError:
        pass
    try:
        import torch

        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
            info["gpu_vram_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 2**30, 1)
    except ImportError:
        pass
    return info


def _wav_seconds(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav), "rb") as w:
        return w.getnframes() / w.getframerate()


def _rates(c: EditCounts) -> dict[str, Any]:
    return {
        "rate": c.rate(),
        "substitutions": c.substitutions,
        "deletions": c.deletions,
        "insertions": c.insertions,
        "reference_length": c.reference_length,
    }


def run_asr(
    engine: ASREngine,
    items: list[Item],
    conditions: list[str],
    *,
    limit: int | None = None,
    dataset: dict[str, Any] | None = None,
    details_path: Path | None = None,
) -> dict[str, Any]:
    items = [i for i in items if i.audio is not None][: limit or None]
    if not items:
        raise ValueError("No items with audio in the manifest")
    sampler = MemorySampler()
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    results: dict[str, Any] = {}
    details: list[dict[str, Any]] = []
    with sampler.measure():
        load_start = time.perf_counter()
        engine.load()
        load_s = time.perf_counter() - load_start
        _smoke_test(engine, items[0])
        for c in conditions:
            words: dict[str, list[EditCounts]] = defaultdict(list)
            chars: dict[str, list[EditCounts]] = defaultdict(list)
            latencies: list[float] = []
            durations: list[float] = []
            failures = 0
            for it in items:
                assert it.audio is not None
                wav = cond.render(it.audio, c)
                dur = _wav_seconds(wav)
                if engine.is_mock:
                    engine.expected = it.text  # type: ignore[attr-defined]
                start = time.perf_counter()
                try:
                    hyp = engine.transcribe(wav, it.language)
                except Exception as exc:  # noqa: BLE001 - one bad file must not kill the run
                    failures += 1
                    hyp = ""
                    details.append({"condition": c, "id": it.id, "error": f"{type(exc).__name__}: {exc}"[:300]})
                latencies.append(time.perf_counter() - start)
                durations.append(dur)
                wc, cc = word_counts(it.text, hyp), char_counts(it.text, hyp)
                groups = ["overall", f"lang:{it.language}"] + (["code_switched"] if it.code_switched else [])
                for g in groups:
                    words[g].append(wc)
                    chars[g].append(cc)
                details.append(
                    {
                        "condition": c,
                        "id": it.id,
                        "language": it.language,
                        "reference": it.text,
                        "hypothesis": hyp,
                        "wer": wc.rate(),
                        "cer": cc.rate(),
                    }
                )
            results[c] = {
                "n": len(items),
                "failures": failures,
                "groups": {
                    g: {"wer": _rates(summarize(words[g])), "cer": _rates(summarize(chars[g])), "n": len(words[g])}
                    for g in sorted(words)
                },
                "latency": latency_summary(latencies, durations),
                "audio_seconds": round(sum(durations), 2),
            }
    if details_path:
        try:
            _write_details(details_path, details)
        except OSError as exc:  # never lose the summary because the details file failed
            print(f"warning: details file not written ({exc})")
    return _report_asr(engine, dataset, started, t0, load_s, sampler, results)


def _write_details(details_path: Path, details: list[dict[str, Any]]) -> None:
    fs_path(details_path.resolve()).write_text(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in details) + "\n", encoding="utf-8"
    )


def _report_asr(
    engine: ASREngine,
    dataset: dict[str, Any] | None,
    started: datetime,
    t0: float,
    load_s: float,
    sampler: MemorySampler,
    results: dict[str, Any],
) -> dict[str, Any]:
    return _report(
        "asr",
        engine.info(),
        engine.is_mock,
        dataset or {},
        started,
        time.perf_counter() - t0,
        load_s,
        sampler.peak_mb,
        {"conditions": results},
    )


def _smoke_test(engine: ASREngine, item: Item) -> None:
    """Fail fast with the real error instead of recording hundreds of identical failures."""
    if engine.is_mock or item.audio is None:
        return
    try:
        engine.transcribe(cond.render(item.audio, "clean"), item.language)
    except Exception as exc:
        raise RuntimeError(f"{engine.name} could not transcribe a test file: {type(exc).__name__}: {exc}") from exc


def run_tts(
    engine: TTSEngine,
    items: list[Item],
    *,
    judge: ASREngine | None = None,
    limit: int | None = None,
    out_dir: Path | None = None,
    voice: str | None = None,
    dataset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Speed (latency, RTF, time-to-first-audio) + intelligibility via an ASR 'judge' (CER of ASR(TTS(text))).
    Naturalness needs humans: a listening sheet is written for a 1-5 rating panel."""
    items = items[: limit or None]
    if not items:
        raise ValueError("No text items in the manifest")
    sampler = MemorySampler()
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    if out_dir:
        fs_path((out_dir / "audio").resolve()).mkdir(parents=True, exist_ok=True)
    by_lang: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    sheet = ["id,language,text,file,naturalness_1_to_5,pronunciation_ok_yes_no,notes"]
    with sampler.measure():
        load_start = time.perf_counter()
        engine.load()
        if judge:
            judge.load()
        load_s = time.perf_counter() - load_start
        for it in items:
            start = time.perf_counter()
            wav, ttfa = engine.synthesize(it.text, it.language, voice)
            elapsed = time.perf_counter() - start
            dur = _wav_seconds(wav)
            g = by_lang[it.language]
            g["latency"].append(elapsed)
            g["duration"].append(dur)
            if ttfa is not None:
                g["ttfa"].append(ttfa)
            if out_dir:
                name = f"{it.language}_{uuid.uuid5(uuid.NAMESPACE_URL, it.id).hex[:10]}.wav"
                fs_path((out_dir / "audio" / name).resolve()).write_bytes(wav)
                text_csv = it.text.replace('"', '""')
                sheet.append(f'{it.id},{it.language},"{text_csv}",audio/{name},,,')
            if judge:
                tmp = (out_dir or Path(".")) / "_judge_tmp.wav"
                tmp.write_bytes(wav)
                for c in ("clean", "telephone"):
                    if judge.is_mock:
                        judge.expected = it.text  # type: ignore[attr-defined]
                    hyp = judge.transcribe(cond.render(tmp, c), it.language)
                    g[f"cer_{c}"].append(char_counts(it.text, hyp))
                tmp.unlink(missing_ok=True)
    languages: dict[str, Any] = {}
    for lang, g in by_lang.items():
        languages[lang] = {
            "n": len(g["latency"]),
            "latency": latency_summary(g["latency"], g["duration"]),
            "time_to_first_audio_p50_s": sorted(g["ttfa"])[len(g["ttfa"]) // 2] if g["ttfa"] else None,
            "intelligibility_cer_clean": summarize(g["cer_clean"]).rate() if judge else None,
            "intelligibility_cer_telephone": summarize(g["cer_telephone"]).rate() if judge else None,
        }
    if out_dir:
        fs_path((out_dir / "listening_test.csv").resolve()).write_text("\n".join(sheet) + "\n", encoding="utf-8")
    extra = {
        "languages": languages,
        "judge": judge.info() if judge else None,
        "naturalness": "not measured automatically: use listening_test.csv with native speakers",
    }
    return _report(
        "tts",
        engine.info(),
        engine.is_mock,
        dataset or {},
        started,
        time.perf_counter() - t0,
        load_s,
        sampler.peak_mb,
        extra,
    )


def _report(
    task: str,
    engine: dict[str, Any],
    is_mock: bool,
    dataset: dict[str, Any],
    started: datetime,
    total_s: float,
    load_s: float,
    peak_mb: float,
    body: dict[str, Any],
) -> dict[str, Any]:
    return {
        "report_version": REPORT_VERSION,
        "run_id": str(uuid.uuid4()),
        "task": task,
        "is_mock": is_mock,
        "engine": engine,
        "dataset": {
            k: dataset.get(k)
            for k in ("dataset_name", "version", "license", "source_type", "manifest_sha256", "item_count")
        },
        "hardware": hardware(),
        "started_at": started.isoformat(),
        "duration_s": round(total_s, 2),
        "model_load_s": round(load_s, 2),
        "peak_ram_mb": round(peak_mb, 1),
        **body,
    }
