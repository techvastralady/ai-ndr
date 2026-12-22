# Synthetic data (no real people)

`ndr_sample.csv` — 25 fictional NDRs (Hindi/Gujarati/English names, mixed-language courier reasons) in the import
format of `backend/app/integrations/csv_import.py`. Phone numbers use the +91 5XXXXXXXXX range, which is not an
Indian mobile range, so they can never ring a real phone. Regenerate with `app.integrations.synthetic.generate_ndrs`.
