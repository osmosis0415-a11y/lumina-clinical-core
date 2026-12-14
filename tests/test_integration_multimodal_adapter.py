"""Integration tests for Phase A1 multimodal adapter, quarantine propagation, and CQI/LCQI separation."""
from io import BytesIO
import hashlib
from pathlib import Path
import sys
import threading
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import integration as _int_pkg
_int_dir = str(_REPO_ROOT / "integration")
if _int_dir not in getattr(_int_pkg, "__path__", []):
    _int_pkg.__path__.append(_int_dir)

from PIL import Image

from dsa.quality_gate import WEIGHTS, assess_quality
from integration.api_client import LuminaApiClient
from integration.auth_session import EncounterAssignment
from integration.local_server import LuminaHTTPServer, LuminaLocalApp, PilotAccount
from integration.multimodal_adapter import (
    adapt_multimodal_document_to_extraction_v1,
    build_local_multimodal_extractor,
    separate_fixture_cqi_from_lcqi,
)


def _make_png(size=(800, 900), color=120) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, (color, color, color)).save(buf, format="PNG")
    return buf.getvalue()


def _sample_multimodal_doc(
    *,
    source_sha: str,
    encounter_id: str = "SYNTH-ENC-1",
    quarantine_status: str = "NONE",
    auto_approved: bool = False,
) -> dict:
    return {
        "schema_version": "2.0.0-proposed",
        "institution_id": "HOSP_A",
        "encounter_id": encounter_id,
        "document_id": "doc_1",
        "source_sha256": source_sha,
        "document_type": "handwritten_case_sheet",
        "document_type_confidence": 0.96,
        "safety_governance": {
            "auto_approved": auto_approved,
            "review_status": "PENDING_CLINICIAN_REVIEW",
            "clinician_verification_required": True,
            "final_export_allowed": False,
            "identity_status": "UNVERIFIED",
            "quarantine_status": quarantine_status,
            "phi_detected": False,
            "phi_flags": [],
            "safety_warnings": [],
        },
        "quality_assessment": {"passes_quality_gate": quarantine_status != "QUARANTINED_FAILED_QUALITY"},
        "entities": [
            {
                "entity_id": "e1",
                "category": "symptom",
                "verbatim_text": "chest pain",
                "date_as_written": "11/01",
                "verification_status": "UNVERIFIED",
                "evidence_anchors": [
                    {"page_index": 0, "evidence_status": "GROUNDED", "bbox_normalized": [0.1, 0.2, 0.5, 0.25]}
                ],
            }
        ],
        "medications": [
            {
                "med_id": "m1",
                "drug_name_verbatim": "Inj. Ceftriaxone",
                "dose_value": "1",
                "dose_unit": "g",
                "route": "IV",
                "frequency": "BD",
                "event_type": "ORDER",
                "event_date_as_written": None,
                "verification_status": "UNVERIFIED",
                "evidence_anchors": [
                    {"page_index": 0, "evidence_status": "GROUNDED", "bbox_normalized": [0.1, 0.5, 0.6, 0.55]}
                ],
            }
        ],
        "tables": [
            {
                "table_id": "t1",
                "table_type": "investigation_lab",
                "rows": [
                    {
                        "row_index": 0,
                        "cells": [
                            {"col_index": 0, "text": "Hemoglobin"},
                            {"col_index": 1, "text": "9.4", "numeric_verbatim": "9.4", "unit": "g/dL", "bbox_normalized": [0.3, 0.6, 0.45, 0.65]},
                        ],
                    }
                ],
            }
        ],
        "quarantined_items": [],
    }


