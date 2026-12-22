# AI model evaluation

Phase 0 = desk research of model cards/licences (checked 2026-12-22). **No benchmark numbers yet** — those come in Phase 5
on our own Hindi/Gujarati/English/code-switched telephone-quality test sets. "~" = estimate, not measured.

## Licence policy
- ✅ Allowed in product: MIT, Apache-2.0, BSD, CC-BY (with attribution).
- ⚠️ Legal review before product use: custom "open" licences (Bodhan AI "Indic Open Model License v1.0"), Llama 3.x
  Community License derivatives.
- ❌ Not in product path: non-commercial (Coqui CPML/XTTS-v2, Sarvam-1), licences requiring separate SaaS agreement (Krutrim).
- Gated-but-MIT models (AI4Bharat) are fine: accept terms with the owner's HF account, record acceptance.

## ASR candidates
| Model | Gujarati | Licence | Runs on | Role |
|---|---|---|---|---|
| ai4bharat/indic-conformer-600m-multilingual | ✅ (22 langs) | MIT (gated) | GPU ~4 GB; CPU batch | **Primary candidate** |
| ai4bharat/indicconformer_stt_{hi,gu}_hybrid_rnnt_large | ✅ per-language | MIT (gated) | CPU | CPU fallback, first local tests |
| IndicWhisper (Vistaar) | ✅ | MIT | GPU ~5 GB | Benchmark baseline |
| openai/whisper-large-v3-turbo / small (faster-whisper) | weak | MIT | GPU ~3 GB int8; small on CPU | Hinglish/English baseline |
| bodhan-ai/indic-transcribe-core (1.2B) | ✅ code-mixed | ⚠️ custom, terms unverified | GPU ~6–8 GB | Benchmark; product only after licence review |
| facebook/omniASR-CTC-1B | likely | Apache-2.0 | GPU ~4 GB | Commercially safe backup |
| NVIDIA Parakeet v3 / Canary v2 | ❌ no Hindi/Gujarati | — | — | Rejected |
| Sarvam Saaras | — | API only | — | Rejected (not self-hostable) |

Streaming note: none of the strong Indic ASR models are true streaming. Plan: Silero VAD segments each customer turn
(turns in NDR calls are short, 1–4 s), then fast whole-segment decoding. Target ASR latency per turn < 400 ms on GPU.

## TTS candidates
| Model | Gujarati | Licence | Runs on | Role |
|---|---|---|---|---|
| maya-research/maya2-native (2.5–3B, released 2026-10-25) | ✅ (12 langs incl. hi, gu, en) | Apache-2.0 | **NVIDIA GPU ≥12 GB, ~7.7 GB per stream, no CPU** | **Primary quality candidate** |
| ai4bharat/indic-parler-tts (0.9B) | ✅ (lower quality, ~21 h data) | Apache-2.0 (gated) | GPU ~4 GB; CPU slow | Fine-tunable backup |
| kenpath/svara-tts-v1 (3B, GGUF/int4 available) | ✅ | ⚠️ Apache tag but Llama 3.2 base | CPU possible | CPU candidate after licence review |
| bodhan-ai/indic-speak (3B) | ✅ good | ⚠️ custom + Llama 3.2 | GPU | Benchmark only until licence review |
| AI4Bharat Indic-TTS FastPitch+HiFiGAN | ✅ | code MIT, checkpoint licence unverified | CPU real-time | Cheap fallback (robotic) |
| ai4bharat/IndicF5 | ✅ | MIT (gated) | GPU ~4 GB | Superseded |
| Coqui XTTS-v2 | ❌ | ❌ non-commercial | — | Rejected |
| Kokoro-82M | ❌ | Apache | CPU | Rejected (no Gujarati) |

**Important honest finding:** Maya 2 Native sounds like the best fit but is GPU-heavy: ~7.7 GB VRAM per concurrent stream
means one 24 GB GPU ≈ 2–3 simultaneous calls (to be measured). Mitigations to test in Phase 5/9:
1. **Pre-render fixed prompts.** Most NDR call audio is the same sentences per brand/language (greeting, questions,
   confirmations). Render once, cache as audio; synthesize only dynamic bits (dates, names) live. Could cut live TTS by 70–90%.
2. Batch/shared inference server instead of one model copy per call.
3. CPU fallback voice (Svara GGUF / Indic-TTS) for dynamic fragments if licences and quality allow.
Maya 2 Native fine-tuning is not documented yet; Indic Parler-TTS is the fine-tunable path for a custom brand voice.
Maya 2's card requires disclosing synthetic speech → our script states "this is an automated call from <brand>".

## Conversation / NLU LLM candidates
| Model | Licence | Role |
|---|---|---|
| Qwen/Qwen3.5-4B (also 0.8B/2B) | Apache-2.0 | **Default**; JSON intent+slots, thinking mode off; LoRA for Gujarati |
| google/gemma-4-E2B/E4B-it | Apache-2.0 | Strong alternative |
| Llama 3.2 1B/3B | Llama Community | Not preferred (licence, no Gujarati) |
| Phi-4-mini | MIT | Weak Indic fit |
| Sarvam-1 | ❌ non-commercial | Rejected |
| Krutrim-2 | ❌ SaaS needs agreement | Rejected |
| Sarvam 30B/105B (Apache, reported) | — | Too big for runtime; could generate synthetic training labels offline |

Plan: rule/lexicon layer first (CPU, ~1 ms), LLM only for unclear turns, run quantized via llama.cpp on CPU for dev.

## Frameworks
- Pipecat v1.19 (BSD-2): has Exotel, Plivo, Twilio serializers and a Maya TTS service → **selected**.
- Silero VAD (MIT, <1 ms/chunk on CPU) → selected. LiveKit Agents (Apache-2.0) = fallback.

## Benchmark protocol (Phase 5)
Test sets: synthetic + licensed public data (e.g. AI4Bharat Vistaar benchmarks, Kathbath, IndicVoices — licences
recorded per dataset), resampled to 8 kHz μ-law to mimic phone audio, plus noise-augmented copies.
Metrics: WER, CER per language; code-switch subset WER; noisy WER; latency p50/p95; RAM/VRAM; TTS MOS-style listening
panel (owner + 2 native speakers per language) and intelligibility via ASR round-trip.

## Results
_(empty — filled in Phase 5)_

## Sources
Model cards on huggingface.co for each listed repo id; github.com/pipecat-ai/pipecat; github.com/snakers4/silero-vad;
github.com/AI4Bharat/vistaar; github.com/AI4Bharat/Indic-TTS.
