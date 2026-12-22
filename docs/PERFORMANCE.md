# Performance measurements

Only measured numbers go here. No capacity claim (e.g. "1,000 calls/day") is made until it is measured.

## Response time in a call (Phase 7, 2026-12-22, this PC: Ryzen 7 7735HS, CPU only)
"Response gap" = time from the customer finishing a sentence until the agent's voice starts.

| Part | Measured | Notes |
|---|---|---|
| End-of-turn detection | 700 ms | VAD waits for 700 ms of quiet; tunable (500 ms risks cutting people off) |
| Speech recognition (Whisper small, int8, 8 threads) | ~2.2 s per short sentence | the main cost; one call at a time |
| Conversation engine | 1–30 ms | rules, no LLM |
| Voice (Windows SAPI via PowerShell) | ~0.8 s uncached, ~0 cached | stand-in only; not the production TTS |
| **Total** | **p50 2.9 s cached · ~3.7 s uncached** | target for natural calls: under ~1.5 s |

What would close the gap (each is a measurement to do, not a promise):
1. A faster ASR: Whisper base/tiny or an Indic model on CPU, or a GPU (needs approval); streaming ASR that starts
   while the customer is still talking.
2. A streaming TTS that starts speaking after the first words.
3. Shorter end-of-turn wait with a better VAD (Silero, model download needs approval).

## Platform load test: a simulated calling day (Phase 9, 2026-12-22)
`python -m app.lab.loadtest day --ndrs 1000` → `ai_lab/benchmarks/results/load_day_1000.json`.
1,000 synthetic NDRs, one campaign (10:00–19:00, 3 attempts, retry every 120 min, up to 50 calls per tick), the real
scheduler, agent, courier mock and a SQLite database, `simulated` voice calls (mock audio, oracle ASR).

| Measured | Result |
|---|---|
| NDRs ingested and enrolled | 1,000 in 8.5 s |
| Call attempts in the day | **1,670** (first attempts + retries), **0 errors** |
| Answered | 1,034 (62%, from the simulated personas, not a real answer rate) |
| End of day | 697 resolved, 153 escalated to a person, 42 opted out, 108 unreachable after 3 tries |
| Processing cost | 58.5 ms CPU per attempt (97.7 s for the whole day), peak memory 103 MB, database 6.6 MB |

Meaning: the platform itself (queue, windows, retries, agent, saving outcomes) is nowhere near a limit at 1,000
NDRs/day on one laptop core. Not measured here: real call durations overlapping (the simulation runs instantly, so
all 1,000 first attempts land in the 10:00 hour), PostgreSQL under load, many workers at once.

## Speech recognition with several calls at once (Phase 9, 2026-12-22)
`python -m app.lab.loadtest asr --concurrency 1,2,4,8` → `ai_lab/benchmarks/results/load_asr_cpu.json`.
Whisper small int8, CPU (8 threads shared), 24 short English customer sentences (avg 2.6 s) through a phone line.

| Calls talking at once | Typical delay (p50) | p95 | Sentences/second |
|---|---|---|---|
| 1 | 1.8 s | 1.9 s | 0.56 |
| 2 | 2.9 s | 3.0 s | 0.68 |
| 4 | 5.2 s | 5.7 s | 0.76 |
| 8 | 9.7 s | 10.5 s | 0.81 |

Meaning: on this CPU, Whisper small serves **one conversation at a time** with acceptable recognition delay.
Adding parallel calls barely adds throughput; every customer just waits longer.

## Can this PC run 1,000 NDRs a day? (estimate from the measurements above)
This is arithmetic on measured numbers plus stated assumptions, not a measurement:
- From the simulated day: 1,000 NDRs → ~1,670 attempts, ~1,034 answered.
- Assumed: answered call ≈ 27 s (average of the 5 real-audio calls), unanswered attempt ≈ 25 s of ringing,
  calling window 9 h = 32,400 s.
- Line time ≈ 1,034 × 27 + 636 × 25 ≈ 43,800 s → **about 1.4 lines busy on average**, more at retry peaks.
- Recognition work ≈ 1,034 calls × ~3 customer sentences × 1.8 s ≈ 5,600 s of Whisper time per day.

So in raw throughput, 1,000 NDRs/day needs only ~2 simultaneous lines. But with 2 overlapping conversations this
CPU gives ~2.9 s recognition delay, i.e. **~3.5–4.5 s of silence before each reply**. That is too slow for a good
call. **Conclusion: this laptop could push 1,000 NDRs/day through, but not with natural-sounding calls.** A GPU,
a faster/streaming ASR, or a smaller model needs to be measured next (needs approval for downloads/GPU time).
Not covered at all yet: Hindi/Hinglish recognition quality, real telephony, PostgreSQL at scale.
