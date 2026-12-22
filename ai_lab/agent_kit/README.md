# NDR agent kit (owner-provided, 2026-12-22)

The owner's advanced call design. This folder is the **source of truth** for how the voice agent talks, decides
and saves results. Code reads from these files; edit them here, not in code.

| File | What it is | Validated |
|---|---|---|
| 1-advanced-system-prompt.md | Agent persona, speaking style, Hinglish traps, emotions, rules R06–R24, call steps, reasons N00–N16, outcomes | read |
| 2-advanced-knowledge-base.md | Lines/answers with `{{placeholders}}` filled from settings | read |
| 3-advanced-functions.json | 9 tool definitions (save_ndr_outcome, update_delivery_details, send_whatsapp, schedule_callback, transfer_to_human, mark_do_not_call, end_call, get_call_context, check_pincode) | parses |
| 4-full-database.sql | 40 tables + 5 views (v_call_context, v_call_queue, …): 17 reasons, 149 intents, 368 phrases, 24 language traps, 24 rules, 55 test cases, 20 conversations, 28 FAQs | loads in SQLite |
| 5-full-database.xlsx | Same data as a spreadsheet for editing | copied |
| 6-training-conversations.jsonl | 20 tool-calling chat examples (OpenAI messages format, end with tool results) | parses |

## Where each piece plugs into the platform

| Kit piece | Platform target | Phase |
|---|---|---|
| Outcomes (15 dispositions) and reason codes N00–N16 | Replace the current 10-intent enum for **call outcomes**; keep intents as NLU labels. `actual_reason_code` + `fake_attempt` stored on call attempts | 6 |
| `courier_remark_map` | Courier reason mapping (`integrations/reasons.py`) → N-codes instead of the 7 generic reasons | 6 |
| intents + intent_phrases + language_traps + number/date words | NLU training/test data: import as an NLU dataset (Dataset Manager) next to `nlu_ndr_v1.jsonl` | 6 |
| decision_rules R06–R24, negotiation, retry_rules | Dialog-manager rule checks (deterministic, unit-tested), e.g. R12 different pincode → transfer, R18 Sunday → Monday | 6 |
| call_states + state_transitions | Dialog state machine | 6 |
| 3-advanced-functions.json | Tool schema the conversation engine calls; each maps to an existing service (save → call outcome + `actions.request_action`, mark_do_not_call → opt-outs, schedule_callback → call task retry, transfer_to_human → escalation) | 6–7 |
| test_cases (55) + qa_criteria + critical_failures | Automated conversation test suite and QA scoring | 6, 9 |
| 6-training-conversations.jsonl | LoRA fine-tuning examples for the small LLM (Qwen3.5) + regression tests | 6 |
| settings / couriers (attempts, Sunday, open box, UPI) | Per-brand agent settings (Phase 8 Voice Configuration page) | 8 |
| whatsapp_templates, send_whatsapp | Mock only. Sending real WhatsApp messages needs owner approval | 7+ |
| customers/orders/shipments sample rows | Treat as demo data only; confirm they are fictional before any use | — |

## Rules kept from the platform
- `send_whatsapp`, transfers and real calls stay mocked until approved (APPROVAL_REQUIRED.md).
- "Saved/done" is only said after the save succeeds (matches the platform's "confirmed only from adapter" rule).
- `enabled_languages`: Gujarati lines are used only after a native speaker checks them (`regional_lines.checked_by_native`).

## Language scope (owner decision, 2026-12-22)
Hindi, English and Hinglish only. Gujarati is out of scope; ignore Gujarati rows in `regional_lines`.
