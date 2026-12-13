# Agent handoff — Lumina Clinical Mobile
Effective 14 December 2026 IST. Read this file at the beginning of every assignment, then check main, current PRs and gate register. Founder decisions supersede older offline-only and Windows plans.

## Product decisions
Smartphone-only Android/iOS PWA; portrait and one-handed camera-first workflow. Online AI compulsory; offline capture/recovery, not fabricated offline AI. Basic first: single economical multimodal provider via server-side adapter, provider/model not yet selected or activated. Premium disabled; later configurable entitlements, higher quotas and optional stronger models. No automatic paid escalation. Default spend cap zero until explicitly configured. Existing Windows branch is deferred, preserved, not a V1 dependency.
Workflow: patient -> camera/multiple PDFs -> source validation -> AI extraction -> unverified evidence candidates -> clinician review -> timeline/reconciliation -> source-grounded discharge draft -> version-specific clinician approval -> LuminaDox PDF/DOCX/mobile sharing. No diagnosis or prescribing. Use approved hospital template; no invented facts, dates, units or medication events.
## Ownership and sequential work
| Gate | Owner | Deliverable |
|---|---|---|
| B01 | GPT/founder | Governance and explicit enforcement acceptance |
| B02 | GPT, Claude review | Versioned extraction/evidence and provider-neutral job, quota, usage and entitlement contracts; positive/negative tests |
| B03 | Claude | Clinical backend, encounter isolation, persistent timeline, reconciliation |
| B04 | GPT, Claude review | Mobile image/PDF quality, OCR/vision adapter, source anchors and abstention |
| B05 | Claude/GPT | HTTPS, server-side keys, authorization, encryption, tenant isolation, recovery, provider safeguards, quota enforcement |
| B06 | GPT, Claude backend | Unified SEE/READ/KNOW/UNDERSTAND/VERIFY/WRITE pipeline, persistent jobs and idempotency |
| B07 | GPT | Installable mobile PWA, capture, review, AI progress, offline recovery |
| B08 | GPT, Claude review | LuminaDox template fidelity, approval-bound export |
| B09 | GPT, Claude backend | Android/iOS installation and backend packaging |
| B10 | GPT/Claude cross-review; independent reviewer required | Independent frozen synthetic 7/14/30-day encounters, Android/iOS, failure and recovery tests |
| B11 | Founder/GPT | Internal fictional-data alpha acceptance |
No gate advances without recorded evidence and founder acceptance of prior gate. No parallel competing implementations. GPT alone active; Claude paused, Gemini, Neon, Antigravity and Copilot development assignments discontinued. Ownership table is historical where it names Claude; GPT assumes all implementation and engineering verification duties. Self-review plus CI does not replace independent validation. Preserve legacy branches and PRs without merging. Cross-review is not independent clinical validation. Do not launch external agents automatically.
## Current baseline
B01 and B02 accepted. B03 closure candidate records PR #32 exact-head CI: 265 tests discovered, 264 passed, one conditional skip, zero failures; three longitudinal cases matched expected approval outcomes. B03 closure merged in PR #33, all five CI categories passed. B04 active. GPT owns vision and verification; Claude review unavailable; no live provider or spending authorized. B05–B11 locked. See gate register for storage redesign and genuine serial result adjudication requirements before pilot.
## Engineering rules
No real patient records, credentials, model weights or private reference data in GitHub. Fictional data only; no unapproved external clinical inference. Server binds tenant/encounter and source provenance; provider output is untrusted. Never send API keys to client; quotas atomic, no PHI in billing logs. No clinical record service-worker caching; storage eviction and interrupted upload recovery must be tested. No clinical release or paid activation without explicit authorization. LCQI, real handwriting accuracy and time savings NOT MEASURED.
Every agent reports issue, branch, exact commit, changed files, dependencies, actual test commands/results, CI URLs, limitations, rollback and next bounded task. Distinguish committed, CI-tested and independently verified. Read the latest main and relevant feature branch before edits. Founder alone merges. If conflicting scope or missing evidence, stop and report rather than bypass governance.
