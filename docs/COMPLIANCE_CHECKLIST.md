# India compliance review (Phase 10, 2026-12-23)

Engineering review, **not legal advice**. A qualified Indian telecom/privacy lawyer must sign off before calling real
customers. Sources are listed at the end; several are secondary summaries, so the official texts (TRAI TCCCPR as
amended in 2025; DPDP Act 2023 and DPDP Rules 2025, G.S.R. 846(E)) must be checked.

## Telecom (TRAI TCCCPR, 2025 amendments)
| Requirement | Product today | Owner / pilot action |
|---|---|---|
| Service/transactional calls only; no promotion or upselling on NDR calls | ✅ scripts are delivery-only; kit replies contain no offers except a brand-configured prepaid option | lawyer to confirm the prepaid-offer line is allowed on a service call (else set "NONE") |
| Automated service calls from the series allotted to them (160-series); promotional robocalls only 140-series | ❌ depends on the provider's number | ask Plivo for a 160-series (or other allotted) number before any customer call |
| Say at the start that the call is automated | ✅ "AI assistant" in the first sentence; the agent answers "are you a robot?" honestly | — |
| Tell the originating operator in advance about auto-dialled/robo calls and their purpose | ❌ outside the product | done via the provider during onboarding |
| DLT registration of the business/headers/templates as applicable | ❌ outside the product | provider onboarding |
| Calling hours | ✅ hard 09:00–21:00 in campaigns, settings and test calls | — |
| Opt-out honoured | ✅ "call mat karna" → opt-out list, never called again | — |
| No SIM boxes / grey routes | ✅ licensed provider only (Plivo) | — |

## Data protection (DPDP Act 2023 + Rules; most obligations apply from ~May 2027)
| Requirement | Product today | Gap / action |
|---|---|---|
| Purpose limitation (use data only for the delivery) | ✅ data used only for NDR calls; tenant isolation enforced in the database | — |
| Notice/consent covers follow-up calls | ⚠️ brands must confirm their privacy notice covers it | add to brand onboarding contract |
| Processor agreement platform ↔ brand | ❌ | template agreement before pilot |
| Recording disclosed if enabled | ✅ recordings off; agent answers per the brand's "Calls are recorded" setting | — |
| Retention limits with automatic deletion | ✅ built 2026-12-25: per-brand "Keep customer details for (days)" (default 90); daily purge clears call transcripts/summaries and anonymises customers whose deliveries are closed | owner to confirm the number of days with the lawyer |
| Data principal requests (access/erase a customer's data) | ✅ built 2026-12-25: Settings → Customer data requests (export JSON / erase by phone; admins only; audited; erased numbers stay on do-not-call) | document the request process in the privacy notice |
| Security safeguards | ✅ encryption in transit (HTTPS), encrypted integration credentials, RLS, RBAC, audit log, masked phones for analysts, signed webhooks | encrypt backups (`BACKUP_PASSPHRASE`) |
| Breach intimation to the Board (detailed report within 72 h per summaries) and to affected people | ❌ no written procedure | write an incident runbook before pilot |
| No training on customer audio without authorisation | ✅ `ALLOW_CUSTOMER_AUDIO_TRAINING=false`, consent records required | — |
| Data location | ✅ India-region server recommended (Plivo routes Indian calls in-region) | choose an India region |

## Before the first real customer call (blocking)
1. Lawyer sign-off on this table. 2. Provider number series confirmed for service calls + operator intimation + DLT.
3. ~~Build retention purge and customer data export/erase~~ (done 2026-12-25). 4. Processor agreement + brand notice confirmation.
5. Incident (breach) runbook. The demo call to the owner's own number is not blocked by these.

## Sources
[TRAI amendment summary (rootle.ai)](https://rootle.ai/blog/the-february-2025-trai-amendment-voice-ai-compliance/) ·
[TCCCPR 2025 amendments (Sigma Chambers)](https://www.sigmachambers.in/post/2025-tcccpr-amendments-a-renewed-push-by-trai-for-order-in-commercial-communications-1) ·
[DPDP Rules 2025 (Wikipedia)](https://en.wikipedia.org/wiki/Digital_Personal_Data_Protection_Rules,_2025) ·
[DPDP Rules phased timeline (Corpus Juris)](https://www.corpusjurislegal.com/resources/legal-updates/dpdp-rules-notification-2026) ·
[DPDP compliance guide (Scrut)](https://www.scrut.io/post/dpdp-rules).

## Sign-off
| Item | Reviewer | Date |
|---|---|---|
| Telephony route, number series, operator intimation, DLT | | |
| Privacy notice, processor agreement, retention | | |
| Recording, incident runbook | | |
