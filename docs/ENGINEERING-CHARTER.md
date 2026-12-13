# Lumina Clinical — engineering charter

**Photograph once. Understand accurately. Write professionally. Verify before release.**

Primary outcome: reduce resident retyping while matching the quality of the two AI-assisted reference drafts and preserving clinical truth. The drafts are silver references; only independently adjudicated source facts are gold. Never optimize prose at the expense of accuracy. Smartphone-only online-first PWA with compulsory AI. Start Basic with one approved economical hosted model, server-side keys, configurable quotas and hard spend caps; Premium disabled. No paid activation without founder approval. Offline capture and queued jobs support interruptions. Firebase identity is optional; provider and storage choice pending review.

## Development sequence
1. Establish reproducible baseline, synthetic tests and clinician-approved frozen references.
2. Improve image capture, quality checks, OCR, page-level source links and identity quarantine.
3. Normalize observations without guessing, reconcile medication events and dates, preserve conflicts and negation.
4. Generate section-specific drafts from evidence; independently check unsupported claims and omissions.
5. Render departmental templates; verify pagination and no truncation.
6. Introduce authorized correction memory; train only on separate approved datasets and evaluate on unseen patients and handwriting.
7. Integrate Ward Board, DischargeDesk, LuminaDox and Firebase through documented contracts, not duplicated stores.
8. Validate privacy, authorization, backups, audit trail, usability and clinical output before a controlled pilot.

## Definition of done for each increment
- Scope and acceptance tests specified before implementation.
- Synthetic regression suite passes; report actual test status.
- For changes affecting clinical output, run the same authorized frozen Medicine and OBG references in an institution-approved environment (local only until cloud approval), plus independent unseen cases; report metrics and critical errors. If unavailable, mark NOT MEASURED, not passed.
- Record commit, model/runtime version, prompt/schema version, dataset hash, configuration, latency, corrections and review status. Never publish identifiable records or fine-grained patient outputs.
- Compare like-for-like references and reject critical regressions. No fabricated performance claims.
- Review code and integration/security impact; keep rollback available.

## Gates
Engineering target: LCQI >=95/100 using nine measured dimensions and zero critical errors on evaluated cases; this is a proposed target, not proof of safety. Require independent clinical review, representative unseen cases, tested access controls and hospital authorization before live patient use. The quality gate does not authorize clinical documents. Final approval belongs to the treating clinician and must bind the exact document version. No automatic medication changes, guessed facts, fabricated signatures, or copied facts across patients.

## Repository boundaries
DISCHARGEDESK owns evidence and drafting; surgery-ward-board owns capture and daily workflow; luminadox owns document presentation and editing. Define a versioned interchange contract and enforce identity/role checks server-side. Firebase Spark is for authentication and approved minimal metadata, not model weights or raw records.

## Current verified evidence
GitHub Actions reported success for Clinical foundation checks and Tests at commit 634c01179dc1ced3c308657ad29eb97813ed882f. This verifies synthetic CI status only. Real-image inference and LCQI remain unmeasured. No merge or deployment authorized by this charter.
