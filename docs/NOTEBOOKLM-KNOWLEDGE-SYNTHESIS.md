# NotebookLM Knowledge Synthesis — Engineering, Compliance & Clinical Safety Rules

**Source:** User-authorized `Lumina - Gemini Notebook` (112 public technical/regulatory/terminology sources; zero PHI; Studio artifact staged at `docs/proposals/lumina_know_specs_v1.json`).  
**Owner:** Antigravity (`feature/antigravity-integration`) · **Stage:** BUILD ONLY (clinical release blocked)

## 1. Lumina KNOW Safety Rule Spec (`docs/proposals/lumina_know_specs_v1.json`)
19 structured clinical-safety reference rules (`schema_version: 1.0.0`) strictly separating `general_reference_knowledge` from grounded `patient_evidence` (never inferring patient facts from reference rules alone):

- **Error-Prone Abbreviations (`KNOW-ABBR-001..004`):** `U/u/IU` (never coerce `6U -> 60 units`), `µg/ug` vs `mg` (1,000x overdose guard), trailing zeros `X.0 mg` & naked decimals `.X mg`, NABH hospital-approved abbreviation lists only (`MS` disambiguation).
- **Indian Clinical Notation (`KNOW-IND-001..003`):** `OD/BD/TDS/QID/HS/SOS/STAT/AC/PC` (flag ophthalmology `OD` conflict), `x/7, x/52, x/12` & `1-0-1` regimens, single-line strike-throughs recorded as `superseded` and excluded from active orders (NABH / IPC §193 audit traceability).
- **Negation & Uncertainty (`KNOW-NEG-001..002`, `KNOW-UNC-001`):** ConText/NegEx clause boundaries (`ABSENT` vs `PRESENT`, terminating at `but`/pseudo-negations), experiencer/temporality separation (`FAMILY_MEMBER` / `HISTORICAL`), uncertainty markers (`?`, `R/O`, `suspect`).
- **Meds, Labs & Dates (`KNOW-MED-001..002`, `KNOW-LAB-001..002`, `KNOW-DATE-001`):** Explicit `discontinued_medications` reconciliation, brand-to-generic INN mapping without inventing indications, LOINC + UCUM unit checks without silent unit coercion, specimen-timestamp binding (no ungrounded eGFR), Indian `DD/MM/YYYY` -> ISO 8601 `YYYY-MM-DD` validated against `admission <= procedure <= discharge`.
- **Priority Specialties (`KNOW-SPEC-SURG/OBG/PAED/DERM-001`):** Surgery (`POD #N`, `NPO/NBM`, drains/implants), OBG (`GTPAL/GPA`, `LMP/EDD`, `LSCS`, `PIH -> Gestational Hypertension`), Paediatrics (metric `kg/g`, `mg/kg/dose|day`, explicit `mg/mL` concentration before `mL` conversion), Dermatology (objective morphology without unstated diagnosis; `1 FTU ≈ 0.5 g / ~2% BSA`).

## 2. India Healthcare Regulatory & B05 Security Checklist
Synthesized from the NotebookLM regulatory report (DPDP Act 2023 & Rules 2025, CDSCO MDSW July 2026, ABDM/NRCeS FHIR v6.5.0, NMC 2026, CERT-In):

| Framework | Engineering & Operational Requirement for Lumina B05–B11 |
|---|---|
| **DPDP Act 2023 & Rules 2025** | Server-side RBAC, vendor DPAs for any hosted Basic-tier AI provider, ≥1-year access logging, explicit reconciliation of data erasure rights with statutory medical record retention, zero browser-cached PHI. |
| **CDSCO Final MDSW Guidance (July 2026)** | Keep intended use strictly clinical documentation assistance (zero autonomous diagnosis/triage/treatment) so Lumina stays outside SaMD/SiMD scope; disclose synthetic vs. real-world evaluation datasets honestly. |
| **ABDM / NRCeS FHIR R4 IG v6.5.0** | Future interchange aligned with `DischargeSummary` and `DiagnosticReport` bundles using LOINC/UCUM/ICD/SNOMED CT (note: SNOMED CT redistribution requires NRCeS India affiliate license; LOINC requires Regenstrief notice). |
| **NMC Accountability & Digital Signatures** | RMP retains full clinical responsibility; every draft claim must link to source evidence, and final clinician approval must bind to an immutable document hash (IT Act 2000 e-signature readiness). |
| **CERT-In Directions (2022) & Nov 2026 Guidelines** | 6-hour cyber-incident response runbook, 180-day rolling logs stored within India, NTP-synchronized server timestamps, SBOM/AIBOM tracking (`CISG-2024-02`), and AI security auditing (`CISG-2026-04`). |

## 3. Mobile-First Online AI & Licensing Guidance (Aligned with `docs/PWA-AI-REQUIREMENTS.md`)
- **Pure Mobile Smartphone PWA + Thin HTTPS Server:** Residents interact strictly via an installable portrait Android/iOS PWA (camera-first capture, bottom navigation, offline capture queue, zero API keys in browser, zero PHI in Service Worker cache). All multimodal LLM inference runs server-side behind authenticated quotas & spend caps — starting with one economical Basic-tier hosted model during fictional-data BUILD trials, with the same provider-neutral adapter supporting future hospital-hosted on-prem GPU inference.
- **Model & License Hygiene:** For open-weight hosted/on-prem deployments, prefer **Apache 2.0 / MIT** stacks (`PaddleOCR-VL-1.6`, `GLM-OCR`, `Qwen3-VL`, `MedGemma 2 / Gemma 4`) and avoid unvetted license-propagation risks (`Gemma 3` synthetic output derivative clause; `Qwen2.5-VL` commercial MAU/jurisdiction terms).
- **Neuro-Symbolic Shorthand Disambiguation (B04):** Combine deterministic Schwartz-Hearst parenthetical extraction + hospital-scoped abbreviation inventories (per CASI/CARD findings showing >83% local majority sense) + downstream ConText/NegEx assertion checks; separate **omissions** from **hallucinations** in evaluation.

## 4. NotebookLM Import Caveat
23 of the 112 web links in the notebook (including several regulatory PDF URLs) were marked `ERROR (i)` by NotebookLM's importer; legal/regulatory interpretations above are engineering checklist summaries, **not legal advice**, and require formal institutional legal review before any live patient pilot.
