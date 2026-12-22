"""Benchmark command line.

  python -m app.lab.bench asr --engine faster-whisper --model Systran/faster-whisper-small \
      --manifest data/fleurs_test.jsonl --conditions clean,telephone,noisy_snr10 --limit 100 --out results/fw-small.json

  python -m app.lab.bench tts --engine indic-parler-tts --manifest ../datasets/synthetic/nlu_ndr_v1.jsonl \
      --judge-engine faster-whisper --judge-model Systran/faster-whisper-small --limit 30 --out results/parler.json

Model weights are downloaded by the engine libraries on first use. Results never include audio or transcripts of
private data in the JSON summary (per-item details go to a separate *.details.jsonl file that stays local).
"""

import argparse
import json
import sys
from pathlib import Path

from app.lab.bench.conditions import CONDITIONS
from app.lab.bench.engines import ASR_ENGINES, TTS_ENGINES
from app.lab.bench.runner import load_manifest, run_asr, run_tts
from app.lab.storage import fs_path


def _options(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs:
        k, _, v = p.partition("=")
        out[k] = v
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.lab.bench")
    ap.add_argument("task", choices=["asr", "tts"])
    ap.add_argument("--engine", required=True)
    ap.add_argument("--model", default="")
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--audio-root", type=Path, help="storage root for platform dataset manifests (audio_key)")
    ap.add_argument("--conditions", default="clean,telephone,noisy_snr10")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--language", choices=["hi", "en"], help="only items in this language")
    ap.add_argument("--judge-engine", help="ASR engine used to score TTS intelligibility")
    ap.add_argument("--judge-model", default="")
    ap.add_argument("--voice")
    ap.add_argument("--option", action="append", default=[], help="engine option key=value (repeatable)")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)

    header, items = load_manifest(a.manifest, a.audio_root)
    if a.language:
        items = [i for i in items if i.language == a.language]
    a.out = a.out.resolve()
    fs_path(a.out.parent).mkdir(parents=True, exist_ok=True)
    if a.task == "asr":
        if a.engine not in ASR_ENGINES:
            ap.error(f"unknown ASR engine; choose from {', '.join(ASR_ENGINES)}")
        conds = [c.strip() for c in a.conditions.split(",") if c.strip()]
        bad = [c for c in conds if c not in CONDITIONS]
        if bad:
            ap.error(f"unknown conditions {bad}; choose from {', '.join(CONDITIONS)}")
        engine = ASR_ENGINES[a.engine](a.model, **_options(a.option))
        report = run_asr(
            engine, items, conds, limit=a.limit, dataset=header, details_path=a.out.with_suffix(".details.jsonl")
        )
    else:
        if a.engine not in TTS_ENGINES:
            ap.error(f"unknown TTS engine; choose from {', '.join(TTS_ENGINES)}")
        judge = ASR_ENGINES[a.judge_engine](a.judge_model) if a.judge_engine else None
        tts = TTS_ENGINES[a.engine](a.model, **_options(a.option))
        report = run_tts(
            tts, items, judge=judge, limit=a.limit, out_dir=a.out.parent / a.out.stem, voice=a.voice, dataset=header
        )
    fs_path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Report written to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
