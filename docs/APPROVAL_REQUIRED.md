# Approval log

Every action that costs money, touches real people/data, or is irreversible is listed here **before** it happens.
Format per request: action · why · cost? · expected INR · if declined · decision (date).

## Open requests
| # | Action | Why | Costs money? | Expected INR | If declined | Decision |
|---|---|---|---|---|---|---|
| 3 | Install Docker Desktop + WSL2 on the Windows PC | Run Postgres/Redis/compose locally | No (free for personal/small business <250 staff & <$10M revenue) | ₹0 | Use SQLite locally, Postgres only in CI | pending |

## Technical switches tied to approvals
| Setting | Default | Turning it on requires |
|---|---|---|
| `TELEPHONY_LIVE_CALLS_ENABLED` | false | Approval of provider, pricing, compliance and test destination |
| `INTEGRATIONS_MODE=live` | mock | Approval per store/courier account |
| `ALLOW_CUSTOMER_AUDIO_TRAINING` | false | Approval + documented legal basis and customer consent |

## Open request #4 — model and dataset downloads for Phase 5 benchmarks
Status: rows 1–2 (Whisper small + FLEURS hi/en, this PC) ✅ approved 2026-12-22 and done. Rows 3–6 (notebook GPU
downloads) still open.

| What | Source | Licence | Size | Where |
|---|---|---|---|---|
| faster-whisper-small (Whisper small, CTranslate2) | huggingface.co/Systran/faster-whisper-small | MIT | 0.49 GB | this PC (CPU) |
| FLEURS test audio, 100 clips each hi/en (Gujarati dropped from scope) | huggingface.co/datasets/google/fleurs | CC-BY-4.0 | ≤ 0.54 GB (hi 249 MB, en 290 MB archives; usually less) | this PC |
| Whisper large-v3-turbo (CTranslate2) | huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2 | MIT | 1.62 GB | Colab/Kaggle |
| IndicConformer 600M multilingual (gated, accept terms) | huggingface.co/ai4bharat/indic-conformer-600m-multilingual | MIT | 2.56 GB | Colab/Kaggle |
| Indic Parler-TTS (gated, accept terms) | huggingface.co/ai4bharat/indic-parler-tts | Apache-2.0 | 3.76 GB | Colab/Kaggle |
| Maya 2 Native | huggingface.co/maya-research/maya2-native | Apache-2.0 | 5.06 GB | Colab/Kaggle (≥12 GB VRAM) |
Cost: ₹0 (free downloads; free notebook GPUs, not guaranteed). Disk on this PC: ~1.0 GB of ~32 GB free.
If declined: harness stays tested with mocks only; no real accuracy numbers.

## Open request #5 — demo phone call (owner asked 2026-12-22 to call their own number)
- **Action:** owner opens a Plivo account (recommended, see TELEPHONY_PROVIDERS.md), completes KYC, rents one Indian
  number; Claude builds and mock-tests a Plivo adapter; owner approves turning live calls on briefly for numbers the
  owner confirms.
- **Why:** the only way to hear the agent on a real phone line.
- **Costs money:** yes. **Estimate:** ~₹204 + GST if applicable (₹200 number for a month + ~10 one-minute calls at
  ₹0.38/min), possibly covered by Plivo's ₹1,000 trial credit; to be confirmed in the Plivo console.
- **If declined:** no real calls; demos stay in the browser simulator.
- Status (2026-12-23): owner created a Plivo account (India region, free trial, ₹1,000 credit valid until
  2027-01-20) and Claude completed the onboarding questions (audio streaming, custom stack). **KYC postponed by the
  owner.** Individual KYC (Aadhaar, ~2 min, ≤₹5,000/month, no 140/160 series) is enough for the demo to the owner's
  number; Business KYC (business document + signatory, same day, 140/160 series) is needed before customer calls.
  KYC must be done by the owner (government ID). Next: KYC → rent number → credentials in `.env` → live test approval.

## Open request #6 — pilot server (Phase 10)
- **Action:** rent one Ubuntu server in an India region (4 vCPU / 8 GB), point two DNS names at it, deploy
  `deploy/docker-compose.prod.yml` with mock/simulated calls first.
- **Why:** a reachable HTTPS address is needed for real calls (Plivo webhooks/audio) and for brands to try the dashboard.
- **Costs money:** yes. **Estimate:** ~₹1,600–4,600/month + GST (published price range), plus a domain if you don't
  have one. GPU not included (separate decision after measuring on a free notebook GPU).
- **If declined:** everything keeps running on this PC only; real calls need a tunnel to this PC instead.
- Status: ⏳ waiting for the owner's decision.

