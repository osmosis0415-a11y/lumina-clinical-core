# B03 clinical intelligence — Claude owner, GPT review

Starts only after founder merges B02 acceptance record. Synthetic BUILD only. Reuse dsa/records.py, evidence_ledger.py, reconciliation.py, chronology.py, narrative.py, claim_verifier.py and clinical_engine.py. Current EncounterStore is in-memory, not a production patient database.

## First implementation increment
1. Add an authenticated read-only encounter timeline projection from active verified facts. Include exact source references and unknown-date bucket; do not infer missing dates. No cross-tenant access, no caller-supplied reviewer identity.
2. Test corrections/retractions, conflicting assertions, foreign encounters, missing dates and deterministic ordering. Preserve original units and source pages. Do not invent medication events or diagnoses.
3. Review mutable input aliasing in EncounterStore.add_fact (Fact is frozen but nested value/anchors may be mutable), and unanchored reviewer page bounds; add regression tests and fix under Claude ownership.
4. Review AI draft evidence snapshot consistency during concurrent edits and prevent fallback text being represented as successful AI output. Retain explicit draft-only status and approval bound to current evidence.

## Later B03 increments
Medication reconciliation, investigation trends without unapproved unit conversion, structured conflict and missing-data review, correction history and audit integrity, encounter persistence reference and restart tests. All clinical output requires treating clinician review. Production security belongs to B05; integrated jobs B06; no real patient data, paid provider, or clinical release. Acceptance requires current-head CI, synthetic adverse cases and recorded review. Independent clinical validation remains separate.

## Acceptance candidate — 14 December 2026 IST
Baseline main c2e492a35cb4730952a8e0e09f9f506918ee7f28, PR #31 foundation CI 49175194277: 247 discovered, 246 passed, one conditional skip; five categories green. New candidate uses existing fictional A (7-day medicine), B (14-day OBG), C (30-day complex surgery) fixtures and adds daily anchored evidence promotion, SQLite restart, read-only review, conflict correction, draft and approval refusal/acceptance tests. Case B must remain blocked for missing advice/follow-up. Shared approval boundary now refuses missing essentials and grouped conflicts, including procedure-date conflicts. Fresh CI and Claude review required before acceptance. Snapshot implementation deliberately retained for synthetic BUILD; normalization, persistent identity and request idempotency deferred to B05/B06, with no production authorization. No real OCR, live AI or independent clinical accuracy measured. Gate register remains B03 active until exact candidate results are recorded and founder merges closure; no premature B04 unlock.
