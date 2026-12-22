# Synthetic data (no real people)

`ndr_sample.csv` — 25 fictional NDRs (regional Indian names, Hindi/English/Hinglish courier reasons) in the import
format of `backend/app/integrations/csv_import.py`. Phone numbers use the +91 5XXXXXXXXX range, which is not an
Indian mobile range, so they can never ring a real phone. Regenerate with `app.integrations.synthetic.generate_ndrs`.

`nlu_ndr_v2.jsonl` — 149 AI-written, labelled customer replies for intent detection: Hindi (Devanagari),
Hinglish (romanised), English and code-switched Hindi-English; 10 intents, date/address slots, 18 hand-written hard
cases (negation, self-correction, hedging), stable 80/20 train/test split. Regenerate with
`app.lab.synthetic_conversations.generate()`. v1 (with Gujarati) was removed when Gujarati went out of scope
(owner decision 2026-12-22). Known limits: RESCHEDULE_DELIVERY is over-represented (68/149) and the text has not
yet been reviewed by native speakers. Phase 6 adds the agent kit's labelled phrases (`ai_lab/agent_kit`).
