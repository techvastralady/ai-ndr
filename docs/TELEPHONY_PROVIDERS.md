# Telephony providers for India: comparison (researched 2026-12-22)

Purpose: choose a phone-line provider for a first demo call and, later, a pilot. Nothing here is signed up for or
paid: every step below needs the owner (account, KYC, payment) and an approval logged in APPROVAL_REQUIRED.md.
Prices are from the providers' own pages where marked "official"; everything else is from third-party articles and
must be confirmed with the provider. Prices exclude GST unless stated (Exotel states 18% GST is added; Plivo's page
does not say).

## Summary

| | **Plivo** | **Exotel** | **Vobiz** | **Twilio** |
|---|---|---|---|---|
| Calls within India | ✅ | ✅ | ✅ | ❌ not from Indian numbers |
| Outbound price | **₹0.38/min** (official, "as of Aug 2026"), 30 s pulse | not published; third-party ₹0.80–1.80/min, quote from sales | "from ₹0.42/min" (official, Build plan); India per-path rate not published | n/a for domestic India |
| Indian number | **₹200/month** (official) | activation fee + monthly rental, amount not published | $5/month standard (official, USD) | only toll-free +91 800, not for outbound |
| Live audio to our server (WebSocket) | **included** (official) | "AgentStream" (Voicebot applet); needs KYC + request, price quoted | WebSocket or SIP supported | — |
| Free trial | **₹1,000 credits**, no card (official CTA); trial limits not stated on page | limited credits, shared trial number, expires after 15 days (official FAQ) | "Beta Free": 3 concurrent calls, sandbox minutes, outbound only (official) | — |
| KYC for Indian numbers | INR account + business registration (COI or Udyam) + Business PAN or GST (official) | KYC needed before calling unverified numbers and for streaming | not stated | — |
| Fits our design | ✅ Pipecat/LiveKit guides; streaming included | ✅ Indian incumbent, many AI vendors use it | ✅ built for AI agents; newer company | ❌ |

## Recommendation
**Plivo for the demo and first pilot.** It is the only one with a published, low India rate, audio streaming included
(what our voice pipeline needs), a published number price and documented KYC, plus first-party Pipecat guides —
Pipecat is our planned live-call transport (ARCHITECTURE 2.5). **Exotel** is the strong alternative if you prefer an
Indian incumbent or need on-site support: ask for a written quote (per-minute to mobile, pulse, number rental,
AgentStream charge). **Vobiz** is worth a quote as a cheaper AI-focused option, but it is newer and its India terms
are less documented. **Twilio is not usable**: since Aug 2024 it does not complete calls from an Indian number to an
Indian number, and calls into India must use a foreign caller ID.

## What a demo call would cost on Plivo (estimate from official prices, before GST)
- Number: ₹200 for the month.
- Calls: 10 test calls of up to 1 minute ≈ 10 × ₹0.38 = ₹3.80 (30-second pulses, so short calls round up).
- Total ≈ **₹204 + GST if applicable**, or covered by the ₹1,000 trial credit if the trial allows an Indian number
  and calls to your phone (the pricing page does not state trial restrictions; Plivo's docs say Indian caller IDs
  must be Plivo-rented Indian numbers, and an Indian number needs KYC).
- Our own speech recognition/voice run on our server (₹0); Plivo's optional add-ons (their ASR, transcription) are
  not needed.

## Indian rules that apply (TRAI TCCCPR as amended 2025 — confirm with counsel before a pilot)
- Automated service/transactional calls must come from the series allotted for them (160-series), promotional
  robocalls only from 140-series. NDR follow-ups are service calls, never promotional (no upselling on them).
- The call must say at the start that it is automated (our agent already introduces itself as an AI assistant).
- The originating operator must be told in advance that robo/auto-dialled calls will be made and why.
- DLT registration of the business/templates applies. Calling hours: we already enforce 09:00–21:00.
- A one-off demo to the owner's own number is low risk; a pilot to real customers needs the above in place and a
  provider-confirmed compliant number series.

