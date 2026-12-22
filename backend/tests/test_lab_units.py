import shutil
import subprocess
import uuid
from collections import Counter
from pathlib import Path

import pytest

from app.lab.audio import analyse_audio, fingerprint_distance, sniff_format
from app.lab.storage import LocalStorage
from app.lab.synthetic_conversations import generate
from app.lab.text_norm import is_code_switched, normalize_transcript, script_matches_language, scripts_used
from app.models.enums import Intent
from app.services.lab import safe_filename
from tests.audio_utils import wav_bytes

HAS_FFMPEG = shutil.which("ffmpeg") is not None


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("Kal BHEJ dena!!", "kal bhej dena"),
        ("कल भेज देना।", "कल भेज देना"),
        ("૨૫ તારીખે મોકલજો.", "25 તારીખે મોકલજો"),
        ("फ्लैट नंबर ३०२", "फ्लैट नंबर 302"),
        ("zero\u200bwidth  spaces", "zerowidth spaces"),
    ],
)
def test_normalize_transcript(raw: str, norm: str) -> None:
    assert normalize_transcript(raw) == norm


def test_code_switch_and_script_checks() -> None:
    assert is_code_switched("कल deliver कर देना")
    assert is_code_switched("કાલે deliver કરજો")
    assert not is_code_switched("Kal bhej dena")  # romanised Hindi is one script
    assert script_matches_language("કાલે મોકલજો", "gu")
    assert not script_matches_language("कल भेज देना", "gu")
    assert not script_matches_language("123", "hi")


def write(tmp: Path, name: str, data: bytes) -> Path:
    p = tmp / name
    p.write_bytes(data)
    return p


def test_valid_wav(tmp_path: Path) -> None:
    r = analyse_audio(write(tmp_path, "a.wav", wav_bytes()))
    assert r.status == "valid" and r.format == "wav" and r.sample_rate == 16000
    assert abs((r.duration_s or 0) - 1.5) < 0.05 and r.fingerprint


@pytest.mark.parametrize(
    ("kwargs", "problem"),
    [({"seconds": 0.1}, "Too short"), ({"silent": True}, "silent"), ({"seconds": 1.0, "rate": 4000}, "Sample rate")],
)
def test_invalid_audio(tmp_path: Path, kwargs: dict, problem: str) -> None:  # type: ignore[type-arg]
    r = analyse_audio(write(tmp_path, "x.wav", wav_bytes(**kwargs)))
    assert r.status == "invalid" and any(problem in i for i in r.issues), r.issues


def test_telephone_band_is_a_note_not_a_problem(tmp_path: Path) -> None:
    r = analyse_audio(write(tmp_path, "t.wav", wav_bytes(rate=8000)))
    assert r.status == "valid" and any("Telephone-band" in n for n in r.notes)


def test_clipping_warning(tmp_path: Path) -> None:
    r = analyse_audio(write(tmp_path, "c.wav", wav_bytes(amp=3.0)))
    assert r.status == "warning" and any("Clipping" in w for w in r.warnings)


def test_corrupt_and_non_audio(tmp_path: Path) -> None:
    r = analyse_audio(write(tmp_path, "bad.wav", b"RIFF\x00\x00\x00\x00WAVEjunkjunkjunk"))
    assert r.status == "invalid" and r.issues == ["File is corrupted or unreadable"]
    assert analyse_audio(write(tmp_path, "t.wav", b"hello this is text")).issues[0].startswith("Not a supported")


def test_sniffing() -> None:
    assert sniff_format(wav_bytes()[:16]) == "wav"
    assert sniff_format(b"fLaC" + b"\0" * 12) == "flac"
    assert sniff_format(b"OggS" + b"\0" * 12) == "ogg"
    assert sniff_format(b"ID3" + b"\0" * 13) == "mp3"
    assert sniff_format(b"MZ\x90\x00" + b"\0" * 12) is None  # a Windows .exe renamed to .wav


