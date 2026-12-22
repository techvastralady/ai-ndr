import io
import json
import shutil
import uuid
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.lab.bench import conditions as cond
from app.lab.bench.__main__ import main as bench_main
from app.lab.bench.engines import ASREngine, MockASR, MockTTS
from app.lab.bench.metrics import char_counts, edit_counts, latency_summary, percentile, summarize, wer, word_counts
from app.lab.bench.runner import load_manifest, run_asr, run_tts
from app.services.lab import seed_catalog
from tests.audio_utils import wav_bytes
from tests.conftest import Seed, login

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


# ------------------------------------------------------------------------------------------ metrics


def test_edit_counts_breakdown() -> None:
    c = edit_counts("a b c d".split(), "a x c".split())
    assert (c.substitutions, c.deletions, c.insertions, c.reference_length) == (1, 1, 0, 4)
    c = edit_counts("a b".split(), "a b c d".split())
    assert (c.insertions, c.rate()) == (2, 1.0)
    assert edit_counts([], []).rate() is None


def test_wer_uses_normalisation_and_corpus_level_sums() -> None:
    assert wer("Kal, BHEJ dena!", "kal bhej dena") == 0.0
    assert wer("कल भेज देना।", "कल भेज देना") == 0.0
    total = summarize([word_counts("a b c d e f g h i j", "a b c d e f g h i j"), word_counts("x", "y")])
    assert total.rate() == round(1 / 11, 4)  # corpus-level, not mean of per-utterance (0 and 1 -> 0.5)


def test_cer_counts_indic_vowel_signs() -> None:
    c = char_counts("भेज", "भेजा")  # one added vowel sign
    assert (c.insertions, c.reference_length) == (1, 3)


def test_latency_helpers() -> None:
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile([1, 2, 3, 4, 100], 95) == 100
    s = latency_summary([1.0, 1.0], [4.0, 4.0])
    assert s["rtf"] == 0.25 and s["p50_s"] == 1.0


# ------------------------------------------------------------------------------------------ conditions


@needs_ffmpeg
def test_noise_is_mixed_at_requested_snr(tmp_path: Path) -> None:
    p = tmp_path / "a.wav"
    p.write_bytes(wav_bytes(seconds=1.0, freq=800))
    pcm = cond.to_pcm16k(p)
    for snr in (10, 5):
        assert abs(cond.measured_snr_db(pcm, cond.add_noise(pcm, snr)) - snr) < 0.1


@needs_ffmpeg
def test_telephone_removes_high_frequencies(tmp_path: Path) -> None:
    import array
    import math

    def rms(b: bytes) -> float:
        s = array.array("h")
        s.frombytes(b)
        return math.sqrt(sum(v * v for v in s) / len(s))

    hi, lo = tmp_path / "hi.wav", tmp_path / "lo.wav"
    hi.write_bytes(wav_bytes(seconds=1.0, freq=5000, wobble=0.0001))
    lo.write_bytes(wav_bytes(seconds=1.0, freq=1000, wobble=0.0001))
    assert rms(cond.telephone(cond.to_pcm16k(hi))) < 0.05 * rms(cond.to_pcm16k(hi))  # 5 kHz gone
    assert rms(cond.telephone(cond.to_pcm16k(lo))) > 0.7 * rms(cond.to_pcm16k(lo))  # 1 kHz kept


@needs_ffmpeg
def test_every_condition_renders_16k_mono(tmp_path: Path) -> None:
    p = tmp_path / "a.wav"
    p.write_bytes(wav_bytes(seconds=0.8, rate=44100, channels=2))
    for c in cond.CONDITIONS:
        with wave.open(io.BytesIO(cond.render(p, c)), "rb") as w:
            assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
            assert abs(w.getnframes() / 16000 - 0.8) < 0.05
    with pytest.raises(ValueError):
        cond.render(p, "underwater")


# ------------------------------------------------------------------------------------------ runner


def make_manifest(tmp: Path) -> Path:
    rows: list[dict[str, Any]] = [
        {
            "type": "header",
            "dataset_name": "unit",
            "version": 1,
            "license": "brand-owned",
            "source_type": "synthetic",
            "item_count": 3,
        }
    ]
    for i, (text, lang, cs) in enumerate(
        [
            ("kal bhej dena aaj nahi", "hi", False),
            ("please deliver tomorrow", "en", False),
            ("कल deliver कर देना", "hi", True),
        ]
    ):
        (tmp / f"{i}.wav").write_bytes(wav_bytes(seconds=0.8 + i * 0.1, wobble=3 + i))
        rows.append({"id": str(i), "audio_path": f"{i}.wav", "text": text, "language": lang, "code_switched": cs})
    rows.append({"id": "no-text", "audio_path": "0.wav", "text": "", "language": "hi"})  # skipped
    m = tmp / "m.jsonl"
    m.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return m


