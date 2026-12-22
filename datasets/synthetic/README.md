# Synthetic data (no real people)

`ndr_sample.csv` — 25 fictional NDRs (Hindi/Gujarati/English names, mixed-language courier reasons) in the import
format of `backend/app/integrations/csv_import.py`. Phone numbers use the +91 5XXXXXXXXX range, which is not an
Indian mobile range, so they can never ring a real phone. Regenerate with `app.integrations.synthetic.generate_ndrs`.

`nlu_ndr_v1.jsonl` — 234 AI-written, labelled customer replies for intent detection: Hindi (Devanagari + romanised),
Gujarati (script + romanised), English and code-switched mixes; 10 intents, date/address slots, 18 hand-written hard
cases (negation, self-correction, hedging), stable 80/20 train/test split. Regenerate with
`app.lab.synthetic_conversations.generate()`. Known limits: RESCHEDULE_DELIVERY is over-represented (105/234) and
the text has not yet been reviewed by native speakers.
