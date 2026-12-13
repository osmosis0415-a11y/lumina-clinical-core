# B01 acceptance checklist and B02 handoff

Status: pending founder acceptance. PR #12 merged; its five CI categories passed. PR #13 revision 8441559c2fa24b145a14af947116fc2bdf7ec943 passed five CI categories before this document was added; new head requires fresh checks.

## Founder acceptance
- [ ] Review current PR #13 exact head and all applicable CI checks; merge only after success.
- [ ] Explicitly approve manual enforcement in PWA-AI-REQUIREMENTS.md or establish verified required checks. Manual controls are not technical branch protection.
- [ ] Recheck affected PR #11 against current main (historical Change Safety failure is not evidence of a fresh failure against updated main). Keep out-of-scope Windows branch changes blocked; align branch without overwriting contributors' work.
- [ ] Review restricted-file and heuristic secret screening limits; review dependency coverage and status reporting.
- [ ] Record accepted B01 evidence, founder identity, date, main SHA and rollback SHA in gate register. Until then B02–B11 remain locked.

## B02 implementation ticket specification (not started)
Owner GPT; review Claude/Neon/Antigravity. Define provider-neutral request/result envelope referencing existing extraction-v1 source hash and encounter ID; preserve UNVERIFIED status. Server binds authenticated institution and encounter scope, never trusts client identity or provider-supplied provenance. Define Basic-only plan policy (premium disabled), integer quota/cost units, atomic reserve/settle/refund, idempotency key scoped to institution and request digest, provider/model/version and usage provenance, bounded inputs, explicit abstention/error states. No client API keys, unapproved provider calls or clinical promotion. Initial default caps are zero until administrator configures an approved synthetic-data budget. No automatic paid escalation. Acceptance: schema and implementation parity; positive/negative fixtures including cross-tenant, replay, quota race, timeout, provider failure, unsupported claim and mismatched source; reviewed adapter compatibility; recorded approval. No network call or real patient data needed for contract tests.

## Subsequent gate
B03 clinical backend begins only after B02 acceptance. B06 implements gateway orchestration; B07 PWA; B09 installation/backend packaging. Provider selection and actual pricing must be independently checked before activation. No clinical deployment, LCQI or handwriting accuracy claim.
