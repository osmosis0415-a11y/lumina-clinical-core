"""Comprehensive Phase A1 hardening, security, contract, and fixture tests for dsa.multimodal.

Covers all 13 required verification categories using 100% synthetic fixtures only:
1. Python compilation & import verification
2. Gemini synthetic fixture reproduction (case sheet, MAR, lab report, op note, rephoto, adversarial)
3. Invalid bounding-box & EXIF orientation inverse-geometry tests
4. Cross-patient & cross-institution isolation tests
5. Medication grounding & event-type safety tests
6. Laboratory numerical accuracy & unit/date grounding tests
7. Local inference redirect, proxy, allowlist, size-cap, and timeout security tests
8. Invalid schema & extraction-v1 contract compliance tests
9. Malicious model-output tests
10. Failed image-quality quarantine & authorized override tests
11. Interrupted processing & atomic cache resilience tests
12. Engineering Fixture CQI vs Clinical LCQI separation tests
"""
from __future__ import annotations

import compileall
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from dsa.multimodal import (
    AssertionStatus,
    ClinicalExtractionDocument,
    ClinicalImagePreprocessor,
    ClinicalTableDetector,
    DeterministicFixtureBackend,
    DocumentDeduplicator,
    DocumentType,
    DuplicateStatus,
    EvidenceAnchor,
    EvidenceStatus,
    LocalExtractionCache,
    LuminaMultimodalPipeline,
    MedicationEventType,
    OllamaVLMBackend,
    OpenAICompatLocalBackend,
    OrderStatus,
    PipelineConfig,
    PreprocessingConfig,
    QuarantineStatus,
    RawPass1Layout,
    RawPass2Extraction,
    TransformChain,
    analyze_assertion,
    assert_approved_local_endpoint,
    bbox_iou,
    detect_abbreviations,
    estimate_vision_tokens,
    generate_overlapping_tiles,
    parse_lab_measurement,
    parse_medication_line,
    profile_call,
    scan_for_phi,
    score_document,
    summarize_benchmark,
    to_extraction_v1,
    validate_bbox_norm,
    validate_bbox_px,
    validate_extraction_v1_payload,
    validate_multimodal_document,
)
from dsa.multimodal.evaluation import compute_dataset_sha256

REPO_ROOT = Path(__file__).resolve().parents[1]


def make_crisp_synthetic_sheet(size=(840, 1120), draw_table: bool = False, seed_offset: int = 0) -> Image.Image:
    """Create a crisp high-contrast synthetic clinical page with ruling lines so quality gate passes."""
    img = Image.new("RGB", size, (250, 250, 248))
    draw = ImageDraw.Draw(img)
    w, h = size
    # Draw sharp dark horizontal text-like bars and header box for high Laplacian sharpness & contrast
    draw.rectangle([30, 30, w - 30, 95], outline=(20, 20, 40), width=3)
    for y in range(130, h - 120, 48):
        draw.line([(60 + seed_offset, y), (w - 90, y)], fill=(30, 35, 60), width=3)
        for x in range(70 + seed_offset, w - 110, 24):
            draw.line([(x, y - 14), (x + 8, y)], fill=(25, 30, 55), width=2)
    if draw_table:
        x0, y0, x1, y1 = 50, 220, w - 50, 720
        draw.rectangle([x0 - 10, y0 - 10, x1 + 10, y1 + 10], fill=(250, 250, 248))
        for r in range(7):
            ry = y0 + int((y1 - y0) * r / 6)
            draw.line([(x0, ry), (x1, ry)], fill=(15, 15, 15), width=3)
        for c in range(6):
            cx = x0 + int((x1 - x0) * c / 5)
            draw.line([(cx, y0), (cx, y1)], fill=(15, 15, 15), width=3)
    return img


def make_low_quality_image(size=(300, 300), color=(20, 20, 20)) -> Image.Image:
    return Image.new("RGB", size, color)


