# PWA-first mandatory AI — product requirements

Status: founder-directed product requirements; implementation and acceptance pending. BUILD gates remain sequential; this document does not unlock B02 or authorize clinical use.

## Product
One installable responsive PWA for Android, iOS, tablets and desktop. AI is a required capability, not an optional subscription. No mandatory paid AI API. Prefer on-device execution; where unavailable, use only an authenticated, institution-approved local AI host. If neither is available, persist the job as blocked/queued, allow manual capture and review, and never simulate AI success. Offline capture and review must survive restart; browser eviction and backup recovery must be tested. No public clinical-data hosting.

## B02 contract requirements (planning only)
Versioned runtime capability report, model manifest (identity, digest, license, runtime, resource requirements), job request/result with encounter/institution scope, source hash, evidence anchors, model provenance, explicit abstention and errors. Runtime states: unavailable, provisioning, ready, queued, running, failed, completed, cancelled. Capability detection is feature testing, not assumed RAM/GPU access. Validate inputs/results at every boundary; all AI candidates remain unverified until clinician approval. Model selection must use a tested allowlist and explicit provisioning approval. No cloud fallback or automatic training on patient records.

## Sequential acceptance amendments
B01: governance and founder-approved enforcement. B02: runtime and extraction contracts with cross-engine fixtures and agreement. B03: clinical backend. B04: local vision/OCR and browser adapters. B05: threat model, authenticated HTTPS local-host pairing, encryption/key lifecycle, CSP, storage eviction, offline recovery and tenant isolation. B06: orchestrate SEE/READ/KNOW/UNDERSTAND/VERIFY/WRITE; durable jobs, idempotency and fail-closed promotion. B07: responsive installable offline PWA and AI manager. B08: LuminaDox source-grounded draft and approval-bound export. B09: PWA installation, local model assets and supported local-host packaging (supersedes Windows-only product packaging, retains gate order). B10: independent Android/iOS/tablet/desktop tests, unavailable runtime and recovery scenarios, synthetic 7/14/30-day encounters. B11: founder internal alpha acceptance; no clinical release authorization.

## Enforcement proposal — requires founder approval
If private-repository required checks cannot be enforced by current plan, retain private visibility; founder alone merges after inspecting exact head SHA, all applicable CI results, scope, PR metadata, screening limits, independent review and preceding gate evidence. No direct main pushes or auto-merge; record explicit acceptance in gate register and preserve rollback SHA. Manual procedure is not technical branch protection. Do not claim it is enforced. Recheck affected PRs against updated main; never weaken ownership merely to pass CI.

## Acceptance boundaries
No real patient records in GitHub, no external agent launch, no cloud clinical inference, no automatic clinical approval. Browser AI compatibility, model performance, clinical LCQI, real handwriting accuracy and time savings NOT MEASURED. No actual runtime implementation is claimed by this document.
