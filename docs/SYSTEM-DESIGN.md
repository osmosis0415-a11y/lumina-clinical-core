# Lumina MVP — combined high- and low-level design

Founder direction: 15 December 2026 IST. BUILD planning; effective on founder merge.
Tracking: issue #92. Baseline: 63dbc1de5d7b3ff9f0e1b5fd2ab97e4ccc7f1754.
Existing product requirements, contracts, governance, gate register and release gates retain authority. This plan does not unlock a gate.

## Deployment shape

One Android/iOS portrait PWA -> authenticated HTTPS boundary -> one modular Python backend -> SQLite persistence and approved protected source storage. Local fictional development first. Intended V1 still requires online AI through one approved server-side model adapter; offline capture and recovery, not fabricated offline results. Local experiments reuse pinned Florence inference. No paid service, hosting, account or dependency activation here. FastAPI is a proposed B06 interface choice, subject to dependency and security review. No microservices, separate distributed queue, Kubernetes, or new frontend framework required.

## Reuse existing modules

| Responsibility | Existing reference | Integration |
|---|---|---|
| Identity and encounter | dsa/access_control.py | Require trusted session and assignment on every call |
| Capture and provenance | dsa/source_ingestion.py | Validate bytes, source SHA-256, page geometry |
| AI request | dsa/ai_gateway.py | Enforce quotas, approved model, idempotency binding, usage ledger |
| OCR | dsa/turbo_engine.py, dsa/florence_clinical.py | Preserve primary recognition; secondary remains experimental |
| Extraction | dsa/dual_extraction.py | Unverified proposals, no clinical promotion |
| Clinical state | dsa/persistent_records.py | Verify sources and numeric readback, maintain history and timeline |
| Draft | dsa/narrative.py, dsa/claim_verifier.py | Evidence-linked claims and explicit missing sections |
| Output | LuminaDox contract/integration | Exact-version clinician approval before PDF/export; pending B08 |

## Single vertical workflow

Create fictional encounter -> upload images/PDFs -> bind original digest and page anchors -> request approved inference -> show unverified candidates -> reviewer explicitly verifies or corrects source -> store scoped facts -> reconcile longitudinal events -> generate draft -> check claims and completeness -> authorized treating clinician approves exact version -> render only that approved version. Missing evidence, invalid numbers, scope violations, unresolved conflicts and stale approvals fail closed. Resident cannot grant final approval. Corrections invalidate stale drafts. No diagnosis or prescription generation.

## Data and runtime boundaries

Reuse versioned contracts instead of duplicating stores or schemas. Current SQLite snapshots and separate usage tables are development references, not production architecture. B05 must redesign quadratic snapshot growth using normalized events or bounded checkpoints, external protected head seal, durable identity/assignments, encryption, retention and recovery. Logical single database system does not require combining sensitive source bytes and metering into one physical file. B06 must provide transactional durable jobs and replay semantics; process-local coordinator is not durable. No sensitive records in PWA service-worker cache; no browser API keys or public record hosting. Protect original source artifacts and provenance; no patient data in GitHub or unapproved AI services.

## MVP boundaries

One department initially (proposed general medicine, existing fixtures), one approved template, one user journey, Basic-first. Defer Premium, billing, multi-provider routing expansion, advanced personalization activation, hospital analytics and native desktop/Windows packaging. Preserve current tenant boundaries, clinical safety and independent validation. All initial runs fictional only. A working demo is not clinical release or gate acceptance.
