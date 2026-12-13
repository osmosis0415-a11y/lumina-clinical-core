# Claude clinical engine (experimental, synthetic data only)

Owner: Claude · Branch: `feature/claude-clinical-engine` · Status: BUILD, draft only, clinical release blocked.

> Current status (smartphone PWA, online Basic AI) and compatibility analysis: `docs/CLAUDE-HANDOFF.md` §0, authoritative where this page differs. Offline/local-only statements below are historical.

## Pipeline
```
UNVERIFIED candidate (extraction-v1)
  -> fact_intake.promote()      named reviewer confirms encounter, value, date (or None), region
  -> evidence_ledger            typed Fact, scope checks, flags, evidence_hash
  -> reconciliation.reconcile() groups by field/date, preserves CONFLICT / MULTIPLE_VALUES / UNCERTAIN
  -> chronology.build_timeline() dated days + separate undated bucket, encounter-window flags
  -> narrative.draft()          section claims, each citing evidence IDs; optional local generator
  -> claim_verifier.verify()    independent recheck against original Facts
```
`dsa.clinical_engine.run(encounter, facts, institution=None, generator=None, entailment=None)` runs all stages. No network, no file I/O, no paid API. Every output has `final_export_allowed: False`; verifier output also has `release_blocked: True` and `clinician_approval_required: True`.

## Safety behaviour (all covered by tests/test_clinical_engine.py)
- Unknown dates stay `None`; `date_as_written` is never auto-converted.
- Unverified, duplicate-ID, empty, other-patient and other-institution facts are excluded from drafting and reported.
- Negation (`assertion="absent"`) and uncertainty (`"uncertain"`) are first-class and rendered explicitly.
- Conflicts are never resolved; they render as `UNRESOLVED CONFLICT` / `MULTIPLE VALUES` with every source ID, and the verifier fails the draft if any conflict is hidden.
- Empty sections render `[Not documented in verified evidence]`; nothing (diagnosis, follow-up, advice) is generated without evidence.
- Verifier critical checks: missing/unknown evidence, numbers not in cited facts (cited dates are stripped first so their digits cannot whitelist other numbers), dropped or introduced negation, dropped uncertainty, medication named but not cited, conflict claims that don't match a reconciled conflict, placeholder abuse, document edited after drafting, evidence set changed, mixed-patient/institution input.
- `document_hash` is deterministic so a future clinician approval can bind to the exact version.

## Local model (optional)
`dsa.local_generator.make_ollama_generator(model=...)` connects a model served by Ollama on this machine. Loopback http only, no proxy, no redirects, cloud-routed model names refused. If the model is down or returns bad output, drafting falls back to the deterministic text (`generator_error` says why). The model can only produce `fact`/`uncertain` claims; conflicts and empty-section placeholders come from the engine. No model has been benchmarked; the default name is a placeholder.

## Access, audit, approval
- `access_control`: one active session per user (a new login revokes the old one); deny-by-default checks for role, institution and encounter assignment. Roles: `resident` (view, verify, draft), `treating_clinician` (+ approve), `auditor`. Identity-token verification happens before this module.
- `audit_log`: append-only hash chain; stores IDs and hashes only, never clinical values.
- `approval`: treating clinician only; requires source-review attestation, zero critical issues, zero unresolved conflicts and an unchanged document hash. Export stays disabled in BUILD.

## Generator interface (for a future local model)
`generator(section, items) -> [{"text": str, "evidence_ids": [str], "kind": "fact"|"uncertain"}]`. Output is untrusted: conflicts are always rendered deterministically and every generated claim must pass `verify()`.

## Known limitations (not solved)
- The verifier is still lexical. It now flags any word not found in the cited evidence (so "patient was transfused" is caught), which is strict and will also flag legitimate rewording. It cannot judge meaning (e.g. evidence words recombined into a false statement). The `entailment` hook accepts a local entailment model; none is connected or evaluated.
- Sessions are in memory; they must be stored server-side before a pilot. Encryption at rest is not implemented here: use full-disk encryption or a vetted library on the authorized local server (founder decision; no home-made cryptography).
- Field naming is a proposal (`docs/proposals/FACT-FIELD-CONVENTIONS.md`), not an agreed contract.
- Medication reconciliation only orders events and flags discharge-after-stop; no dose logic, no recommendations (by design).
- Synthetic tests only. Real-image accuracy, LCQI and review time are **NOT MEASURED**.

## Task record
| ID | Task | Acceptance | Dependencies | Evidence | Blockers |
|---|---|---|---|---|---|
| CCE-1 | Harden evidence ledger | Existing 9 tests unchanged and passing; typed fields; unknown dates; assertion; institution scope | none | test_evidence_ledger + LedgerHardeningTests | none |
| CCE-2 | Candidate promotion | extraction-v1 validated; reviewer + encounter confirmation required | GPT contract | IntakeTests | Contract allows null region; Neon parser currently rejects empty region and emits `""` dates instead of `null` |
| CCE-3 | Reconciliation + chronology | No auto-resolution; undated bucket; window flags | CCE-1 | Reconciliation/ChronologyTests | none |
| CCE-4 | Narrative + verifier | Every claim cited; adversarial generator outputs caught | CCE-3 | NarrativeAndVerifierTests | Meaning-level check (see limitations) |
| CCE-5 | Local generator adapter | Loopback only; hallucinations caught; safe fallback | CCE-4 | test_local_generator | No model benchmarked |
| CCE-6 | Sessions, authorization, audit, approval | One session per user; deny by default; tamper-evident log; hash-bound approval | CCE-4 | test_security_backend | Persistent storage, token verification, encryption at rest |
| CCE-7 | Field conventions | Proposal agreed by GPT and Neon | GPT, Neon | proposal doc | Awaiting agreement |

## Not doable from this branch
- Frozen Medicine/OBG evaluation, LCQI, critical errors, time saved, review time: need the authorized local vault and a running model. **NOT MEASURED.**
- App integration (DischargeDesk, Ward Board, LuminaDox): not authorized.
