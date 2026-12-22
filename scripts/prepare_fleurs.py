"""Build a small benchmark manifest from Google FLEURS (CC-BY-4.0): Hindi and English test sets.

FLEURS is read speech (people reading Wikipedia sentences), not phone conversations, so it is a *baseline*: real NDR
calls will be harder (8 kHz, noise, code-switching, short replies). The benchmark adds telephone/noise conditions
to narrow that gap, but only consented real call audio can measure the real thing.

Safety: downloads only data files (test transcripts TSV + test audio archive) with huggingface_hub and reads them
locally. It does NOT run the dataset's remote loading script.
Download size (test split audio): hi ~249 MB, en ~290 MB. (Gujarati is out of scope since 2026-12-22.)

Usage:
    pip install huggingface_hub
    python scripts/prepare_fleurs.py --out data/fleurs --per-language 100

Licence: CC-BY-4.0 (https://huggingface.co/datasets/google/fleurs). Attribution: Google, FLEURS (Conneau et al., 2022).
"""

import argparse
import csv
import struct
import json
import tarfile
from pathlib import Path

CONFIGS = {"hi": "hi_in", "en": "en_us"}
REPO = "google/fleurs"


def read_tsv(path: Path) -> dict[str, dict[str, str]]:
    """FLEURS TSV: id, file_name, raw_transcription, transcription, words, num_samples, gender (no header)."""
    rows: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(r) >= 4:
                rows[r[1]] = {"id": r[0], "raw": r[2], "norm": r[3]}
    return rows


def wav_duration(data: bytes) -> float:
    """Duration from RIFF headers; works for PCM and 32-bit float WAV (FLEURS uses float, which `wave` rejects)."""
    pos, byte_rate, data_size = 12, 0, 0
    while pos + 8 <= len(data):
        cid, size = data[pos : pos + 4], struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        if cid == b"fmt ":
            byte_rate = struct.unpack("<I", data[pos + 16 : pos + 20])[0]
        elif cid == b"data":
            data_size = min(size, len(data) - pos - 8)
            break
        pos += 8 + size + (size & 1)
    return data_size / byte_rate if byte_rate else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--per-language", type=int, default=100)
    ap.add_argument("--languages", default="hi,en")
    a = ap.parse_args()

    from huggingface_hub import hf_hub_download  # type: ignore[import-not-found]

    (a.out / "audio").mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = [
        {
            "type": "header",
            "dataset_name": "fleurs-test",
            "version": 1,
            "license": "cc-by-4.0",
            "source_type": "licensed_public",
            "license_url": "https://huggingface.co/datasets/google/fleurs",
            "note": "Read speech baseline; not telephone conversations.",
        }
    ]
    for lang in a.languages.split(","):
        cfg = CONFIGS[lang]
        meta = read_tsv(Path(hf_hub_download(REPO, f"data/{cfg}/test.tsv", repo_type="dataset")))
        archive = hf_hub_download(REPO, f"data/{cfg}/audio/test.tar.gz", repo_type="dataset")
        n = 0
        with tarfile.open(archive, "r|gz") as tar:  # sequential read; member paths are never used on disk
            for member in tar:
                if n >= a.per_language:
                    break
                name = Path(member.name).name
                if not member.isfile() or name not in meta:
                    continue
                f = tar.extractfile(member)
                if f is None:
                    continue
                data = f.read()
                out_name = f"{lang}_{name}"
                (a.out / "audio" / out_name).write_bytes(data)
                duration = wav_duration(data)
                rows.append(
                    {
                        "id": f"{lang}-{meta[name]['id']}-{n}",
                        "audio_path": f"audio/{out_name}",
                        "text": meta[name]["raw"] or meta[name]["norm"],
                        "language": lang,
                        "code_switched": False,
                        "duration_s": round(duration, 2),
                    }
                )
                n += 1
        print(f"{lang}: {n} utterances")
    rows[0]["item_count"] = len(rows) - 1
    (a.out / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    print(f"Manifest: {a.out / 'manifest.jsonl'}")


if __name__ == "__main__":
    main()
