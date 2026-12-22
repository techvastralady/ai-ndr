# Training guide (plain language)

Status: Phase 4 (2026-12-22). The data side is built: collecting, checking, consenting and versioning data, and
registering models. Training/benchmark notebooks arrive in Phase 5 (speech) and Phase 6 (intent).

Language scope (owner decision 2026-12-22): **Hindi, English and Hinglish**. Gujarati is out of scope.

## The rule that comes first
Only use data you are allowed to use:
- **Synthetic** data (generated, e.g. the built-in intent set).
- **Licensed public** datasets: record the licence and its URL. Non-commercial licences (e.g. CC-BY-NC) are fine for
  experiments, but anything trained on them is automatically marked "not for commercial use" and can never be
  promoted to production.
- **Recordings made with written consent**: record who consented, to what, and where the evidence is kept.
- **Customer call audio is blocked.** The platform refuses to version it until the owner approves (this needs a
  legal basis and is logged in APPROVAL_REQUIRED.md). Never clone a real person's voice without voice-cloning consent.

## Step by step (Dashboard → AI Training Lab)
1. **Create a dataset** (Dataset Manager): choose its purpose (speech-to-text, voice, or intent text), where the data
   comes from, and the licence.
2. **Upload**
   - Audio: wav, mp3, flac, ogg/opus or m4a, up to 25 MB each, 0.3–60 s per clip (one utterance per file is best).
     Many files at once: add a CSV manifest with columns `filename,transcript,language,speaker_label,split`.
   - Intent text: one customer reply per item with its intent label (or click "Generate synthetic intent dataset").
3. **Read the checks** — each item gets a status:
   - `valid` — good to use.
   - `warning` — usable but look at it (clipping, very quiet, mostly silence, transcript missing, transcript script
     doesn't match the language).
   - `invalid` — not used (corrupted, too short/long, silent, sample rate below 8 kHz, not audio).
   - `duplicate` — the same audio is already in the dataset (exact copy, re-encoded copy, or volume-changed copy).
   - `excluded` — you switched it off. You can switch it back on.
   8 kHz "telephone" audio is fine: phone calls are 8 kHz, so it is actually ideal training material.
4. **Record consent** (Consent tab) for every speaker label: `recording` + `training` are required; voices for
   text-to-speech also need `voice_cloning`. Add `commercial_use` if the speaker allowed commercial use; without it
   the version is marked non-commercial. Revoked or expired consent blocks new versions immediately.
5. **Freeze a version** (Versions tab). The readiness box lists anything blocking it. A version is a snapshot: a
   manifest file listing every item, its audio hash and transcript, with its own SHA-256. Later edits never change an
   existing version — you freeze a new one.
6. **Train or benchmark** (Phase 5/6): download the manifest, run the provided notebook on a free Colab/Kaggle GPU.
7. **Register the model** (Model Registry): base model (from the catalogue), training-data version, measured
   metrics, and — if you have one — the checkpoint location plus its SHA-256. The platform works out whether it is
   commercially usable from the base model licence and the data.
8. **Promote**: candidate → staging → production. Production needs real metrics and commercial clearance; promoting
   retires the previous production model for that task. Registered versions are never overwritten.

## Benchmarking a model (Phase 5)
1. Pick test data: FLEURS (public baseline) via `scripts/prepare_fleurs.py`, or a frozen dataset version's
   manifest (download it from the Versions tab; pass `--audio-root backend/storage/blobs`).
2. Run on this PC (small models, CPU) or in `ai_lab/notebooks/asr_benchmark.ipynb` / `tts_benchmark.ipynb`
   (free GPU): `python -m app.lab.bench asr --engine faster-whisper --model Systran/faster-whisper-small
   --manifest data/fleurs/manifest.jsonl --out results/whisper_small.json`
3. Import the `.json` report on the ASR/TTS Models page. Keep the `.details.jsonl` file (per-utterance errors)
   locally for error analysis; it is never uploaded.
4. Click **Register** to record the evaluated base model as a candidate in the Model Registry.

## How much data?
Rough guidance, to be confirmed by our own benchmarks: speech recognition fine-tuning starts to help with a few hours
of transcribed audio per language and gets reliably better with tens of hours; a custom voice needs roughly
1–5 hours of clean, single-speaker studio-quality speech; intent detection improves with a few hundred labelled real
replies per language (the synthetic set is only a starting point and has not been reviewed by native speakers).

## Where things are stored
Local development: `backend/storage/blobs/brands/<brand>/...` (content-addressed: the file name is its SHA-256).
Each brand's data is separate in storage, in the database (row-level security) and in the API.