class MultimodalAdapterIntegrationTests(unittest.TestCase):
    def test_adapt_valid_multimodal_document_to_extraction_v1(self):
        sha = "a" * 64
        doc = _sample_multimodal_doc(source_sha=sha)
        adapted = adapt_multimodal_document_to_extraction_v1(doc)
        self.assertEqual(adapted["quarantine_status"], "NONE")
        self.assertFalse(adapted["final_export_allowed"])
        cands = adapted["extraction_v1"]["candidates"]
        self.assertEqual(len(cands), 3)
        self.assertTrue(all(c["status"] == "UNVERIFIED" for c in cands))
        self.assertEqual(cands[1]["transcription"], "Inj. Ceftriaxone 1 g IV BD [ORDER]")
        self.assertEqual(cands[2]["field"], "lab.hemoglobin")
        self.assertEqual(cands[2]["transcription"], "9.4 g/dL")

    def test_quarantined_documents_emit_zero_candidates_and_unsafe_auto_approval_rejected(self):
        sha = "b" * 64
        for q_status in ("QUARANTINED_FAILED_QUALITY", "QUARANTINED_POSSIBLE_WRONG_PATIENT"):
            adapted = adapt_multimodal_document_to_extraction_v1(_sample_multimodal_doc(source_sha=sha, quarantine_status=q_status))
            self.assertEqual(adapted["quarantine_status"], q_status)
            self.assertEqual(adapted["extraction_v1"]["candidates"], [])

        with self.assertRaises(ValueError):
            adapt_multimodal_document_to_extraction_v1(_sample_multimodal_doc(source_sha=sha, auto_approved=True))

    def test_live_local_server_integration_with_multimodal_adapter(self):
        class FakeMultimodalPipeline:
            def __init__(self, quarantine="NONE"):
                self.quarantine = quarantine

            def process_document(self, raw_bytes, *, institution_id, encounter_id, document_id, expected_identity_id=None):
                sha = hashlib.sha256(raw_bytes).hexdigest()
                return _sample_multimodal_doc(source_sha=sha, encounter_id=encounter_id, quarantine_status=self.quarantine)

        fake_pipe = FakeMultimodalPipeline(quarantine="NONE")
        extractor = build_local_multimodal_extractor(fake_pipe, institution_id="HOSP_A", encounter_id="SYNTH-ENC-1")

        app = LuminaLocalApp(
            accounts=[PilotAccount("res_01", "pass-1", "HOSP_A", frozenset({"resident"}))],
            encounters=[EncounterAssignment("SYNTH-ENC-1", "HOSP_A", assigned_users={"res_01"})],
            extractor=extractor,
        )
        server = LuminaHTTPServer(("127.0.0.1", 0), app)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            client = LuminaApiClient(f"http://127.0.0.1:{server.server_port}")
            client.login("res_01", "pass-1")

            # Normal grounded page flows into UNVERIFIED queue
            res = client.submit_page("SYNTH-ENC-1", _make_png(color=120))
            self.assertEqual(res["status"], "IDENTITY_REVIEW_REQUIRED")
            self.assertEqual(len(res["extraction"]["candidates"]), 3)

            # Quarantined quality/wrong-patient page fails extraction safely with zero admitted candidates
            fake_pipe.quarantine = "QUARANTINED_FAILED_QUALITY"
            q_res = client.submit_page("SYNTH-ENC-1", _make_png(color=125))
            self.assertEqual(q_res["status"], "EXTRACTION_FAILED")
            self.assertIn("QUARANTINED_FAILED_QUALITY", q_res["extraction_error"])
            self.assertEqual(q_res["extraction"]["candidates"], [])
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

    def test_fixture_cqi_strictly_separated_from_clinical_lcqi(self):
        fixture_summary = {
            "mean_fixture_cqi": 99.58,
            "dataset_sha256": "c" * 64,
            "backend_name": "deterministic_fixture",
            "model_id": "deterministic-fixture-v1",
            "lcqi_measured": False,
            "clinical_release_allowed": False,
        }
        sep = separate_fixture_cqi_from_lcqi(fixture_summary)
        self.assertFalse(sep["engineering_fixture_cqi"]["is_clinical_lcqi"])
        self.assertFalse(sep["clinical_lcqi"]["measured"])
        self.assertFalse(sep["clinical_release_allowed"])

        # Attempting to conflate fixture CQI as measured LCQI is rejected
        with self.assertRaises(ValueError):
            separate_fixture_cqi_from_lcqi({**fixture_summary, "lcqi_measured": True})

        # Pairing with a separate 9-dimension LCQI gate keeps both distinct & release blocked
        gate = assess_quality(dict.fromkeys(WEIGHTS, 0.96), 0, True, True)
        combined = separate_fixture_cqi_from_lcqi(fixture_summary, gate)
        self.assertTrue(combined["clinical_lcqi"]["measured"])
        self.assertAlmostEqual(combined["clinical_lcqi"]["lcqi_score"], 96.0, places=6)
        self.assertFalse(combined["clinical_release_allowed"])


if __name__ == "__main__":
    unittest.main()
