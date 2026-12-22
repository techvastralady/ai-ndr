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

## Throughput
Not measured yet. The simulated pipeline runs a 30-second call in ~0.05–0.2 s of CPU with mock audio, which says
nothing about real ASR/TTS capacity. Phase 9 load tests will measure concurrent calls per machine.
