# Cloud cost estimate (Phase 0 — rough, to be replaced by measured numbers)

All figures are planning estimates in INR. Provider prices change; GPU prices especially must be re-quoted before any
approval. Nothing here is activated without approval (see APPROVAL_REQUIRED.md).

## Workload assumption for 1,000 attempts/day
- 1,000 attempts/day × ~30 days; ~40% connect → ~400 connected calls/day; avg ~1.5 min → ~600 billable min/day.
- Over 8–10 calling hours: average 2–4 simultaneous calls, peak ~10 (to be measured).

## A. Free development — ₹0
Local PC (CPU), GitHub private repo + Actions free minutes, Colab/Kaggle free GPU (not guaranteed), mock telephony,
synthetic data. Free-GPU limits today: Kaggle ~30 GPU-h/week (P100/T4), Colab T4 when available, HF ZeroGPU minutes/day.

## B. Low-cost pilot (example: ~50–100 real calls/day to approved test numbers, then a small real brand)
| Item | Basis | Monthly estimate |
|---|---|---|
| Telephony | Plivo published ₹0.38/min (30 s pulse); Exotel quote-only, reseller-reported ₹0.85–1.5/min | ₹500–4,500 |
| Phone number | Plivo ~₹200/month | ₹200 |
| App VM (API, workers, Postgres, Redis) | 2–4 vCPU / 8 GB VM | ~₹1,500–4,000 |
| GPU inference (ASR+TTS+LLM) | on-demand 24 GB-class GPU only during calling hours, e.g. 6 h/day × 30 | ~₹10,000–25,000 (**re-quote required**) |
| Storage + backups | 50–100 GB | ~₹300–800 |
| Monitoring | open-source (Grafana/Prometheus on the VM) | ₹0 |
| **Total** | | **~₹12,000–35,000** |
Cheaper alternative if benchmarks allow: CPU-only ASR (per-language IndicConformer) + pre-rendered prompts + CPU TTS
fallback → pilot without GPU (~₹2,500–9,000/month). Decided after Phase 5 measurements.

## C. Production (1,000 attempts/day)
| Item | Basis | Monthly estimate |
|---|---|---|
| Telephony | ~18,000 min × ₹0.38–1.5 | ₹7,000–27,000 |
| GPU inference | 1–2 GPUs during calling hours (Maya 2 Native ~7.7 GB/stream; reduced by prompt caching) | ~₹25,000–80,000 (**re-quote**) |
| App servers (2+ for redundancy) | | ₹6,000–15,000 |
| Managed Postgres + Redis | | ₹4,000–12,000 |
| Storage / bandwidth / backups | recordings off by default | ₹1,000–4,000 |
| Monitoring / logs | | ₹0–3,000 |
| **Total** | | **~₹43,000–1,40,000** |
Unit economics target: cost per connected call and per resolved NDR shown in Cost Analytics from real usage records.

## Training (one-off, per experiment)
LoRA fine-tune of small LLM or ASR adapter: fits in free Kaggle/Colab sessions in most cases (₹0).
Full TTS voice fine-tune: may need a 24–48 GB GPU for several hours → approval required, est. ₹1,000–5,000 per run.