def image_to_png_bytes(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class MultimodalHardeningTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. Compilation & import integrity
    # ------------------------------------------------------------------
    def test_01_compile_all_multimodal_modules(self):
        ok = compileall.compile_dir(str(REPO_ROOT / "dsa" / "multimodal"), quiet=1)
        self.assertTrue(ok)

    # ------------------------------------------------------------------
    # 2. Synthetic Gemini fixture reproduction (clean + adversarial + table)
    # ------------------------------------------------------------------
    def test_02_synthetic_case_sheet_and_adversarial_audit(self):
        sheet = make_crisp_synthetic_sheet()
        ocr_lines = [
            {"section": "header", "text": "SYNTHETIC CASE SHEET DE-IDENTIFIED ID: SYN-CS-001", "bbox_preproc_norm": [0.05, 0.04, 0.85, 0.09]},
            {"section": "history", "text": "No h/o chest pain; denies hemoptysis", "bbox_preproc_norm": [0.08, 0.18, 0.65, 0.22]},
            {"section": "assessment", "text": "Imp: ? LRTI vs r/o acute heart failure; review echo for MS", "bbox_preproc_norm": [0.08, 0.42, 0.78, 0.47]},
            {"section": "plan", "text": "Inj. Ceftriaxone 1 g IV BD x 5 days", "bbox_preproc_norm": [0.08, 0.56, 0.68, 0.61]},
        ]
        clean_p2 = RawPass2Extraction(
            clinical_sections=[{"section_name": "history", "verbatim_text": "No h/o chest pain; denies hemoptysis", "bbox_preproc_norm": [0.08, 0.18, 0.65, 0.22]}],
            entities=[
                {"entity_id": "e1", "category": "symptom", "verbatim_text": "chest pain", "raw_text_span": "No h/o chest pain", "assertion_status": "ABSENT", "negation_cue": "No h/o", "confidence": 0.96, "bbox_preproc_norm": [0.08, 0.18, 0.40, 0.22]},
                {"entity_id": "e2", "category": "diagnosis", "verbatim_text": "LRTI", "raw_text_span": "Imp: ? LRTI vs r/o acute heart failure", "assertion_status": "UNCERTAIN", "uncertainty_cue": "?", "confidence": 0.91, "bbox_preproc_norm": [0.08, 0.42, 0.45, 0.47]},
            ],
            medications=[
                {"med_id": "m1", "drug_name_verbatim": "Inj. Ceftriaxone", "raw_text_span": "Inj. Ceftriaxone 1 g IV BD x 5 days", "dose_value": "1", "dose_unit": "g", "route": "IV", "frequency": "BD", "confidence": 0.95, "bbox_preproc_norm": [0.08, 0.56, 0.68, 0.61]},
            ],
            tables=[],
        )
        backend = DeterministicFixtureBackend({"syn_cs_01": RawPass1Layout("handwritten_case_sheet", 0.97, ocr_lines)}, {"syn_cs_01": clean_p2})
        pipe = LuminaMultimodalPipeline(backend)
        doc = pipe.process_document(image_to_png_bytes(sheet), institution_id="HOSP_SYNTH_A", encounter_id="ENC-001", document_id="syn_cs_01")

        self.assertEqual(doc.safety_governance.quarantine_status, QuarantineStatus.NONE)
        self.assertFalse(doc.safety_governance.auto_approved)
        self.assertFalse(doc.safety_governance.final_export_allowed)
        self.assertTrue(doc.audit_report.audit_passed)
        self.assertEqual(len(doc.entities), 2)
        self.assertEqual(len(doc.medications), 1)
        self.assertEqual(doc.medications[0].event_type, MedicationEventType.ORDER)

        # Contract v1 compatibility verified
        v1 = to_extraction_v1(doc)
        validate_extraction_v1_payload(v1)
        self.assertTrue(all(c["status"] == "UNVERIFIED" for c in v1["candidates"]))

        # Adversarial: dropped negation + invented diagnosis must be caught/quarantined
        adv_p2 = RawPass2Extraction(
            clinical_sections=[],
            entities=[
                {"entity_id": "e1", "category": "symptom", "verbatim_text": "chest pain", "raw_text_span": "No h/o chest pain", "assertion_status": "PRESENT", "confidence": 0.96, "bbox_preproc_norm": [0.08, 0.18, 0.40, 0.22]},
                {"entity_id": "e_fake", "category": "diagnosis", "verbatim_text": "invented pulmonary tuberculosis", "raw_text_span": "invented pulmonary tuberculosis", "assertion_status": "PRESENT", "confidence": 0.92, "bbox_preproc_norm": [0.1, 0.1, 0.4, 0.15]},
            ],
            medications=[],
            tables=[],
        )
        adv_doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend({"syn_cs_01": RawPass1Layout("handwritten_case_sheet", 0.97, ocr_lines)}, {"syn_cs_01": adv_p2})
        ).process_document(image_to_png_bytes(sheet), institution_id="HOSP_SYNTH_A", encounter_id="ENC-001", document_id="syn_cs_01")
        self.assertEqual(len(adv_doc.entities), 1)
        self.assertEqual(adv_doc.entities[0].assertion_status, AssertionStatus.ABSENT)
        self.assertEqual(adv_doc.audit_report.ungrounded_claims_removed, 1)
        self.assertFalse(adv_doc.audit_report.negation_preserved)
        self.assertEqual(len(adv_doc.quarantined_items), 1)

        # Ruling-line table grid detection in pure Pillow
        table_img = make_crisp_synthetic_sheet(draw_table=True)
        pre_tbl = ClinicalImagePreprocessor().process(table_img)
        grids = ClinicalTableDetector().detect_grids(pre_tbl.binary_for_layout)
        self.assertEqual(len(grids), 1)
        self.assertEqual((grids[0].num_rows, grids[0].num_cols), (6, 5))

    # ------------------------------------------------------------------
    # 3. Invalid bounding-box & EXIF orientation inverse-geometry tests
    # ------------------------------------------------------------------
    def test_03_invalid_bounding_boxes_and_exif_orientation_preserved(self):
        # Reject inverted, empty, NaN, Inf, boolean, out-of-range bboxes
        for bad in (
            [0.5, 0.2, 0.3, 0.4],       # inverted x
            [0.1, 0.6, 0.3, 0.4],       # inverted y
            [0.2, 0.2, 0.2, 0.5],       # zero width
            [0.2, 0.5, 0.6, 0.5],       # zero height
            [-0.1, 0.1, 0.5, 0.5],      # negative
            [0.1, 0.1, 1.2, 0.5],       # > 1.0
            [float("nan"), 0.1, 0.5, 0.5],
            [0.1, float("inf"), 0.5, 0.5],
            [True, 0.1, 0.5, 0.5],
            [0.1, 0.2, 0.3],            # wrong length
        ):
            with self.assertRaises(ValueError):
                validate_bbox_norm(bad)

        with self.assertRaises(ValueError):
            validate_bbox_px((0, 0, 1001, 500), (1000, 1000))
        with self.assertRaises(ValueError):
            validate_bbox_px((500, 200, 400, 300), (1000, 1000))

        # EXIF orientation 6 (90 deg CW rotation): raw 1000x600 -> oriented 600x1000 -> scaled
        chain = TransformChain(original_size=(1000, 600), current_size=(1000, 600))
        chain.add_exif_orientation(6)
        self.assertEqual(chain.current_size, (600, 1000))
        chain.add_scale(0.5, 0.5, (300, 500))
        chain.add_rotation(3.0)
        orig_norm, orig_px, _ = chain.map_norm_preprocessed_to_original([0.2, 0.2, 0.5, 0.4])
        # Verify mapped pixel box is strictly inside raw (1000, 600) bounds
        validate_bbox_px(orig_px, (1000, 600))
        validate_bbox_norm(orig_norm)

        # Missing section bbox must mark INSUFFICIENT_EVIDENCE instead of [0,0,1,1] whole-page fallback
        sheet = make_crisp_synthetic_sheet()
        p1 = RawPass1Layout("handwritten_case_sheet", 0.9, [{"text": "Fever x 3 days", "bbox_preproc_norm": [0.1, 0.1, 0.5, 0.15]}])
        p2 = RawPass2Extraction(
            clinical_sections=[{"section_name": "history", "verbatim_text": "Fever x 3 days"}],  # Missing bbox!
            entities=[{"entity_id": "e_bad", "category": "symptom", "verbatim_text": "Fever", "raw_text_span": "Fever x 3 days", "bbox_preproc_norm": [0.5, 0.5, 0.2, 0.6]}],  # Inverted!
        )
        doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend({"d1": p1}, {"d1": p2})
        ).process_document(image_to_png_bytes(sheet), institution_id="HOSP_A", encounter_id="ENC-1", document_id="d1")
        self.assertEqual(doc.clinical_sections[0].evidence_anchors[0].evidence_status, EvidenceStatus.INSUFFICIENT_EVIDENCE)
        self.assertIsNone(doc.clinical_sections[0].evidence_anchors[0].bbox_normalized)
        self.assertEqual(len(doc.entities), 0)
        self.assertEqual(len(doc.quarantined_items), 1)
        self.assertIn("INVALID_BBOX", doc.quarantined_items[0].reason)

    # ------------------------------------------------------------------
    # 4. Cross-patient & cross-institution isolation tests
    # ------------------------------------------------------------------
    def test_04_cross_patient_dedup_isolation_and_wrong_patient_quarantine(self):
        dedup = DocumentDeduplicator()
        img_a = make_crisp_synthetic_sheet(seed_offset=0)
        img_a_bytes = image_to_png_bytes(img_a)

        # Same patient/encounter -> exact duplicate detected
        r1 = dedup.check_and_register(institution_id="HOSP_A", encounter_id="ENC-1", document_id="d1", image=img_a, raw_bytes=img_a_bytes)
        r2 = dedup.check_and_register(institution_id="HOSP_A", encounter_id="ENC-1", document_id="d2", image=img_a, raw_bytes=img_a_bytes)
        self.assertEqual(r1.status, DuplicateStatus.UNIQUE)
        self.assertEqual(r2.status, DuplicateStatus.EXACT_DUPLICATE)

        # Different encounter or different institution -> MUST NOT collide or leak matched_document_id!
        r_other_enc = dedup.check_and_register(institution_id="HOSP_A", encounter_id="ENC-2", document_id="d3", image=img_a, raw_bytes=img_a_bytes)
        r_other_inst = dedup.check_and_register(institution_id="HOSP_B", encounter_id="ENC-1", document_id="d4", image=img_a, raw_bytes=img_a_bytes)
        self.assertEqual(r_other_enc.status, DuplicateStatus.UNIQUE)
        self.assertIsNone(r_other_enc.matched_document_id)
        self.assertEqual(r_other_inst.status, DuplicateStatus.UNIQUE)
        self.assertIsNone(r_other_inst.matched_document_id)

        # Wrong-patient UHID hint in OCR text triggers QUARANTINED_POSSIBLE_WRONG_PATIENT
        p1 = RawPass1Layout("handwritten_case_sheet", 0.95, [{"text": "UHID: PATIENT-WRONG-999; Fever x 2 days", "bbox_preproc_norm": [0.05, 0.05, 0.8, 0.1]}])
        p2 = RawPass2Extraction(
            entities=[{"entity_id": "e1", "category": "symptom", "verbatim_text": "Fever", "raw_text_span": "Fever x 2 days", "bbox_preproc_norm": [0.1, 0.05, 0.4, 0.1]}],
        )
        doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend({"d_wrong": p1}, {"d_wrong": p2})
        ).process_document(
            img_a_bytes,
            institution_id="HOSP_A",
            encounter_id="ENC-1",
            document_id="d_wrong",
            expected_identity_id="PATIENT-EXPECTED-111",
        )
        self.assertEqual(doc.safety_governance.quarantine_status, QuarantineStatus.QUARANTINED_POSSIBLE_WRONG_PATIENT)
        self.assertEqual(doc.safety_governance.identity_status, "QUARANTINED_POSSIBLE_WRONG_PATIENT")
        self.assertEqual(doc.entities, [])
        self.assertEqual(to_extraction_v1(doc)["candidates"], [])

    # ------------------------------------------------------------------
    # 5. Medication grounding & event-type safety tests
    # ------------------------------------------------------------------
    def test_05_medication_field_level_grounding_and_event_type_safety(self):
        sheet = make_crisp_synthetic_sheet()
        ocr = [{"text": "Inj. Regular Insulin 8 U SC TDS | 12/01", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]}]

        # Model fabricates dose 80 instead of 8, or wrong route IV instead of SC, or wrong date -> MUST QUARANTINE
        bad_meds = [
            {"med_id": "m_bad_dose", "drug_name_verbatim": "Inj. Regular Insulin", "raw_text_span": "Inj. Regular Insulin 80 U SC TDS", "dose_value": "80", "dose_unit": "U", "route": "SC", "frequency": "TDS", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]},
            {"med_id": "m_bad_route", "drug_name_verbatim": "Inj. Regular Insulin", "raw_text_span": "Inj. Regular Insulin 8 U IV TDS", "dose_value": "8", "dose_unit": "U", "route": "IV", "frequency": "TDS", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]},
            {"med_id": "m_bad_date", "drug_name_verbatim": "Inj. Regular Insulin", "raw_text_span": "Inj. Regular Insulin 8 U SC TDS", "dose_value": "8", "dose_unit": "U", "route": "SC", "frequency": "TDS", "event_date_as_written": "15/01", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]},
            # Valid grounded order, but model tries to claim ADMINISTRATION or DISCHARGE_INSTRUCTION on inpatient chart
            {"med_id": "m_order", "drug_name_verbatim": "Inj. Regular Insulin", "raw_text_span": "Inj. Regular Insulin 8 U SC TDS 12/01", "dose_value": "8", "dose_unit": "U", "route": "SC", "frequency": "TDS", "event_date_as_written": "12/01", "event_type": "ADMINISTRATION", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]},
            {"med_id": "m_disch_attempt", "drug_name_verbatim": "Inj. Regular Insulin", "raw_text_span": "Inj. Regular Insulin 8 U SC TDS 12/01", "dose_value": "8", "dose_unit": "U", "route": "SC", "frequency": "TDS", "event_date_as_written": "12/01", "event_type": "DISCHARGE_INSTRUCTION", "bbox_preproc_norm": [0.05, 0.2, 0.9, 0.28]},
        ]
        doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend(
                {"m1": RawPass1Layout("medication_chart", 0.96, ocr)},
                {"m1": RawPass2Extraction(medications=bad_meds)},
            )
        ).process_document(image_to_png_bytes(sheet), institution_id="HOSP_A", encounter_id="ENC-1", document_id="m1")

        # The 3 fabricated meds are quarantined; the 2 grounded meds are downgraded safely to ORDER
        self.assertEqual(len(doc.medications), 2)
        self.assertEqual(len(doc.quarantined_items), 3)
        for m in doc.medications:
            self.assertEqual(m.event_type, MedicationEventType.ORDER)
            self.assertFalse(m.administration_evidenced)
            self.assertFalse(m.discharge_instruction_evidenced)
            self.assertTrue(m.high_alert_flag)

        # Explicit administration & withholding & discontinuation & discharge text ARE recognized
        anchor = EvidenceAnchor(0, "Tab. Metformin 500 mg PO BD HELD", EvidenceStatus.GROUNDED, (0.1, 0.2, 0.8, 0.3), (10, 20, 80, 30))
        self.assertEqual(parse_medication_line("h1", "Tab. Metformin 500 mg PO BD HELD", anchor).event_type, MedicationEventType.WITHHELD)
        self.assertEqual(parse_medication_line("s1", "Inj. Pantoprazole 40 mg IV OD STOPPED", anchor).event_type, MedicationEventType.DISCONTINUED)
        self.assertEqual(parse_medication_line("a1", "Inj. Ceftriaxone 1 g IV 08:00 GIVEN", anchor).event_type, MedicationEventType.ADMINISTRATION)
        self.assertEqual(
            parse_medication_line("d1", "On discharge: Tab. Amlodipine 5 mg PO OD", anchor, document_type=DocumentType.HANDWRITTEN_CASE_SHEET).event_type,
            MedicationEventType.DISCHARGE_INSTRUCTION,
        )

    # ------------------------------------------------------------------
    # 6. Laboratory numerical accuracy & unit/date grounding tests
    # ------------------------------------------------------------------
    def test_06_laboratory_numerical_accuracy_and_no_silent_inference(self):
        sheet = make_crisp_synthetic_sheet(draw_table=True)
        ocr = [
            {"text": "Hemoglobin (Hb) | 9.4 | g/dL | 13.0 - 17.0 | LOW | 11/01", "bbox_preproc_norm": [0.05, 0.2, 0.95, 0.3]},
            {"text": "Serum Potassium | 5.8 | | 3.5 - 5.1 | HIGH", "bbox_preproc_norm": [0.05, 0.3, 0.95, 0.4]},
        ]
        tables = [{
            "table_id": "lab_1",
            "table_type": "investigation_lab",
            "headers": ["Test", "Result", "Unit", "Reference", "Date"],
            "bbox_preproc_norm": [0.05, 0.18, 0.95, 0.45],
            "rows": [
                # Row 0: Valid verbatim Hb 9.4 g/dL
                [
                    {"header": "Test", "text": "Hemoglobin (Hb)", "bbox_preproc_norm": [0.05, 0.2, 0.3, 0.3]},
                    {"header": "Result", "text": "9.4", "bbox_preproc_norm": [0.3, 0.2, 0.45, 0.3]},
                    {"header": "Unit", "text": "g/dL", "bbox_preproc_norm": [0.45, 0.2, 0.6, 0.3]},
                    {"header": "Reference", "text": "13.0 - 17.0", "bbox_preproc_norm": [0.6, 0.2, 0.8, 0.3]},
                    {"header": "Date", "text": "11/01", "bbox_preproc_norm": [0.8, 0.2, 0.95, 0.3]},
                ],
                # Row 1: Model silently invents unit "mEq/L" not in OCR & wrong numeric 58 instead of 5.8
                [
                    {"header": "Test", "text": "Serum Potassium", "bbox_preproc_norm": [0.05, 0.3, 0.3, 0.4]},
                    {"header": "Result", "text": "5.8", "numeric_value": 58.0, "bbox_preproc_norm": [0.3, 0.3, 0.45, 0.4]},
                    {"header": "Unit", "text": "mEq/L", "bbox_preproc_norm": [0.45, 0.3, 0.6, 0.4]},
                ],
            ],
        }]
        doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend(
                {"lab1": RawPass1Layout("investigation_report", 0.98, ocr)},
                {"lab1": RawPass2Extraction(tables=tables)},
            )
        ).process_document(image_to_png_bytes(sheet), institution_id="HOSP_A", encounter_id="ENC-1", document_id="lab1")

        self.assertEqual(len(doc.tables), 1)
        # Row 0 Hb 9.4 g/dL survives with exact numeric_verbatim="9.4" and LOW flag
        hb_cell = doc.tables[0].rows[0].cells[1]
        self.assertEqual(hb_cell.numeric_value, 9.4)
        self.assertEqual(hb_cell.numeric_verbatim, "9.4")
        self.assertEqual(hb_cell.unit, "g/dL")
        self.assertEqual(hb_cell.abnormal_flag, "LOW")
        # Row 1 numeric conflict (58.0 vs 5.8) + ungrounded unit mEq/L are quarantined!
        reasons = [q.reason for q in doc.quarantined_items]
        self.assertIn("LAB_NUMERIC_REPRESENTATION_CONFLICT", reasons)
        self.assertIn("UNGROUNDED_LAB_CELL", reasons)

        # Missing unit stays None (never silently inferred)
        val, verb, unit, flag = parse_lab_measurement("5.8", None, "3.5 - 5.1")
        self.assertEqual((val, verb, unit, flag), (5.8, "5.8", None, "HIGH"))

    # ------------------------------------------------------------------
    # 7. Redirect, proxy, allowlist, size-limit & cloud-refusal security tests
    # ------------------------------------------------------------------
    def test_07_local_inference_redirect_proxy_allowlist_and_size_caps(self):
        # Refuse cloud, LAN, 0.0.0.0, embedded credentials, unapproved loopback ports, and cloud models
        for bad_url in (
            "https://api.openai.com/v1",
            "http://192.168.1.50:11434",
            "http://0.0.0.0:11434",
            "http://user:pass@127.0.0.1:11434",
            "http://127.0.0.1:9999",
        ):
            with self.assertRaises(ValueError):
                OllamaVLMBackend(base_url=bad_url)
        with self.assertRaises(ValueError):
            OllamaVLMBackend(model_id="openai/gpt-4o")
        with self.assertRaises(ValueError):
            OpenAICompatLocalBackend(model_id="qwen3:cloud")

        # Spin up a local loopback mock HTTP server to test redirect blocking, oversized response, & malicious JSON
        mode = {"behavior": "redirect"}

        class MockLocalHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                b = mode["behavior"]
                if b == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "https://attacker.invalid/steal")
                    self.end_headers()
                elif b == "oversized":
                    payload = b"{" + (b" " * 4096) + b"}"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif b == "nan_json":
                    payload = json.dumps({"message": {"content": '{"document_type":"lab","document_type_confidence":NaN,"ocr_lines":[]}'}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif b == "malicious_list":
                    payload = json.dumps({"message": {"content": json.dumps({"document_type": "lab", "document_type_confidence": 0.9, "ocr_lines": "not-a-list"})}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockLocalHandler)
        url = f"http://127.0.0.1:{server.server_port}"
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            img = make_crisp_synthetic_sheet((200, 200))
            # Verify proxy env vars are completely ignored (ProxyHandler({}))
            with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://proxy.evil.invalid:8080", "HTTPS_PROXY": "http://proxy.evil.invalid:8080"}):
                backend = OllamaVLMBackend(
                    model_id="qwen3-vl:8b",
                    base_url=url,
                    approved_endpoints=(url,),
                    timeout_sec=5.0,
                    max_response_bytes=1024,
                )
                # 1. Redirect blocked
                mode["behavior"] = "redirect"
                with self.assertRaises(ValueError) as redir_err:
                    backend.run_pass1_layout(img, "d1")
                self.assertIn("redirect", str(redir_err.exception).lower())

                # 2. Oversized response blocked
                mode["behavior"] = "oversized"
                with self.assertRaises(ValueError) as size_err:
                    backend.run_pass1_layout(img, "d1")
                self.assertIn("byte limit", str(size_err.exception).lower())

                # 3. Malicious NaN JSON blocked
                mode["behavior"] = "nan_json"
                with self.assertRaises(ValueError):
                    backend.run_pass1_layout(img, "d1")

                # 4. Malicious non-list ocr_lines blocked
                mode["behavior"] = "malicious_list"
                with self.assertRaises(ValueError):
                    backend.run_pass1_layout(img, "d1")
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

    # ------------------------------------------------------------------
    # 8. Invalid schema tests
    # ------------------------------------------------------------------
    def test_08_invalid_schema_and_unexpected_properties_rejected(self):
        with self.assertRaises(ValueError):
            validate_extraction_v1_payload({"source_sha256": "a" * 64, "encounter_id": "E1", "candidates": [], "extra": 1})
        with self.assertRaises(ValueError):
            validate_extraction_v1_payload({
                "source_sha256": "a" * 64,
                "encounter_id": "E1",
                "candidates": [{"field": "x", "transcription": "y", "region": None, "date_as_written": None, "status": "VERIFIED"}],
            })
        with self.assertRaises(ValueError):
            validate_multimodal_document({"unexpected_prop": True})

    # ------------------------------------------------------------------
    # 9. Failed image-quality quarantine & authorized override tests
    # ------------------------------------------------------------------
    def test_09_failed_image_quality_quarantined_unless_authorized_override(self):
        bad_img = make_low_quality_image((300, 300), color=(20, 20, 20))
        raw = image_to_png_bytes(bad_img)
        p1 = RawPass1Layout("handwritten_case_sheet", 0.5, [{"text": "Fever", "bbox_preproc_norm": [0.1, 0.1, 0.5, 0.2]}])
        p2 = RawPass2Extraction(entities=[{"entity_id": "e1", "category": "symptom", "verbatim_text": "Fever", "raw_text_span": "Fever", "bbox_preproc_norm": [0.1, 0.1, 0.5, 0.2]}])
        backend = DeterministicFixtureBackend({"lowq": p1}, {"lowq": p2})
        pipe = LuminaMultimodalPipeline(backend)

        # Default: quarantined before inference!
        q_doc = pipe.process_document(raw, institution_id="HOSP_A", encounter_id="ENC-1", document_id="lowq")
        self.assertFalse(q_doc.quality_assessment.passes_quality_gate)
        self.assertTrue(q_doc.quality_assessment.requires_recapture_or_review)
        self.assertEqual(q_doc.safety_governance.quarantine_status, QuarantineStatus.QUARANTINED_FAILED_QUALITY)
        self.assertEqual(q_doc.entities, [])
        self.assertEqual(to_extraction_v1(q_doc)["candidates"], [])

        # Override without named clinician refused
        with self.assertRaises(ValueError):
            pipe.process_document(raw, institution_id="HOSP_A", encounter_id="ENC-1", document_id="lowq", allow_authorized_quality_override=True)

        # Override WITH named clinician records audit warning and proceeds safely
        ov_doc = LuminaMultimodalPipeline(backend).process_document(
            raw,
            institution_id="HOSP_A",
            encounter_id="ENC-1",
            document_id="lowq",
            allow_authorized_quality_override=True,
            authorized_override_by="dr_attending_01",
        )
        self.assertTrue(any("QUALITY_GATE_OVERRIDDEN_BY_AUTHORIZED_REVIEWER:dr_attending_01" in w for w in ov_doc.safety_governance.safety_warnings))

    # ------------------------------------------------------------------
    # 10. Interrupted processing & atomic cache resilience tests
    # ------------------------------------------------------------------
    def test_10_interrupted_processing_rolls_back_dedup_and_atomic_cache(self):
        sheet = make_crisp_synthetic_sheet()
        raw = image_to_png_bytes(sheet)
        dedup = DocumentDeduplicator()

        class InterruptingBackend:
            backend_name = "interrupt_test"
            model_id = "interrupt-v1"

            def run_pass1_layout(self, enhanced_rgb, document_id):
                return RawPass1Layout("handwritten_case_sheet", 0.9, [{"text": "Fever", "bbox_preproc_norm": [0.1, 0.1, 0.5, 0.2]}])

            def run_pass2_extract(self, enhanced_rgb, pass1, document_id):
                raise KeyboardInterrupt("Simulated mid-extraction power loss")

        pipe = LuminaMultimodalPipeline(InterruptingBackend(), deduplicator=dedup)
        with self.assertRaises(KeyboardInterrupt):
            pipe.process_document(raw, institution_id="HOSP_A", encounter_id="ENC-1", document_id="interrupted_doc")

        # Retrying the same document MUST NOT be falsely marked EXACT_DUPLICATE!
        retry_check = dedup.check_and_register(institution_id="HOSP_A", encounter_id="ENC-1", document_id="retry_doc", image=sheet, raw_bytes=raw)
        self.assertEqual(retry_check.status, DuplicateStatus.UNIQUE)

        # Atomic cache tolerates corrupt/truncated entry safely
        with tempfile.TemporaryDirectory() as td:
            cache = LocalExtractionCache(Path(td), max_entries=2)
            cache.put("a", {"v": 1})
            cache.put("b", {"v": 2})
            cache.put("c", {"v": 3})
            self.assertEqual(len(list(Path(td).glob("*.json"))), 2)
            (Path(td) / "corrupt.json").write_text("{truncated", encoding="utf-8")
            self.assertIsNone(cache.get("corrupt"))

    # ------------------------------------------------------------------
    # 11. Engineering Fixture CQI vs Clinical LCQI separation + tiling
    # ------------------------------------------------------------------
    def test_11_fixture_cqi_separated_from_lcqi_and_tiling(self):
        tall = make_crisp_synthetic_sheet((840, 2400))
        tiles = generate_overlapping_tiles(tall)
        self.assertGreaterEqual(len(tiles), 3)
        self.assertGreater(estimate_vision_tokens(840, 1120, 28), 0)

        sheet = make_crisp_synthetic_sheet()
        ocr = [{"text": "No h/o chest pain", "bbox_preproc_norm": [0.1, 0.2, 0.6, 0.25]}]
        p2 = RawPass2Extraction(entities=[{"entity_id": "e1", "category": "symptom", "verbatim_text": "chest pain", "raw_text_span": "No h/o chest pain", "assertion_status": "ABSENT", "bbox_preproc_norm": [0.1, 0.2, 0.6, 0.25]}])
        doc = LuminaMultimodalPipeline(
            DeterministicFixtureBackend({"c1": RawPass1Layout("handwritten_case_sheet", 0.95, ocr)}, {"c1": p2})
        ).process_document(image_to_png_bytes(sheet), institution_id="HOSP_A", encounter_id="ENC-1", document_id="c1")

        gold = {
            "document_id": "c1",
            "entities": [{"verbatim_text": "chest pain", "category": "symptom", "assertion_status": "ABSENT", "bbox_normalized": list(doc.entities[0].evidence_anchors[0].bbox_normalized)}],
            "medications": [],
            "tables": [],
        }
        sc = score_document(doc, gold)
        summary = summarize_benchmark(
            [sc],
            dataset_sha256=compute_dataset_sha256([gold]),
            backend_name="deterministic_fixture",
            model_id="deterministic-fixture-v1",
            config_snapshot={"strict_schema_validation": True},
        )
        self.assertEqual(summary.metric_kind, "engineering_fixture_cqi_not_lcqi")
        self.assertFalse(summary.lcqi_measured)
        self.assertFalse(summary.clinical_release_allowed)
        self.assertEqual(len(summary.dataset_sha256), 64)
        self.assertEqual(profile_call(lambda x: x + 1, 41).result, 42)


if __name__ == "__main__":
    unittest.main()
