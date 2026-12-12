# Claude clinical engine (experimental, synthetic data only)

Owner: Claude · Branch: `feature/claude-clinical-engine` · Status: BUILD, draft only, clinical release blocked.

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
`dsa.clinical_engine.run(encounter, facts, institution=None, generator=None)` runs all stages. No network, no file I/O, no paid API. Every output has `final_export_allowed: False`; verifier output also has `release_blocked: True` and `clinician_approval_required: True`.

## Safety behaviour (all covered by tests/test_clinical_engine.py)
- Unknown dates stay `None`; `date_as_written` is never auto-converted.
- Unverified, duplicate-ID, empty, other-patient and other-institution facts are excluded from drafting and reported.
- Negation (`assertion="absent"`) and uncertainty (`"uncertain"`) are first-class and rendered explicitly.
- Conflicts are never resolved; they render as `UNRESOLVED CONFLICT` / `MULTIPLE VALUES` with every source ID, and the verifier fails the draft if any conflict is hidden.
- Empty sections render `[Not documented in verified evidence]`; nothing (diagnosis, follow-up, advice) is generated without evidence.
- Verifier critical checks: missing/unknown evidence, numbers not in cited facts (cited dates are stripped first so their digits cannot whitelist other numbers), dropped or introduced negation, dropped uncertainty, medication named but not cited, conflict claims that don't match a reconciled conflict, placeholder abuse, document edited after drafting, evidence set changed, mixed-patient/institution input.
- `document_hash` is deterministic so a future clinician approval can bind to the exact version.

## Generator interface (for a future local model)
`generator(section, items) -> [{"text": str, "evidence_ids": [str], "kind": "fact"|"uncertain"}]`. Output is untrusted: conflicts are always rendered deterministically and every generated claim must pass `verify()`.

## Known limitations (not solved)
- The verifier is lexical. It catches fabricated numbers, negation flips and uncited drug names, but **not** a new clinical event stated without numbers (e.g. "patient was transfused"). A semantic entailment check is needed before any generator is enabled.
- Field naming (`lab.hemoglobin_g_dl`, `medication.<drug>` with `{"action": ...}`) is a proposed convention, not an agreed contract. Units-in-field-name is provisional.
- Medication reconciliation only orders events and flags discharge-after-stop; no dose logic, no recommendations (by design).
- Synthetic tests only. Real-image accuracy, LCQI and review time are **NOT MEASURED**.

## Task record
| ID | Task | Acceptance | Dependencies | Evidence | Blockers |
|---|---|---|---|---|---|
| CCE-1 | Harden evidence ledger | Existing 9 tests unchanged and passing; typed fields; unknown dates; assertion; institution scope | none | test_evidence_ledger + LedgerHardeningTests | none |
| CCE-2 | Candidate promotion | extraction-v1 validated; reviewer + encounter confirmation required | GPT contract | IntakeTests | Contract allows null region; Neon parser currently rejects empty region and emits `""` dates instead of `null` |
| CCE-3 | Reconciliation + chronology | No auto-resolution; undated bucket; window flags | CCE-1 | Reconciliation/ChronologyTests | none |
| CCE-4 | Narrative + verifier | Every claim cited; adversarial generator outputs caught | CCE-3 | NarrativeAndVerifierTests | Semantic check (see limitations) |