def test_fingerprint_ignores_volume_but_not_content(tmp_path: Path) -> None:
    a = analyse_audio(write(tmp_path, "a.wav", wav_bytes(amp=0.3)))
    b = analyse_audio(write(tmp_path, "b.wav", wav_bytes(amp=0.1)))
    c = analyse_audio(write(tmp_path, "c.wav", wav_bytes(wobble=7.0)))
    assert fingerprint_distance(a.fingerprint or "", b.fingerprint or "") < 0.1
    assert fingerprint_distance(a.fingerprint or "", c.fingerprint or "") > 0.2
    assert fingerprint_distance("x", "y") == 1.0


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_mp3_reencode_is_near_duplicate(tmp_path: Path) -> None:
    src = write(tmp_path, "a.wav", wav_bytes())
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(src),
            "-b:a",
            "64k",
            str(tmp_path / "a.mp3"),
        ],
        check=True,
    )
    a, m = analyse_audio(src), analyse_audio(tmp_path / "a.mp3")
    assert m.status == "valid" and m.codec == "mp3"
    assert fingerprint_distance(a.fingerprint or "", m.fingerprint or "") < 0.1


def test_storage_is_content_addressed_and_contained(tmp_path: Path) -> None:
    st = LocalStorage(tmp_path)
    b = uuid.uuid4()
    k1, h1 = st.put(b, "audio", b"abc", ".wav")
    k2, h2 = st.put(b, "audio", b"abc", ".wav")
    assert k1 == k2 and h1 == h2 and st.read(k1) == b"abc"
    assert k1.startswith(f"brands/{b}/audio/")
    with pytest.raises(ValueError):
        st.path_for("../../etc/passwd")
    with pytest.raises(ValueError):
        st.put(b, "../secrets", b"x")
    with pytest.raises(ValueError):
        st.put(b, "audio", b"x", ".w/../../x")


@pytest.mark.parametrize(
    ("name", "safe"),
    [("..\\..\\evil.wav", "evil.wav"), ("a/b/c.mp3", "c.mp3"), ("नमस्ते.wav", "नमस्ते.wav"), ("x<>|.wav", "x___.wav")],
)
def test_safe_filename(name: str, safe: str) -> None:
    assert safe_filename(name) == safe


def test_synthetic_conversations_cover_every_intent_and_language() -> None:
    recs = generate()
    assert {r["intent"] for r in recs} == {i.value for i in Intent}
    assert set(Counter(r["language"] for r in recs)) == {"hi", "en"}
    assert not any(scripts_used(r["text"]) & {"gujarati"} for r in recs)  # Gujarati is out of scope
    assert {r["split"] for r in recs} == {"train", "test"}
    assert all(script_matches_language(r["text"], r["language"]) for r in recs)
    assert all(is_code_switched(r["text"]) == r["code_switched"] for r in recs if r["style"].startswith("mix"))
    assert len({r["text"] for r in recs}) == len(recs)  # no duplicates
    assert generate() == recs  # deterministic
    hard = [r for r in recs if r["difficulty"] == "hard"]
    assert len(hard) >= 15
    resched = [r for r in recs if r["intent"] == "RESCHEDULE_DELIVERY"]
    assert all(r["slots"] for r in resched)  # every reschedule carries a date slot


def test_storage_works_in_very_deep_folders(tmp_path: Path) -> None:
    deep = tmp_path
    for i in range(12):
        deep = deep / f"a-very-long-folder-name-number-{i:02d}"
    assert len(str(deep)) > 300  # far beyond the classic Windows 260-character limit
    st = LocalStorage(deep)
    key, _ = st.put(uuid.uuid4(), "audio", wav_bytes(), ".wav")
    assert st.read(key) == wav_bytes()
    assert analyse_audio(st.path_for(key)).status == "valid"  # ffprobe/ffmpeg handle the long path too
