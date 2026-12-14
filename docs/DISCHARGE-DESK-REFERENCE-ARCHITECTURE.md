# Lumina Clinical reference architecture
Founder direction, 14 December 2026: Discharge Desk is the minimum functional reference, not a source-code dependency. Public descriptions reviewed at https://github.com/arnabmedhi/discharge-desk/blob/main/README.md and https://github.com/arnabmedhi/discharge-desk/blob/main/ENGINEERING.md. Production source, prompts and templates are private. No private implementation, screenshots, patient examples or proprietary templates imported. Competitor pilot usage and latency are self-reported.

| Published feature | Lumina stage | State at adoption |
|---|---|---|
| Phone capture, HEIC, worker compression | B07 | planned |
| Resumable uploads and recovery | B06/B07 | planned |
| Stateless web service and isolated case jobs | B06/B09 | process-local Turbo only |
| Native PDF extraction | B04 hybrid preview | experimental |
| Page-labelled transcript and coverage | B04.13 | this implementation |
| Parallel narrative and laboratory extraction | B04.14 | deterministic proposal workers |
| JSON repair, missing and inconsistent output checks | B04.15 | structural only |
| Identity, medication, date, laterality and completeness | B03/B04.16 | source review; no clinical inference |
| Long-file split/parallel recognition | Turbo/B06 | bounded serial model |
| Measured date-column widths, unit templates | B08 | planned |
| Exactly-once registration and result retrieval | B06 | gateway ledger only |
| Partial results and failure recovery | B05/B06 | metadata only |
| Temporary file expiry and secret protection | B05/B09 | planned |
| Run register, measured billed cost and telemetry | B09 | quota ledger only |
| Clinician edit, approve, print and sign | B08/B10 | draft-only |
| Ward onboarding and feedback | B10/B11 | locked |

Lumina differentiators: incremental admission-to-discharge record, evidence geometry, verified investigation trends, medication reconciliation, handover and LuminaDox. Resident logbook and approved research integrations later, not necessary for V1. Basic online-first smartphone PWA, offline capture/recovery; paid provider inactive, Premium disabled. No real patient data until authorized institutional safeguards and independent validation. B04 blocked by real handwriting, critical numerical recognition and end-to-end validation; B05–B11 remain locked. Founder retains merge control; GPT independently implements from public descriptions, with CI and distinct verification passes, not independent human review.

## Pipeline contract
Source-bound, page-labelled raw transcription -> parallel deterministic narrative and lab proposal extraction -> structural validation/repair only -> completeness and missing/ambiguous evidence review -> existing clinician-attested promotion -> longitudinal reconciliation and draft. No model output becomes a verified fact automatically. No inferred date, numerical correction, dose advice, or omitted medicine restoration. Lab grid uses only explicitly written dates and labels; uncertain/undated values remain visible and unassigned. All accepted proposals refer to existing raw rows; rejected or absent pages remain visible. No new authorization or export pathway. B04.17 end-to-end benchmark outstanding.
