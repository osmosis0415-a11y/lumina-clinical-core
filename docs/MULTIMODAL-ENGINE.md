# Phase A1 — Hardened Offline Multimodal Vision Engine

**Branch:** `feature/neon-multimodal-intelligence` · **Baseline:** `main` · **Stage:** BUILD ONLY (clinical release permanently blocked)

> **CRITICAL DISCLAIMER:** All tests and `fixture_cqi` scores in this branch use 100% synthetic images and predetermined fixture responses. They validate pipeline logic, geometry, safety quarantines, and security guardrails — **NOT genuine handwriting or OCR accuracy**. Lumina's 9-dimension clinical LCQI and real-image accuracy remain **NOT MEASURED**.

## 1. Security & Clinical Safety Audit Findings (Gemini Increment 1 Archive)

Static inspection of the attached `lumina_clinical_offline_engine_v1.zip` before execution identified zero destructive filesystem scripts or credential-harvesting code, but uncovered **10 critical security, clinical safety, and dependency defects** that were corrected before integration:

| # | Defect Found in Raw Gemini Archive | Hardened Fix Implemented in `dsa/multimodal/` |
|---|---|---|
| 1 | **Permissive token-overlap grounding:** `pipeline.py::_is_grounded_in_evidence` accepted critical clinical claims at 50% substring token overlap, letting fabricated doses/routes/units pass. | Replaced with field-level grounding (`verify_entity_grounded`, `verify_medication_fields_grounded`, `verify_lab_cell_grounded`) verifying drug name, dose, unit, route, frequency, date, and exact numeric tokens individually; unsupported items are moved to `quarantined_items`. |
| 2 | **Unsafe bounding boxes & lost EXIF geometry:** `evidence.py` silently clamped inverted/empty/non-finite boxes; `pipeline.py` substituted `[0.0, 0.0, 1.0, 1.0]` whole-page boxes when evidence was missing; `preprocessing.py` applied `exif_transpose` before recording `original_size`. | `validate_bbox_norm` / `validate_bbox_px` reject inverted, empty, NaN/Inf, boolean, and out-of-bounds boxes. `TransformChain` records EXIF orientation 3x3 step BEFORE transpose. Missing evidence marks `EvidenceStatus.INSUFFICIENT_EVIDENCE` (`bbox = None`) or quarantines the item. |
| 3 | **Missing patient/institution isolation:** `DocumentDeduplicator` stored a single global dict across all patients; no encounter/institution association or wrong-patient quarantine existed. | Every call requires `institution_id` and `encounter_id`; deduplication is scoped strictly to `(institution_id, encounter_id)`. Extracted identity hints remain `UNVERIFIED` and trigger `QUARANTINED_POSSIBLE_WRONG_PATIENT` (emitting zero `extraction-v1` candidates) on conflict. |
| 4 | **Laboratory numerical & unit safety:** `table_extractor.py` allowed silent numeric discrepancies and did not verify individual lab cells/units/dates against source OCR. | `build_extracted_table` verifies every lab cell's exact numeric verbatim string, unit, and date individually, rejects numeric conflicts (`LAB_NUMERIC_REPRESENTATION_CONFLICT`), and never infers missing values or units. |
| 5 | **Medication event-type conflation:** `medication_extractor.py` only had `OrderStatus`, risking confusion between orders, administrations, holds, discontinuations, and discharge medications. | Added explicit `MedicationEventType` (`ORDER`, `ADMINISTRATION`, `WITHHELD`, `DISCONTINUED`, `DISCHARGE_INSTRUCTION`, `UNKNOWN`). Refuses to infer `ADMINISTRATION` from an order or `DISCHARGE_INSTRUCTION` from an inpatient chart. |
| 6 | **Local inference egress & DoS gaps:** `backends.py` allowed arbitrary LAN/RFC1918/`.local`/`.internal`/`0.0.0.0`, used `urllib.request.urlopen` (honoring `HTTP_PROXY` and HTTP redirects!), had unbounded `resp.read()`, and lacked strict JSON validation. | Enforced explicit approved loopback allowlist (`assert_approved_local_endpoint`), disabled proxies (`ProxyHandler({})`) and redirects (`_NoRedirectHandler`), enforced `timeout_sec`, `max_response_bytes` (2 MiB), strict JSON (no `NaN`/`Infinity`, bounded lists), and blocked cloud-routed model IDs. |
| 7 | **Silent acceptance of failed-quality pages:** `pipeline.py` only attached warnings when `passes_quality_gate=False` and still ran extraction. | Pass 0 immediately quarantines failed-quality documents (`QUARANTINED_FAILED_QUALITY`, zero candidates emitted) requiring recapture or explicit named-clinician override (`allow_authorized_quality_override=True, authorized_override_by=...`). |
| 8 | **Schema & extraction-v1 gap:** Output did not map directly to `contracts/extraction-v1.schema.json` and allowed unchecked dict inputs. | Added `to_extraction_v1()` + `validate_extraction_v1_payload()` ensuring every candidate stays `UNVERIFIED`, plus `validate_multimodal_document()` rejecting unexpected properties and unsafe flags. Proposed expanded schema placed in `contracts/proposed/multimodal-extraction-v2.schema.json`. |
| 9 | **Fixture CQI vs Clinical LCQI confusion:** Gemini's `evaluation.py` reported `cqi_score` and `meets_95_target` without separating it from Lumina's 9-dimension LCQI or hashing the dataset. | Renamed to `fixture_cqi` (`metric_kind="engineering_fixture_cqi_not_lcqi"`), sets `lcqi_measured=False` and `clinical_release_allowed=False`, and records `dataset_sha256`, `backend_name`, `model_id`, and `config_snapshot`. |
| 10 | **Heavy incompatible dependencies:** Gemini archive required `opencv-python`, `numpy`, `pydantic`, `jsonschema`, and `Pillow<12` — failing immediately in base Python/CI (`ModuleNotFoundError: No module named 'cv2'`). | Eliminated all 4 heavy dependencies. Entire hardened `dsa/multimodal/` package runs purely on **Python 3.10+ stdlib + `Pillow>=11.0.0,<14.0.0`** (`requirements-multimodal.txt`), matching CI cleanly. |

