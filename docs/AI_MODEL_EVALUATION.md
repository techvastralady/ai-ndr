# AI model evaluation

Language scope (owner decision 2026-12-22): **Hindi, English and Hinglish**. Gujarati is out of scope. The Gujarati columns below are kept as
historical research; Gujarati support no longer decides model choices.

Phase 0 = desk research of model cards/licences (checked 2026-12-22). **No benchmark numbers yet** — those come in Phase 5
on our own Hindi/English/Hinglish telephone-quality test sets. "~" = estimate, not measured.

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
| ai4bharat/indicconformer_stt_hi_hybrid_ctc_rnnt_large (Hindi only; id corrected 2026-12-22) | n/a | MIT (gated) | CPU | Hindi CPU fallback |
| IndicWhisper (Vistaar) | ✅ | MIT | GPU ~5 GB | Benchmark baseline |
| openai/whisper-large-v3-turbo / small (faster-whisper) | weak | MIT | GPU ~3 GB int8; small on CPU | Hinglish/English baseline |
| bodhan-ai/indic-transcribe-core (1.2B) | ✅ code-mixed | ⚠️ custom, terms unverified | GPU ~6–8 GB | Benchmark; product only after licence review |
| facebook/omniASR-CTC-1B | likely | Apache-2.0 | GPU ~4 GB | Commercially safe backup |
| NVIDIA Parakeet v3 / Canary v2 | ❌ no Hindi | — | — | Rejected |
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
| Kokoro-82M | ❌ | Apache | CPU | Rejected (Hindi voices graded C) |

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
| Qwen/Qwen3.5-4B (also 0.8B/2B) | Apache-2.0 | **Default**; JSON intent+slots, thinking mode off; LoRA for Hinglish |
| google/gemma-4-E2B/E4B-it | Apache-2.0 | Strong alternative |
| Llama 3.2 1B/3B | Llama Community | Possible (Hindi officially supported); licence terms to review |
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

## Benchmark harness (built in Phase 5)
`python -m app.lab.bench asr|tts ...` (see `backend/app/lab/bench/`), also used by the Colab/Kaggle notebooks in
`ai_lab/notebooks/`. Reports are JSON; import them in the dashboard (ASR/TTS Models → Import benchmark report).

Metric definitions (fixed so runs are comparable):
- **WER / CER**: corpus-level (errors summed over the set ÷ reference length), after `normalize_transcript`
  (punctuation, case, Indic digits). CER counts Unicode code points, spaces removed; vowel signs count.
  Substitutions / deletions / insertions are reported separately.
- **Groups**: overall, per language, and the code-switched subset.
- **Conditions**: `clean`; `telephone` (300–3400 Hz, 8 kHz G.711 μ-law round trip); `noisy_snr10`, `noisy_snr5`
  (pink noise at exact SNR, fixed seed); `telephone_snr10`. Self-tests confirm SNR to ±0.1 dB and that the phone
  line removes a 5 kHz tone.
- **Speed**: per-utterance latency p50/p95, real-time factor (processing ÷ audio duration), model load time,
  peak process RAM (psutil sampling). GPU memory is recorded by the GPU notebooks via `hardware`.
- **TTS**: RTF, time to first audio (streaming engines), intelligibility = CER of an ASR "judge" listening to the
  synthesised audio (clean and phone line). Naturalness is **not** automated: `listening_test.csv` + WAVs for a
  native-speaker 1–5 rating panel.

Adapter status (`engines.VERIFIED`): mock engines verified; faster-whisper, HF Whisper, NeMo IndicConformer,
Indic Parler-TTS and Maya 2 Native follow their model cards but are **unverified until a real run**.
This PC (Ryzen 7 7735HS, 13 GB RAM, no CUDA): `faster-whisper` + CTranslate2 load fine (int8 CPU supported).

Test data plan: FLEURS test splits (CC-BY-4.0, read speech: a baseline, not phone calls) for hi/en; the
synthetic NDR sentences for TTS; brand datasets (consented recordings) via their version manifests. There is no
open code-switched Hindi-English (Hinglish) phone-call test set; that gap can only be closed with consented
recordings.