## Before a real demo call is possible (each is an owner step or needs approval)
1. Owner creates the provider account (in the owner's/business name), completes KYC and adds payment. Claude must
   not create accounts, enter documents or payment details.
2. Approve the spend (APPROVAL_REQUIRED.md #5).
3. Claude builds a Plivo adapter behind the existing telephony interface, tested with mocks first (₹0).
4. Owner puts the credentials in the server's `.env` (never in git), and approves switching
   `TELEPHONY_LIVE_CALLS_ENABLED` on for a short test, to numbers the owner confirms consent for.
5. Expect a weak demo until speech models improve: Hindi recognition is poor and replies take ~3–4 s (PERFORMANCE.md).

## The Plivo connection in this app (built 2026-12-22, tested with fakes only)
- `app/telephony/plivo.py`: Create Call API, V3 webhook signatures, `<Stream>` XML (two-way 8 kHz μ-law).
- `app/telephony/live.py`: `PlivoProvider` (places the call, waits for it to end), `StreamBridge` (phone audio ⇄ our
  voice pipeline; clears Plivo's queued audio when the caller interrupts; ends the call after the last words).
- `app/api/telephony_plivo.py`: answer/hangup webhooks and the audio WebSocket (one-time token in the URL + Plivo
  signature, unsigned requests get 404), and the owner test call:
  `POST /brands/{id}/calls/test {"to": "+91..."}` then `GET /brands/{id}/calls/test/{test_id}`.
- Gates before any real call: Plivo selected and `TELEPHONY_LIVE_CALLS_ENABLED=true` (impossible in `free_dev`),
  credentials + https public URL present, number in `TELEPHONY_ALLOWED_NUMBERS`, valid Indian mobile, 09:00–21:00
  brand time, a real voice configured for the brand (the mock voice would sound like noise), `settings:manage` role,
  audit log entries for request and result.
- Known limits: the scheduler's background worker cannot place Plivo calls yet (webhooks must reach the same
  process); the only real voice on the dev PC is Windows' English voice; Hindi recognition is poor.

### How the demo call would run (after approval #5)
1. Owner: Plivo account, KYC, rent an Indian number, note Auth ID/Token.
2. Owner: start a tunnel to the backend (e.g. a free HTTPS tunnel) and note its https URL.
3. Owner: in `backend/.env` set `APP_PROFILE=pilot` (+ its required secrets), `TELEPHONY_PROVIDER=plivo`,
   `TELEPHONY_LIVE_CALLS_ENABLED=true`, the Plivo values, `PUBLIC_BASE_URL`, `TELEPHONY_ALLOWED_NUMBERS=<your number>`.
4. Brand admin: Voice Configuration → "Windows built-in voices"; Languages → English (best recognition today).
5. Brand admin: `POST /brands/{id}/calls/test` with your number; answer the phone; then read the transcript via GET.

## Seen in the owner's Plivo console (2026-12-23)
- KYC: Individual (Aadhaar, ~2 min, spend ≤₹5,000/month, ≤5 numbers, ≤5 concurrent calls, **no 140/160 series**) or
  Business (signed business document + signatory, same day, up to 50 concurrent calls, **140/160 series**).
- Plivo's own speech services (paid; need approval before use): **Koyal TTS** ₹0.65 per 1,000 characters, ~200 ms to
  first audio, Hindi + 13 languages (a commercial Hindi voice without our own GPU; ~₹6,500/month at 1,000 NDRs/day
  if ~320 characters of agent speech per answered call — estimate); **Mayna STT** ₹0.15/min, 14+ languages (could
  replace Whisper small for Hindi). To evaluate with trial credit after approval.

## Sources
Official: [Plivo India voice pricing](https://www.plivo.com/voice/pricing/in/) ·
[Plivo Pipecat page (rates, KYC)](https://www.plivo.com/pipecat/) ·
[Exotel pricing FAQ](https://developer.exotel.com/docs/faqs/pricing-plans) ·
[Exotel trial account](https://support.exotel.com/support/solutions/folders/219250) ·
[Vobiz pricing](https://www.vobiz.ai/pricing) · [Vobiz SIP vs WebSockets](https://www.vobiz.ai/docs/concepts/sip-vs-websockets) ·
[Twilio India voice guidelines](https://www.twilio.com/en-us/guidelines/in/voice).
Third-party (unverified): [HubSpot on Twilio India local calls](https://knowledge.hubspot.com/calling/what-countries-are-supported-by-calling) ·
[caller.digital provider comparison](https://caller.digital/blog/telephony-partner-voice-ai-india-plivo-exotel-ozonetel-knowlarity-twilio-2026) ·
[Edesy Exotel guide](https://edesy.in/blog/exotel-ai-voice-agent-setup-guide-2026) ·
[TRAI rules summary (rootle.ai)](https://rootle.ai/blog/the-february-2025-trai-amendment-voice-ai-compliance/) ·
[TCCCPR 2025 amendments (Sigma Chambers)](https://www.sigmachambers.in/post/2025-tcccpr-amendments-a-renewed-push-by-trai-for-order-in-commercial-communications-1).
