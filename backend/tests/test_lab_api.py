import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.services.lab import seed_catalog
from tests.audio_utils import wav_bytes
from tests.conftest import Seed, login

ADMIN = "admin-a@example.com"


async def mk_dataset(client: AsyncClient, h: dict[str, str], brand: uuid.UUID, **kw: Any) -> str:
    body = {
        "name": "Test set",
        "task": "asr",
        "source_type": "synthetic",
        "license": "brand-owned",
        "languages": ["hi"],
        **kw,
    }
    r = await client.post(f"/brands/{brand}/datasets", headers=h, json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def upload(
    client: AsyncClient, h: dict[str, str], brand: uuid.UUID, did: str, data: bytes, name: str = "a.wav", **form: str
) -> dict[str, Any]:
    r = await client.post(
        f"/brands/{brand}/datasets/{did}/items/audio", headers=h, files={"file": (name, data, "audio/wav")}, data=form
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


@pytest.fixture
async def catalog(app: FastAPI) -> dict[str, str]:
    async with app.state.session_factory() as s:
        await seed_catalog(s)
        await s.commit()
    return {}


async def test_only_lab_managers_can_use_the_lab(client: AsyncClient, seed: Seed) -> None:
    for email in ("ops-a@example.com", "agent-a@example.com", "analyst-a@example.com"):
        h = await login(client, email)
        assert (await client.get(f"/brands/{seed.brand_a.id}/datasets", headers=h)).status_code == 403


async def test_dataset_licence_must_be_known(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    r = await client.post(
        f"/brands/{seed.brand_a.id}/datasets",
        headers=h,
        json={"name": "x" * 3, "task": "asr", "source_type": "synthetic", "license": "whatever"},
    )
    assert r.status_code == 400
    nc = await mk_dataset(client, h, seed.brand_a.id, license="cc-by-nc-4.0")
    sets = (await client.get(f"/brands/{seed.brand_a.id}/datasets", headers=h)).json()
    assert next(d for d in sets if d["id"] == nc)["commercial_use_allowed"] is False


async def test_upload_validation_and_duplicates(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a)
    ok = await upload(client, h, a, did, wav_bytes(), transcript="कल भेज देना", language="hi", speaker_label="s1")
    assert ok["status"] == "valid" and ok["transcript_normalized"] == "कल भेज देना"
    same = await upload(client, h, a, did, wav_bytes(), name="copy.wav", transcript="x", language="hi")
    assert same["status"] == "duplicate" and same["duplicate_of_id"] == ok["id"]
    quieter = await upload(client, h, a, did, wav_bytes(amp=0.1), name="quiet.wav", transcript="x", language="hi")
    assert quieter["status"] == "duplicate" and any("Near-duplicate" in n for n in quieter["issues"]["notes"])
    other = await upload(
        client, h, a, did, wav_bytes(wobble=7.0), name="b.wav", transcript="kal bhej do", language="hi"
    )
    assert other["status"] == "valid"
    no_text = await upload(client, h, a, did, wav_bytes(wobble=11.0), name="c.wav")
    assert no_text["status"] == "warning" and "Transcript missing" in no_text["issues"]["warnings"][0]
    wrong_script = await upload(
        client, h, a, did, wav_bytes(wobble=13.0), name="d.wav", transcript="કાલે", language="hi"
    )
    assert wrong_script["status"] == "warning"
    bad = await upload(client, h, a, did, b"RIFF\x00\x00\x00\x00WAVEjunkjunk", name="bad.wav")
    assert bad["status"] == "invalid"
    r = await client.post(
        f"/brands/{a}/datasets/{did}/items/audio", headers=h, files={"file": ("notes.txt", b"hello", "text/plain")}
    )
    assert r.status_code == 400
    r = await client.post(
        f"/brands/{a}/datasets/{did}/items/audio",
        headers=h,
        files={"file": ("evil.wav", b"MZ\x90\x00" + b"\0" * 100, "audio/wav")},
    )
    assert r.status_code == 400  # renamed executable


async def test_audio_download_is_scoped(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a)
    data = wav_bytes()
    item = await upload(client, h, a, did, data, transcript="x", language="hi")
    r = await client.get(f"/brands/{a}/datasets/{did}/items/{item['id']}/audio", headers=h)
    assert r.status_code == 200 and r.content == data and r.headers["content-type"] == "audio/wav"
    hb = await login(client, "admin-b@example.com")
    r = await client.get(f"/brands/{seed.brand_b.id}/datasets/{did}/items/{item['id']}/audio", headers=hb)
    assert r.status_code == 404


async def test_bulk_upload_with_manifest(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a)
    manifest = (
        "filename,transcript,language,speaker_label,split\n"
        "one.wav,kal bhej do,hi,s1,train\ntwo.wav,please deliver tomorrow,en,s2,test\n"
    )
    files = [
        ("files", ("one.wav", wav_bytes(), "audio/wav")),
        ("files", ("two.wav", wav_bytes(wobble=7.0), "audio/wav")),
        ("files", ("three.txt", b"nope", "text/plain")),
        ("manifest", ("m.csv", manifest.encode(), "text/csv")),
    ]
    r = await client.post(f"/brands/{a}/datasets/{did}/items/bulk", headers=h, files=files)
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["uploaded"] == 2 and rep["by_status"] == {"valid": 2} and rep["rejected"][0]["filename"] == "three.txt"
    items = {
        i["original_filename"]: i for i in (await client.get(f"/brands/{a}/datasets/{did}/items", headers=h)).json()
    }
    assert items["two.wav"]["language"] == "en" and items["two.wav"]["split"] == "test"


async def test_version_is_immutable_and_hash_verified(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a)
    i1 = await upload(client, h, a, did, wav_bytes(), transcript="kal bhej do", language="hi")
    await upload(client, h, a, did, wav_bytes(wobble=7.0), name="b.wav", transcript="parso bhejna", language="hi")
    await upload(client, h, a, did, wav_bytes(wobble=9.0), name="c.wav")  # no transcript -> left out
    v1 = (await client.post(f"/brands/{a}/datasets/{did}/versions", headers=h, json={"notes": "first"})).json()
    assert v1["version"] == 1 and v1["item_count"] == 2 and v1["stats"]["left_out"] == 1
    m1 = await client.get(f"/brands/{a}/datasets/{did}/versions/{v1['id']}/manifest", headers=h)
    assert hashlib.sha256(m1.content).hexdigest() == v1["manifest_sha256"] == m1.headers["x-manifest-sha256"]
    header, *lines = [json.loads(x) for x in m1.text.strip().split("\n")]
    assert header["version"] == 1 and len(lines) == 2 and {x["text"] for x in lines} == {"kal bhej do", "parso bhejna"}

    # Excluding an item and adding another changes nothing in v1; v2 reflects the new state.
    await client.patch(f"/brands/{a}/datasets/{did}/items/{i1['id']}", headers=h, json={"excluded": True})
    await upload(client, h, a, did, wav_bytes(wobble=11.0), name="d.wav", transcript="aaj nahi", language="hi")
    v2 = (await client.post(f"/brands/{a}/datasets/{did}/versions", headers=h, json={})).json()
    assert v2["version"] == 2 and v2["item_count"] == 2
    again = await client.get(f"/brands/{a}/datasets/{did}/versions/{v1['id']}/manifest", headers=h)
    assert again.content == m1.content
    restored = await client.patch(f"/brands/{a}/datasets/{did}/items/{i1['id']}", headers=h, json={"excluded": False})
    assert restored.json()["status"] == "valid"


async def test_empty_dataset_cannot_be_versioned(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    did = await mk_dataset(client, h, seed.brand_a.id)
    r = await client.post(f"/brands/{seed.brand_a.id}/datasets/{did}/versions", headers=h, json={})
    assert r.status_code == 400 and "No usable items" in r.json()["error"]["message"]


def consent(speaker: str, *scopes: str, **kw: Any) -> dict[str, Any]:
    return {
        "speaker_label": speaker,
        "scopes": list(scopes),
        "granted_by_name": f"Speaker {speaker}",
        "evidence": "Signed consent form, scanned copy in brand records",
        "granted_at": datetime.now(UTC).isoformat(),
        **kw,
    }


async def test_consent_gates_for_recorded_voices(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a, source_type="recorded_with_consent", license="consented-recordings")
    await upload(client, h, a, did, wav_bytes(), transcript="kal", language="hi", speaker_label="priya")
    await upload(client, h, a, did, wav_bytes(wobble=7.0), name="b.wav", transcript="parso", language="hi")
    base = f"/brands/{a}/datasets/{did}"
    ready = (await client.get(f"{base}/readiness", headers=h)).json()
    assert not ready["ready"]
    msg = " ".join(ready["problems"])
    assert "no speaker label" in msg and "'priya' has no active consent" in msg
    assert (await client.post(f"{base}/versions", headers=h, json={})).status_code == 400

    items = (await client.get(f"{base}/items", headers=h)).json()
    unlabeled = next(i for i in items if not i["speaker_label"])
    await client.patch(f"{base}/items/{unlabeled['id']}", headers=h, json={"speaker_label": "amit"})
    c1 = (await client.post(f"{base}/consents", headers=h, json=consent("priya", "recording", "training"))).json()
    await client.post(f"{base}/consents", headers=h, json=consent("amit", "recording", "training", "commercial_use"))
    v = await client.post(f"{base}/versions", headers=h, json={})
    assert v.status_code == 201
    assert v.json()["commercial_use_allowed"] is False  # priya did not allow commercial use

    await client.post(f"{base}/consents/{c1['id']}/revoke", headers=h)
    r = await client.post(f"{base}/versions", headers=h, json={})
    assert r.status_code == 400 and "priya" in r.json()["error"]["message"]

    expired = consent(
        "priya",
        "recording",
        "training",
        "commercial_use",
        granted_at=(datetime.now(UTC) - timedelta(days=30)).isoformat(),
        expires_at=(datetime.now(UTC) - timedelta(days=1)).isoformat(),
    )
    await client.post(f"{base}/consents", headers=h, json=expired)
    assert (await client.post(f"{base}/versions", headers=h, json={})).status_code == 400


async def test_tts_needs_voice_cloning_consent(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(
        client, h, a, task="tts", source_type="recorded_with_consent", license="consented-recordings"
    )
    await upload(client, h, a, did, wav_bytes(), transcript="namaste", language="hi", speaker_label="voice1")
    base = f"/brands/{a}/datasets/{did}"
    await client.post(f"{base}/consents", headers=h, json=consent("voice1", "recording", "training"))
    r = await client.post(f"{base}/versions", headers=h, json={})
    assert r.status_code == 400 and "voice_cloning" in r.json()["error"]["message"]
    await client.post(f"{base}/consents", headers=h, json=consent("voice1", "voice_cloning", "commercial_use"))
    assert (await client.post(f"{base}/versions", headers=h, json={})).status_code == 201


async def test_customer_call_audio_blocked_without_approval(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a, source_type="customer_calls", license="brand-owned")
    await upload(client, h, a, did, wav_bytes(), transcript="kal", language="hi", speaker_label="c1")
    await client.post(
        f"/brands/{a}/datasets/{did}/consents", headers=h, json=consent("c1", "recording", "training", "commercial_use")
    )
    r = await client.post(f"/brands/{a}/datasets/{did}/versions", headers=h, json={})
    assert r.status_code == 400 and "owner approval" in r.json()["error"]["message"]


async def test_licensed_public_needs_licence_url(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a, source_type="licensed_public", license="cc-by-4.0")
    await upload(client, h, a, did, wav_bytes(), transcript="kal", language="hi")
    r = await client.post(f"/brands/{a}/datasets/{did}/versions", headers=h, json={})
    assert r.status_code == 400 and "licence URL" in r.json()["error"]["message"]


async def test_text_items_for_nlu(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    did = await mk_dataset(client, h, a, task="nlu")
    r = await client.post(
        f"/brands/{a}/datasets/{did}/items/text",
        headers=h,
        json={
            "items": [
                {"text": "Kal bhej dena", "language": "hi", "label": "RESCHEDULE_DELIVERY", "slots": {"day_offset": 1}},
                {"text": "कल deliver कर देना", "language": "hi", "label": "RESCHEDULE_DELIVERY"},
                {"text": "no label here", "language": "en"},
            ]
        },
    )
    assert r.json()["by_status"] == {"valid": 2, "invalid": 1}
    items = (await client.get(f"/brands/{a}/datasets/{did}/items", headers=h)).json()
    assert sum(i["code_switched"] for i in items) == 1
    r = await client.post(
        f"/brands/{a}/datasets/{did}/items/audio", headers=h, files={"file": ("a.wav", wav_bytes(), "audio/wav")}
    )
    assert r.status_code == 400  # NLU datasets are text-only


async def test_synthetic_nlu_dataset(client: AsyncClient, seed: Seed) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    v = (await client.post(f"/brands/{a}/datasets/synthetic-nlu", headers=h)).json()
    assert v["item_count"] == 149 and len(v["stats"]["labels"]) == 10
    assert set(v["stats"]["languages"]) == {"hi", "en"} and v["stats"]["code_switched"] > 0
    summary = (await client.get(f"/brands/{a}/lab/summary", headers=h)).json()
    assert summary["datasets"] == 1 and summary["versions"] == 1 and summary["text_items_by_language"]["en"] > 0


async def test_model_registry_rules(client: AsyncClient, seed: Seed, catalog: dict[str, str]) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    cat = (await client.get("/model-catalog?task=nlu", headers=h)).json()
    qwen = next(m for m in cat if m["name"] == "Qwen3.5 4B")
    sarvam = next(m for m in cat if m["name"] == "Sarvam-1")
    assert qwen["commercial_use"] == "yes" and sarvam["verdict"] == "rejected"
    dv = (await client.post(f"/brands/{a}/datasets/synthetic-nlu", headers=h)).json()
    base = f"/brands/{a}/models"
    sha = "a" * 64

    m1 = (
        await client.post(
            base,
            headers=h,
            json={
                "name": "ndr-intent",
                "task": "nlu",
                "base_model_id": qwen["id"],
                "dataset_version_id": dv["id"],
                "checkpoint_uri": "file://checkpoints/ndr-intent-v1",
                "checkpoint_sha256": sha,
            },
        )
    ).json()
    assert m1["version"] == 1 and m1["commercial_use_allowed"] is True and m1["status"] == "candidate"
    dup = await client.post(
        base,
        headers=h,
        json={
            "name": "ndr-intent",
            "task": "nlu",
            "base_model_id": qwen["id"],
            "checkpoint_uri": "file://checkpoints/ndr-intent-v1",
            "checkpoint_sha256": sha,
        },
    )
    assert dup.status_code == 409  # never overwrite a registered checkpoint
    nosha = await client.post(base, headers=h, json={"name": "x" * 3, "task": "nlu", "checkpoint_uri": "file://y"})
    assert nosha.status_code == 400
    wrong_task = await client.post(base, headers=h, json={"name": "x" * 3, "task": "asr", "base_model_id": qwen["id"]})
    assert wrong_task.status_code == 400

    st = f"{base}/{m1['id']}/status"
    assert (await client.post(st, headers=h, json={"status": "production"})).status_code == 400  # must stage first
    assert (await client.post(st, headers=h, json={"status": "staging"})).status_code == 200
    r = await client.post(st, headers=h, json={"status": "production"})
    assert r.status_code == 400 and "metrics" in r.json()["error"]["message"]

    m2 = (
        await client.post(
            base,
            headers=h,
            json={
                "name": "ndr-intent",
                "task": "nlu",
                "base_model_id": qwen["id"],
                "dataset_version_id": dv["id"],
                "metrics": {"intent_accuracy": 0.91, "eval_set": "synthetic test"},
            },
        )
    ).json()
    assert m2["version"] == 2
    await client.post(f"{base}/{m2['id']}/status", headers=h, json={"status": "staging"})
    assert (await client.post(f"{base}/{m2['id']}/status", headers=h, json={"status": "production"})).status_code == 200
    m3 = (
        await client.post(
            base,
            headers=h,
            json={
                "name": "ndr-intent",
                "task": "nlu",
                "base_model_id": qwen["id"],
                "metrics": {"intent_accuracy": 0.93},
            },
        )
    ).json()
    await client.post(f"{base}/{m3['id']}/status", headers=h, json={"status": "staging"})
    await client.post(f"{base}/{m3['id']}/status", headers=h, json={"status": "production"})
    models = {m["version"]: m for m in (await client.get(f"{base}?task=nlu", headers=h)).json()}
    assert models[3]["status"] == "production" and models[2]["status"] == "retired"
    retired_back = await client.post(f"{base}/{m2['id']}/status", headers=h, json={"status": "production"})
    assert retired_back.status_code == 400


async def test_non_commercial_inputs_block_production(client: AsyncClient, seed: Seed, catalog: dict[str, str]) -> None:
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    sarvam = next(m for m in (await client.get("/model-catalog?task=nlu", headers=h)).json() if m["name"] == "Sarvam-1")
    m = (
        await client.post(
            f"/brands/{a}/models",
            headers=h,
            json={"name": "nc", "task": "nlu", "base_model_id": sarvam["id"], "metrics": {"intent_accuracy": 0.99}},
        )
    ).json()
    assert m["commercial_use_allowed"] is False and "non-commercial" in m["license_notes"]
    await client.post(f"/brands/{a}/models/{m['id']}/status", headers=h, json={"status": "staging"})
    r = await client.post(f"/brands/{a}/models/{m['id']}/status", headers=h, json={"status": "production"})
    assert r.status_code == 400 and "commercial" in r.json()["error"]["message"]

    did = await mk_dataset(client, h, a, task="nlu", license="cc-by-nc-4.0")
    await client.post(
        f"/brands/{a}/datasets/{did}/items/text",
        headers=h,
        json={"items": [{"text": "kal bhej do", "language": "hi", "label": "RESCHEDULE_DELIVERY"}]},
    )
    dv = (await client.post(f"/brands/{a}/datasets/{did}/versions", headers=h, json={})).json()
    qwen = next(x for x in (await client.get("/model-catalog?task=nlu", headers=h)).json() if x["name"] == "Qwen3.5 4B")
    m2 = (
        await client.post(
            f"/brands/{a}/models",
            headers=h,
            json={"name": "nc2", "task": "nlu", "base_model_id": qwen["id"], "dataset_version_id": dv["id"]},
        )
    ).json()
    assert m2["commercial_use_allowed"] is False and "Training data" in m2["license_notes"]


async def test_cannot_register_with_another_brands_dataset_version(
    client: AsyncClient, seed: Seed, catalog: dict[str, str]
) -> None:
    ha = await login(client, ADMIN)
    dv = (await client.post(f"/brands/{seed.brand_a.id}/datasets/synthetic-nlu", headers=ha)).json()
    hb = await login(client, "admin-b@example.com")
    r = await client.post(
        f"/brands/{seed.brand_b.id}/models",
        headers=hb,
        json={"name": "steal", "task": "nlu", "dataset_version_id": dv["id"]},
    )
    assert r.status_code == 400 and "Unknown dataset version" in r.json()["error"]["message"]
    assert (await client.get(f"/brands/{seed.brand_b.id}/datasets", headers=hb)).json() == []


async def test_gujarati_is_out_of_scope(client: AsyncClient, seed: Seed) -> None:
    """Owner decision 2026-12-22: Hindi, English and Hinglish only."""
    h = await login(client, ADMIN)
    a = seed.brand_a.id
    r = await client.post(
        f"/brands/{a}/datasets",
        headers=h,
        json={
            "name": "gu set",
            "task": "nlu",
            "source_type": "synthetic",
            "license": "brand-owned",
            "languages": ["gu"],
        },
    )
    assert r.status_code == 422
    did = await mk_dataset(client, h, a, task="nlu")
    r = await client.post(
        f"/brands/{a}/datasets/{did}/items/text",
        headers=h,
        json={"items": [{"text": "kale moklo", "language": "gu", "label": "RESCHEDULE_DELIVERY"}]},
    )
    assert r.status_code == 422
    assert (await client.patch(f"/brands/{a}", headers=h, json={"default_language": "gu"})).status_code == 422
    r = await client.post(f"/brands/{a}/campaigns", headers=h, json={"name": "gu campaign", "language": "gu"})
    assert r.status_code == 422
    csv_data = b"order_id,customer_name,phone,ndr_reason,language\nG1,Test,+915555500001,not available,gu\n"
    rep = (
        await client.post(f"/brands/{a}/imports/csv", headers=h, files={"file": ("x.csv", csv_data, "text/csv")})
    ).json()
    assert rep["created"] == 0 and "hi or en" in rep["errors"][0]["errors"][0]