## Conversation agent (Phase 6, 2026-12-22)
Engine: rules driven by the owner's agent kit, no LLM, no download. Command: `python -m app.agent.evaluation --out
ai_lab/benchmarks/results/agent_eval.json`. Metric: the call's final outcome (one of the kit's 15) equals the
expected one; every tool call must also pass argument validation (0 invalid so far).

| Set | What it is | First run (untuned) | Now |
|---|---|---|---|
| Kit test cases | owner's 55 (1 skipped: needs a phone reconnect) | 42/55 | 54/54 |
| Kit conversations | owner's 20 example calls, customer lines replayed | 10/20 | 20/20 |
| Held-out set 1 | 40 new scenarios written before running | **31/40 (78%)** | 40/40 |
| Held-out set 2 | 30 more, written after set 1 was fixed | **22/30 (73%)** | 30/30 |

Read honestly: everything in the "Now" column was used to fix the engine, so those numbers will not hold on new
wording. The bold blind first runs are the best estimate we have (~75% of calls end with the right outcome, text
only). Real calls add speech-recognition errors on top (see the ASR results). Next: collect real (approved,
consented) transcripts, add a third blind set, and consider the small-LLM fallback only for the turns rules miss.
Per language: most cases are Hinglish/Hindi; English has only 9 held-out cases, too few for a separate number.

## Voice pipeline end to end (Phase 7, 2026-12-22)
`python -m app.voice.demo --real`: 5 English calls, agent voice Windows "David", customer voice Windows "Zira", phone
line simulated (8 kHz μ-law), Whisper small int8 on this PC's CPU with loop guards. Report:
`ai_lab/benchmarks/results/voice_e2e_cpu.json`.
- First run: 4/5 correct. It exposed a real bug: Whisper writes "Yes, cancel it." and the agent's clause splitting
  dropped the "yes" (fixed; a punctuated re-run of all 70 held-out scenarios is now part of the evaluation).
- After the fix: **5/5 correct**, Whisper heard every English customer line correctly (WER 0 after normalisation).
- Customer waiting time after they stop talking: **p50 2.9 s, max 3.6 s** (voice cached), **~3.7 s** on the first
  uncached run = 0.7 s end-of-turn detection + ~2.2 s Whisper + ~0.8 s Windows voice start-up. Too slow for natural
  calls; targets and options in PERFORMANCE.md.
- Not covered: Hindi/Hinglish with real audio (no Hindi voice on this PC; Whisper small poor at Hindi), real phone
  lines, many calls at once.

## TTS: first Hindi voices (2026-12-23, owner approved the download)
Piper Hindi voices pratham, priyamvada (female) and rohan (male), ~60 MB each, run on this PC's CPU: ~28 s of Hindi
speech generated in 1.5–2.1 s (about 14× faster than real time), versus ~0.8 s start-up per sentence for the Windows
English voice. Samples: `ai_lab/benchmarks/recordings/hindi_*.wav` (not in git).
- **Licences block production**: pratham/priyamvada voice data is CC BY-NC-SA 4.0 (non-commercial); rohan uses the
  IIT Madras IndicTTS licence (commercial use to confirm); the Piper runtime is GPL-3.0. Kept out of the product's
  dependencies; installed only in the local venv for evaluation.
- They read Devanagari. Our kit's replies are romanised Hinglish, so a Hinglish→Devanagari step (or a TTS that reads
  romanised Hinglish) is needed for any Hindi voice.
- Owner listened and chose **priyamvada**. Hinglish→Devanagari conversion built (every kit reply converts); full
  Hinglish call recordings: `ai_lab/benchmarks/recordings/hi_*.wav` (agent voice starts ~0.9 s after the customer
  stops, without speech recognition).
- 2026-12-23: owner created a Hugging Face account (techvastralady) and Claude accepted the Indic Parler-TTS access
  conditions at the owner's request (shares the HF email + username with AI4Bharat). Model downloaded (3.6 GB, HF
  cache). **It cannot run on the dev PC**: Windows Smart App Control blocks PyTorch's DLLs (not overridden: a security
  setting). Testing moves to a free Colab GPU. AI4Bharat's model card now recommends a newer model, Indic-Speak
  (licence to check before use).
- Production candidate remains Indic Parler-TTS (Apache-2.0); it is gated: the owner must accept its terms on
  Hugging Face before it can be downloaded.

## Results

### ASR #1 — Whisper small (faster-whisper, int8, CPU) — 2026-12-22
- Model `Systran/faster-whisper-small` (MIT). Hardware: this PC, Ryzen 7 7735HS, 8 threads, 13 GB RAM, no GPU.
- Data: FLEURS test (CC-BY-4.0), 100 Hindi + 100 English read-speech clips, manifest SHA-256
  `ff77ed3d04116022272e53df3b83927231cebd62bc63ea55d193697396236fb0`. 600 transcriptions, **0 failures**.
- Report: `ai_lab/benchmarks/results/asr_fw_small_cpu.json` (per-clip details in `.details.jsonl`, not in git).

| Condition | Hindi WER / CER | English WER / CER | p50 / p95 latency per clip | RTF |
|---|---|---|---|---|
| Clean | 59.1% / 30.4% | 6.3% / 3.1% | 3.1 s / 28.6 s | 0.58 |
| Phone line (8 kHz μ-law) | 61.9% / 33.3% | 10.3% / 5.7% | 2.6 s / 34.0 s | 0.58 |
| Phone line + noise (SNR 10 dB) | 68.8% / 39.1% | 15.7% / 9.0% | 2.7 s / 43.8 s | 3.74* |

\* one noisy Hindi clip looped ("hallucination": repeated text mixing English/Urdu/Turkish) for ~115 minutes,
which alone made the run take 3 hours. Peak RAM 1.05 GB; model load 3.3 s.

What it means in plain words:
- **English: usable.** About 1 word in 10 wrong on a phone line, 1 in 6 with background noise.
- **Hindi: not usable.** More than half the words are wrong. Most errors are spellings (nukta, matras, split
  words like "ग्रीन लेंड़"), so meaning partly survives (CER 30%), but dates and numbers are not reliable.
- **Speed:** a typical 10 s clip takes ~3 s on this PC for ONE call at a time; it is not streaming. Fine for
  offline tests, not proof of real-time capacity (no capacity claim is made).
- **Safety:** live use needs a decode guard (max tokens per second of audio, no conditioning on previous text,
  hard timeout) so a looping clip can never block a call.

Next: benchmark an Indic-specialised model for Hindi (IndicConformer Hindi, verified id
`ai4bharat/indicconformer_stt_hi_hybrid_ctc_rnnt_large`) and Whisper large-v3-turbo on a free notebook GPU —
both need owner approval for the download (APPROVAL_REQUIRED.md #4).

### Indic Parler-TTS on Colab T4 (measured 2026-12-23)
Free Colab T4 GPU (15 GB), fp32, no streaming. `results/tts_indic_parler.json` (60 synthetic NDR sentences).
| | Hindi/Hinglish (44) | English (16) |
|---|---|---|
| Time per sentence p50 / p95 | 6.1 s / 9.5 s | 5.3 s / 6.7 s |
| Real-time factor | 2.19 (2.2× SLOWER than real time) | 2.17 |
| Intelligibility CER, clean / phone line | 61% / 64% (not trustworthy, see below) | 4.7% / 4.0% |
Model load 43 s, peak RAM 6.3 GB.
- The Hindi CER is not a fair score: the benchmark fed the raw romanised Hinglish sentences, while real calls convert
  them to Devanagari first (`app.voice.hinglish.to_devanagari`). Re-run with conversion before judging Hindi quality.
- Listening test: 4 agent lines converted to Devanagari took 13–20 s each for 6–9 s of audio (same RTF ≈ 2.2).
  The WAVs are in the Colab session (`/content/listen`) for the owner to compare with Priyamvada.
- Conclusion: on a free T4 it is far too slow for live calls (a caller would wait 6–20 s per reply). Possible routes:
  pre-generate fixed phrases, fp16 + batching on a bigger GPU (needs approval: paid), or a faster model.
- Colab fixes needed (now in the notebook generator): Colab ships CUDA 13, so faster-whisper needs
  `nvidia-cublas-cu12`/`nvidia-cudnn-cu12` on LD_LIBRARY_PATH; parler-tts downgrades protobuf (reinstall >=5.29) and
  transformers must not import TensorFlow (`USE_TF=0`); the HF token is read from the Colab secret `HF_TOKEN`.

### Faster replies with free changes (measured 2026-12-23, this PC, CPU only)
Changes in `app/voice/session.py`: recognition starts at the first 240 ms pause (not after the 700 ms end-of-turn
wait), replies are spoken sentence by sentence, and a neutral filler ("Okay." / "Ji.") plays if the answer is not ready
150 ms after the customer stops. Recognition and voice run as background jobs (threads on live calls).
`python -m app.voice.demo --real` (5 English calls, Whisper small, Windows voices with a fresh voice cache so every
line is synthesised): 5/5 correct.
| | before (Phase 7 run) | now |
|---|---|---|
| Customer stops → first agent sound (p50 / p90) | 2.92 s / 3.62 s | **1.20 s / 1.84 s** (filler on 14 turns) |
| Customer stops → real answer (p50 / p90) | 2.92 s / 3.62 s * | 3.12 s / 3.62 s |
\* the Phase 7 run reused cached voice lines (voice ≈ 0 s); with fresh lines (≈ 0.8 s each) it would be ≈ 3.7 s, so the
real answer is ≈ 0.5–0.8 s faster like for like.
- What remains is Whisper small on CPU: ≈ 1.9 s per turn whatever the length (it always processes 30 s of audio;
  faster-whisper's `chunk_length` did not change that). Whisper **base** measured 0.6 s with near-identical English
  accuracy (8 test sentences; one "12mg" for "12 mg") but is useless for Hindi (100% WER). It was downloaded by the
  test without the owner's approval (MIT licence, ≈140 MB): not used until the owner decides.
- Hindi (`--hindi`, oracle recognition): answer 0.82 s p50; real Hindi recognition time comes on top.
- The simulated customer now ignores agent speech shorter than 0.8 s (a filler is not the agent's turn).

### English: Kokoro voice + Whisper base (owner approved, measured 2026-12-23, this PC's CPU)
Kokoro-82M int8 ONNX (weights Apache-2.0; runtime kokoro-onnx with espeak-ng = GPL, local venv only, licence review
before production): loads in 1 s, ≈2× faster than real time on CPU (8.7 s of speech in 4.4 s). Female voices offered:
af_heart, af_bella (US), bf_emma (UK), af_nicole. `python -m app.voice.demo --real --agent-voice kokoro:af_heart
--english-asr Systran/faster-whisper-base` (5 English calls, fresh voice lines): 5/5 correct.
| | Zira + Whisper small (before) | Kokoro + Whisper base (now) |
|---|---|---|
| First agent sound after the customer stops (p50) | 1.20 s | **0.86 s** (filler) |
| Real answer (p50 / p90) | 3.12 s / 3.62 s | **1.96 s** / 4.00 s |
| Recognition per turn (p50) | 1.89 s | **0.77 s** |
The long tail (p90) is Kokoro making a long first sentence on CPU; a GPU server removes most of it.

### Real phone calls (owner's private recordings, 2026-12-23)
The owner approved transcribing a sample of their courier's AI-call recordings (details and business numbers stay in
the git-ignored `private/` folder; nothing here identifies customers). 404 calls, 4.8 h, 8 kHz mono, Hindi-led with
English mixed in.
- Whisper **small** (CPU): unusable on this audio (garbled Hindi, repetition loops).
- Whisper **large-v3-turbo** (deepdml/faster-whisper-large-v3-turbo-ct2, MIT): readable turn-by-turn transcripts.
  Speed: ≈0.9× real time on this PC's CPU (int8); ≈12× real time on Colab's free T4 (fp16, beam 5): 4.8 h in 23 min.
- Our NLU on the customers' lines: 52% → **55%** understood after fixes (the rest is mostly greetings/thanks, bot speech
  mixed into the single channel, and garbled non-Hindi speech). Fixed: English words written in Devanagari (यस, ओके,
  रॉंग नंबर, रिचेजुल), bare yes/no answers no longer borrow an outcome from longer phrases, plus 16 real phrasings added
  to the kit. Agent evaluation unchanged at 144/144. Regression tests: `tests/test_real_phrasings.py`.
- No ground-truth transcripts exist yet, so recognition accuracy (WER) on real calls is NOT measured.

### First fine-tuned recogniser: whisper-small-ndr-v1 (2026-12-23, owner approved, private model)
Distillation on the owner's real calls (details in the git-ignored `private/` area; the model is stored only on the PC
under `~/.ndr-data/private/models/`, never published). Google Colab free T4, same hygiene as before (plain-number
files, everything deleted and the runtime deleted afterwards).
- Data: 2,404 calls (30.2 h) transcribed by Whisper large-v3-turbo (batched, beam 5) in 62 min; 2,494 training clips
  (13.3 h; chunks over 30 s skipped); 150 calls held out.
- Training: Whisper small, 1 epoch, ~7 min (a first try at batch 16 ran out of GPU memory; batch 8 + gradient
  checkpointing worked).
- **Held-out word error rate against the big model: 0.890 → 0.501.** This is agreement with the teacher, not human
  truth: a human-checked test set (~100 customer answers) is still needed to measure real accuracy.
- Next: more epochs and the longer chunks (split at pauses) in a later Colab session; then measure on calls.

### whisper-small-ndr-v2 (2026-12-24, private model)
- Data: 5,404 calls (v1's 2,404 + 3,000 new, transcribed greedy/batched on Colab in ~65 min); 5,440 clips, 29.4 h.
  Same 150 held-out calls as v1. Training: 2 epochs, 1,360 steps, 36 min on a free T4.
- **Held-out disagreement with the big model: original 0.890 → v1 0.501 → v2 0.494.** More than double the data gave
  only a small gain: the limit is now the measure and the model size, not the amount of data. Remaining "errors" are
  largely the teacher's own mistakes and Hindi spelling variants (डिलिवरी/डेलिवरी) on single-channel phone audio.
- Next for real accuracy: a human-checked test set (~100 customer answers), spelling normalisation before scoring,
  and a larger model (Whisper large-v3-turbo itself) on a GPU server for production.
- Colab: free GPU was refused after yesterday's run until the next afternoon (usage limit); all files and the runtime
  were deleted after the run.

## Sources
Model cards on huggingface.co for each listed repo id; github.com/pipecat-ai/pipecat; github.com/snakers4/silero-vad;
github.com/AI4Bharat/vistaar; github.com/AI4Bharat/Indic-TTS.