@needs_ffmpeg
def test_asr_run_groups_and_details(tmp_path: Path) -> None:
    header, items = load_manifest(make_manifest(tmp_path))
    assert len(items) == 3 and header["manifest_sha256"]
    rep = run_asr(
        MockASR(drop_every=2), items, ["clean", "telephone"], dataset=header, details_path=tmp_path / "d.jsonl"
    )
    assert rep["is_mock"] is True and rep["task"] == "asr"
    g = rep["conditions"]["clean"]["groups"]
    assert set(g) == {"overall", "lang:hi", "lang:en", "code_switched"}
    # 5 + 3 + 4 reference words; dropping every 2nd word removes 2 + 1 + 2
    assert g["overall"]["wer"]["deletions"] == 5 and g["overall"]["wer"]["reference_length"] == 12
    assert g["lang:en"]["n"] == 1 and g["code_switched"]["n"] == 1
    assert rep["dataset"]["manifest_sha256"] == header["manifest_sha256"]
    details = [json.loads(x) for x in (tmp_path / "d.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(details) == 6 and {d["condition"] for d in details} == {"clean", "telephone"}


class ExplodingASR(ASREngine):
    """Passes the start-up smoke test, then crashes on every clip."""

    name = "exploding"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def transcribe(self, wav: bytes, language: str | None) -> str:
        self.calls += 1
        if self.calls == 1:
            return "ok"
        raise RuntimeError("model crashed")


class BrokenASR(ASREngine):
    name = "broken"

    def transcribe(self, wav: bytes, language: str | None) -> str:
        raise RuntimeError("model crashed")


@needs_ffmpeg
def test_failing_items_are_counted_not_fatal(tmp_path: Path) -> None:
    _, items = load_manifest(make_manifest(tmp_path))
    rep = run_asr(ExplodingASR(), items, ["clean"])
    assert rep["conditions"]["clean"]["failures"] == 3
    assert rep["conditions"]["clean"]["groups"]["overall"]["wer"]["rate"] == 1.0  # everything deleted


@needs_ffmpeg
def test_engine_broken_from_the_start_fails_fast(tmp_path: Path) -> None:
    _, items = load_manifest(make_manifest(tmp_path))
    with pytest.raises(RuntimeError, match="could not transcribe a test file"):
        run_asr(BrokenASR(), items, ["clean"])


@needs_ffmpeg
def test_tts_run_writes_audio_and_listening_sheet(tmp_path: Path) -> None:
    _, items = load_manifest(make_manifest(tmp_path))
    rep = run_tts(MockTTS(), items, judge=MockASR(), out_dir=tmp_path / "tts")
    assert set(rep["languages"]) == {"hi", "en"}
    hi = rep["languages"]["hi"]
    assert hi["n"] == 2 and hi["intelligibility_cer_clean"] == 0.0 and hi["latency"]["rtf"] is not None
    sheet = (tmp_path / "tts" / "listening_test.csv").read_text(encoding="utf-8").splitlines()
    assert sheet[0].startswith("id,language,text,file,naturalness_1_to_5") and len(sheet) == 4
    assert len(list((tmp_path / "tts" / "audio").glob("*.wav"))) == 3


@needs_ffmpeg
def test_cli_end_to_end(tmp_path: Path) -> None:
    m = make_manifest(tmp_path)
    out = tmp_path / "results" / "mock.json"
    assert (
        bench_main(["asr", "--engine", "mock-asr", "--manifest", str(m), "--conditions", "clean", "--out", str(out)])
        == 0
    )
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["conditions"]["clean"]["groups"]["overall"]["wer"]["rate"] == 0.0
    assert out.with_suffix(".details.jsonl").exists()
    with pytest.raises(SystemExit):
        bench_main(["asr", "--engine", "nope", "--manifest", str(m), "--out", str(out)])


# ------------------------------------------------------------------------------------------ API


def fake_report(model_id: str = "Systran/faster-whisper-small", mock: bool = False) -> dict[str, Any]:
    return {
        "report_version": 1,
        "run_id": str(uuid.uuid4()),
        "task": "asr",
        "is_mock": mock,
        "engine": {"engine": "faster-whisper", "model_id": model_id, "device": "cpu"},
        "dataset": {
            "dataset_name": "fleurs-test-hi",
            "license": "cc-by-4.0",
            "manifest_sha256": "a" * 64,
            "item_count": 50,
        },
        "hardware": {"cpu_threads": 16, "ram_gb": 13.3},
        "started_at": "2026-12-22T10:00:00+00:00",
        "duration_s": 120.5,
        "model_load_s": 3.1,
        "peak_ram_mb": 900.0,
        "conditions": {
            "clean": {
                "n": 50,
                "failures": 0,
                "latency": {"p50_s": 0.8, "p95_s": 1.4, "rtf": 0.31},
                "groups": {
                    "overall": {"wer": {"rate": 0.42}, "cer": {"rate": 0.18}, "n": 50},
                    "lang:hi": {"wer": {"rate": 0.42}, "cer": {"rate": 0.18}, "n": 50},
                },
            },
            "telephone": {
                "n": 50,
                "failures": 1,
                "latency": {"p50_s": 0.9, "p95_s": 1.6, "rtf": 0.35},
                "groups": {
                    "overall": {"wer": {"rate": 0.55}, "cer": {"rate": 0.25}, "n": 50},
                    "lang:hi": {"wer": {"rate": 0.55}, "cer": {"rate": 0.25}, "n": 50},
                },
            },
        },
    }


@pytest.fixture
async def catalog(app: FastAPI) -> None:
    async with app.state.session_factory() as s:
        await seed_catalog(s)
        await s.commit()


async def test_import_links_catalogue_and_extracts_headline(client: AsyncClient, seed: Seed, catalog: None) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/benchmarks"
    rep = fake_report()
    r = await client.post(base, headers=h, json={"report": rep, "notes": "first CPU run"})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["catalog_model_id"] is not None  # faster-whisper-small -> openai/whisper-small via alias
    hl = run["headline"]
    assert hl["wer_clean"] == 0.42 and hl["wer_telephone"] == 0.55 and hl["wer_hi_telephone"] == 0.55
    assert hl["rtf_clean"] == 0.31 and hl["failures"] == 1 and hl["peak_ram_mb"] == 900.0
    assert (await client.post(base, headers=h, json={"report": rep})).status_code == 409  # same run twice
    listed = (await client.get(f"{base}?task=asr", headers=h)).json()
    assert len(listed) == 1 and "report" not in listed[0]
    detail = (await client.get(f"{base}/{run['id']}", headers=h)).json()
    assert detail["report"]["run_id"] == rep["run_id"]


async def test_register_benchmark_as_model(client: AsyncClient, seed: Seed, catalog: None) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/benchmarks"
    run = (await client.post(base, headers=h, json={"report": fake_report()})).json()
    m = await client.post(f"{base}/{run['id']}/register", headers=h, json={"name": "asr-whisper-small"})
    assert m.status_code == 201, m.text
    mv = m.json()
    assert mv["task"] == "asr" and mv["commercial_use_allowed"] is True
    assert mv["metrics"]["wer_telephone"] == 0.55 and mv["metrics"]["benchmark_run_id"] == run["run_id"]
    assert mv["training_config"]["fine_tuned"] is False

    mock = (await client.post(base, headers=h, json={"report": fake_report(mock=True)})).json()
    assert mock["is_mock"] is True
    r = await client.post(f"{base}/{mock['id']}/register", headers=h, json={"name": "nope"})
    assert r.status_code == 400 and "Mock" in r.json()["error"]["message"]


async def test_bad_reports_rejected(client: AsyncClient, seed: Seed, catalog: None) -> None:
    h = await login(client, "admin-a@example.com")
    base = f"/brands/{seed.brand_a.id}/benchmarks"
    bad = fake_report()
    bad["report_version"] = 99
    assert (await client.post(base, headers=h, json={"report": bad})).status_code == 400
    unknown = fake_report(model_id="someone/unknown-model")
    run = (await client.post(base, headers=h, json={"report": unknown})).json()
    assert run["catalog_model_id"] is None
    r = await client.post(f"{base}/{run['id']}/register", headers=h, json={"name": "x" * 3})
    assert r.status_code == 400 and "catalogue" in r.json()["error"]["message"]
    tts_cat = (await client.get("/model-catalog?task=tts", headers=h)).json()[0]
    wrong = await client.post(base, headers=h, json={"report": fake_report(), "catalog_model_id": tts_cat["id"]})
    assert wrong.status_code == 400


async def test_benchmarks_are_brand_private(client: AsyncClient, seed: Seed, catalog: None) -> None:
    ha = await login(client, "admin-a@example.com")
    run = (
        await client.post(f"/brands/{seed.brand_a.id}/benchmarks", headers=ha, json={"report": fake_report()})
    ).json()
    hb = await login(client, "admin-b@example.com")
    assert (await client.get(f"/brands/{seed.brand_b.id}/benchmarks", headers=hb)).json() == []
    assert (await client.get(f"/brands/{seed.brand_b.id}/benchmarks/{run['id']}", headers=hb)).status_code == 404
