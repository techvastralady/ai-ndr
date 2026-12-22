# India compliance checklist (must be reviewed before ANY live call)

This is an engineering checklist, not legal advice. A qualified Indian telecom/privacy advisor should review before launch.

## Telecom (TRAI)
- [ ] Calls classified as **service/transactional** (about an existing order), never promotional. Product enforces: no
      offers/upsell content in NDR scripts.
- [ ] Calling entity and each brand registered as required on the provider's DLT / header platform for service calls.
- [ ] Calls originate only from provider-allocated service number series (e.g. 160-series where mandated) through a
      licensed provider route. No SIM boxes, personal SIMs or grey routes.
- [ ] Calling hours enforced per brand (default 09:00–21:00 IST, configurable stricter).
- [ ] Customer preference / DND handling as applicable to service calls; internal opt-out list always honoured.
- [ ] Brand identity stated in the first sentence of every call.

## Data protection (DPDP Act 2023 & Rules)
- [ ] Purpose limitation: customer data used only to resolve the delivery for which it was shared.
- [ ] Lawful basis / notice: brand confirms its privacy notice covers delivery-follow-up calls (stored as consent evidence).
- [ ] Recording disclosure at call start if recording is enabled; recording off by default.
- [ ] Retention policy per brand (default: recordings 30 days, transcripts 90 days, outcomes 1 year) with automatic purge.
- [ ] Data-processing agreement between platform (processor) and each brand (fiduciary).
- [ ] Data subject requests: export/delete a customer's data on request.
- [ ] Breach response procedure documented.
- [ ] **No training on customer recordings** without explicit authorization recorded in the dataset's consent record.

## Records the product keeps
Consent evidence · call purpose · brand identity · timestamps · opt-outs · retention policy · access audit logs.

## Sign-off
| Item | Reviewer | Date |
|---|---|---|
| Telephony route & registration | | |
| Privacy notice & DPA | | |
| Recording & retention | | |