## 2. Dependency & Local Model License Review
- **Runtime Python dependencies (`requirements-multimodal.txt`):** `Pillow>=11.0.0,<14.0.0` (HPND / MIT-CMU permissive license). Zero other third-party runtime packages required.
- **Candidate local open-weight models (not bundled in Git; verified separately on local hardware):**
  - Qwen3-VL / Qwen3.5 (Apache 2.0)
  - PaddleOCR-VL 1.6 (Apache 2.0)
  - olmOCR 2 (Apache 2.0)
  - GLM-OCR / DeepSeek-OCR 2 (MIT)
  - Gemma 4 (Apache 2.0 — verify specific checkpoint terms before institutional pilot)
  - Note: Avoid models with non-commercial or unclear weight licenses (e.g., verify MinerU2.5-Pro license terms before any institutional use).

## 3. Preserved Foundation Modules
Existing `dsa/local_vision.py`, `dsa/image_preparation.py`, `dsa/batch_capture.py`, `dsa/evidence_ledger.py`, `dsa/benchmark.py`, `dsa/quality_gate.py`, and `contracts/extraction-v1.schema.json` were preserved untouched so all 27 foundation tests continue to pass without regressions.

## 4. Known Limitations
- Pure Pillow ruling-line detection covers bordered clinical tables; borderless whitespace-aligned tables and multi-page PDF rasterization remain future increments.
- Real-image OCR accuracy on frozen Medicine (10-page) and OBG (9-page) local vault cases is **NOT MEASURED**.
- Clinical export and autonomous clinical decisions remain permanently disabled.