## Open request #7 — real NDR data and call recordings (owner shared two Delhivery reports, 2026-12-23)
The owner shared a daily Delhivery NDR report and a Smart NDR report (with AI call summaries and links to ~11,000
call recordings) and asked to analyse them and use the recordings for training. Analysis was done on the owner's PC
only; results are in the git-ignored `private/` folder (business data never goes to the public repository).
Still needs the owner's explicit decision, each separately:
1. Import the real NDR data into the app (and match phone numbers from the store/OMS).
2. Download the call recordings to this PC (no cost; storage only).
3. Use customer audio for testing and later training our speech recognition. Before this: confirm the brand may use
   recordings made by Delhivery's voice-bot vendor (contract) and that customers were informed (DPDP Act 2023).
- Cost: ₹0 for 1–3 on this PC. Declined: we keep testing on synthetic and public data only.
- Note: the recording links have no signature/expiry (look permanently accessible); owner advised to check with Delhivery.
- 2026-12-23 decisions: ✅ download recordings to this PC ("Start with recordings"; 404-call sample, ~23 MB);
  ✅ Whisper large-v3-turbo download and transcription on the PC ("Yes, on my PC"); then ✅ owner switched to Google
  Colab for speed ("Yes, use Colab"): the 404 recordings (renamed to plain numbers; waybill map kept on the PC) are
  uploaded to Colab, transcribed on the free GPU, transcripts brought back, files deleted from Colab afterwards.
  Done 2026-12-23: transcribed on Colab in 23 min; recordings and transcripts deleted from Colab and the runtime
  deleted; transcripts kept only on the PC (`~/.ndr-data/private`).
  2026-12-23, owner confirmed in chat ("yes , confirm ..."): ✅ owner states they HAVE the rights to the recordings;
  ✅ TRAINING our speech recogniser on the recordings, on Google Colab (plain-number file names, everything deleted from
  Colab afterwards; the trained model stays private on the PC, never on GitHub/Hugging Face); ✅ more recordings for
  training: 2,000 more calls (owner corrected 200 → 2000), downloaded directly inside Colab.
  ⏳ Still open: importing the NDR data into the app.

## Open request #8 — switch on Plivo Koyal (plan B Hindi voice)
- **Action:** set `KOYAL_ENABLED=true` (with Plivo keys) so calls and the dashboard use Plivo's Koyal voice for Hindi.
- **Why:** the owner chose plan B; no free Hindi voice is licensed for commercial use.
- **Costs money:** yes, per character spoken. **Estimate:** ~₹0.65 per 1,000 characters (Plivo console, 2026-12-23);
  a first listening test is a few rupees from the trial credit; ~₹1,900/month at ~300 answered calls/day.
- **If declined:** the connection stays built but switched off; Hindi has no commercial voice.
- Status: ⏳ code built and tested against a fake Plivo (2026-12-25); waiting for the owner's decision. Voice ids
  (Meera, Ritika, Aman, Ishaan) must be copied from the Plivo console.

## Standing rules (always require approval)
GPU purchase · paid cloud/API · payment details · production deploy · DNS · real calls · customer messages ·
real customer data import · training on customer audio · voice cloning of a real person · deleting important data ·
irreversible infra changes.

## Decision history
| Date | Request | Decision |
|---|---|---|
| 2026-12-22 | Approve Phase 0 plan and start Phase 1 | ✅ Approved by owner in chat |
| 2026-12-22 | Push code to GitHub | ✅ Owner provided https://github.com/techvastralady/ai-ndr (note: repo is currently PUBLIC) |
| 2026-12-22 | Download faster-whisper-small + FLEURS hi/en test clips to this PC; start Phase 6 | ✅ Approved by owner in chat ("Approve the downloads, start Phase 6") |
| 2026-12-23 | Download an Indian-language voice model (#4, voice) | ✅ Approved by owner in chat ("ohk download"): Piper Hindi voices downloaded for evaluation (non-commercial licences); Indic Parler-TTS needs the owner to accept its terms |
| 2026-12-22 | Push Phase 6 to GitHub | ✅ Approved by owner in chat ("Push to GitHub") |
| 2026-12-23 | Whisper "base" speech model (≈140 MB, MIT) | ⚠️ Downloaded automatically by a speed test WITHOUT prior approval (Claude's mistake); not used; owner informed |
| 2026-12-23 | Kokoro English voice (~115 MB, Apache-2.0) + use Whisper base (MIT) for English | ✅ Approved by owner in chat (relayed from a side chat, then confirmed: "yes , confirm") |
| 2026-12-23 | Train recognition on the owner's call recordings on Colab; owner has the recording rights | ✅ Approved by owner in chat ("yes , confirm ... download 200 calls and train on google collab") |
