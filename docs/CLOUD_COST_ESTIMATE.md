# Cloud cost plan (Phase 10, 2026-12-23)

Three kinds of numbers, kept apart: **measured** (on our PC, Phase 9), **published** (provider price pages, may change;
GST 18% extra unless stated) and **estimate** (arithmetic + stated assumptions). Nothing is bought without approval.

## What the workload needs (measured, Phase 9)
- 1,000 NDRs/day → ~1,670 call attempts, ~1,034 answered (simulated answer rate; real rates will differ).
- Platform cost is tiny: 58 ms CPU per attempt, ~100 MB RAM. Any 2–4 vCPU server runs the platform.
- The expensive part is speech: Whisper small on CPU gives 1.8 s recognition delay for one call, 2.9 s for two.
  CPU-only works for volume but sounds slow; a GPU (or faster model) is needed for natural calls. GPU latency is
  **not measured yet**.

## Published prices used (checked 2026-12-22/23)
| Item | Price | Source |
|---|---|---|
| Plivo calls in India | ₹0.38/min, 30 s pulse | plivo.com/voice/pricing/in |
| Plivo Indian number | ₹200/month | same |
| 4 vCPU / 8 GB server in India | ~₹1,600–4,600/month (budget Indian hosts to DigitalOcean Bangalore); AWS Lightsail ~₹8,000 | comparehost.in index, provider pages |
| GPU, E2E Networks (India) | L4 ₹49/h, L40S ₹102/h, A100 80GB ₹189/h (on-demand) | e2enetworks.com/pricing |

## Plans (estimates)
### A. Development — ₹0 (today)
This PC, GitHub, free notebooks, mock/simulated calls.

### B. Pilot, CPU only (~50–100 real calls/day, quality as measured: slow replies)
| Item | Basis | ₹/month |
|---|---|---|
| Server 4 vCPU / 8 GB | published range | 1,600–4,600 |
| Plivo number | published | 200 |
| Calls | 100/day × ~1 billed min × 30 × ₹0.38 | ~1,140 |
| Off-server backup storage | small object storage | ~100–300 |
| **Total (+GST)** | | **~₹3,000–6,300** |

### C. Production, 1,000 NDRs/day, with a GPU during calling hours
| Item | Basis | ₹/month |
|---|---|---|
| Calls | ~1,034 answered/day × ~1 billed min × 30 × ₹0.38 | ~11,800 |
| Numbers | 1–2 Plivo numbers | 200–400 |
| GPU | E2E L4, 10 calling hours/day × 30 × ₹49 | ~14,700 |
| App server | 4 vCPU / 8 GB | 1,600–4,600 |
| Backups / monitoring | open-source on the server + off-site storage | ~300–1,000 |
| **Total (+GST)** | | **~₹28,600–32,500** |
Big unknowns: whether one L4 serves the needed parallel calls with good latency (to measure on a notebook GPU
first, ₹0), real answer rates and call lengths, a Hindi-capable voice (Indic Parler-TTS/Maya 2 need the GPU too),
and whether 160-series numbers cost more than standard numbers.

## Unit economics (estimate for plan C)
~₹30,000 / ~31,000 answered calls ≈ **₹1 per answered call**, or ≈ ₹1.5 per agreed re-delivery if ~65% of answered
calls end in a re-delivery. The Cost Analytics page computes the real figure from usage once the brand enters rates.

## Before spending
1. Measure GPU latency on a free notebook GPU (approval #4, ₹0).
2. Get written quotes: Plivo (160-series number availability/price), one server provider, E2E GPU.
3. Owner approves the pilot server (APPROVAL_REQUIRED.md #6) and the demo call (#5).
