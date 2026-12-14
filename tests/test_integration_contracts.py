"""Contract compliance and end-to-end synthetic pipeline integration tests."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import integration as _int_pkg
_int_dir = str(_REPO_ROOT / "integration")
if _int_dir not in getattr(_int_pkg, "__path__", []):
    _int_pkg.__path__.append(_int_dir)

from PIL import Image

from dsa.benchmark import evaluate as evaluate_benchmark
from dsa.local_vision import parse_candidates
from dsa.quality_gate import WEIGHTS, assess_quality
from integration.contract_bridge import (
    build_draft_summary,
    load_extraction_contract,
    prepare_and_extract_page,
    promote_candidate,
    validate_extraction_v1,
    wrap_vision_output,
)


def make_synthetic_png(size=(800, 900), color=30) -> bytes:
    buf = BytesIO()
    Image.new("L", size, color).save(buf, format="PNG")
    return buf.getvalue()


class ContractBridgeTests(unittest.TestCase):
    def test_contract_schema_loads_expected_required_fields(self):
        schema = load_extraction_contract()
        self.assertEqual(set(schema["required"]), {"source_sha256", "encounter_id", "candidates"})
        self.assertFalse(schema["additionalProperties"])

    def test_validate_extraction_v1_accepts_nullable_region_and_date(self):
        digest = "a" * 64
        payload = {
            "source_sha256": digest,
            "encounter_id": "SYNTH-001",
            "candidates": [
                {
                    "field": "lab.creatinine",
                    "transcription": "3.2 mg/dL",
                    "region": None,
                    "date_as_written": None,
                    "status": "UNVERIFIED",
                }
            ],
        }
        self.assertEqual(validate_extraction_v1(payload), payload)

    def test_validate_extraction_v1_rejects_verified_status_or_extra_keys(self):
        base = {
            "source_sha256": "b" * 64,
            "encounter_id": "SYNTH-001",
            "candidates": [
                {
                    "field": "lab.hb",
                    "transcription": "9.1",
                    "region": "row 1",
                    "date_as_written": "12/01",
                    "status": "VERIFIED",
                }
            ],
        }
        with self.assertRaises(ValueError):
            validate_extraction_v1(base)

        extra = {
            "source_sha256": "b" * 64,
            "encounter_id": "SYNTH-001",
            "candidates": [],
            "unexpected": True,
        }
        with self.assertRaises(ValueError):
            validate_extraction_v1(extra)

    def test_wrap_vision_output_bridges_issue_3_empty_strings_to_null(self):
        # dsa.local_vision.parse_candidates emits empty string date_as_written=""
        raw_vision = parse_candidates(
            json.dumps(
                {
                    "document_type": "lab",
                    "candidates": [
                        {
                            "field": "lab.hb",
                            "transcription": "[unreadable]",
                            "region": "row 1",
                            "date_as_written": "",
                            "status": "VERIFIED",
                        }
                    ],
                }
            )
        )
        digest = hashlib.sha256(b"synthetic-page").hexdigest()
        wrapped = wrap_vision_output(raw_vision, source_sha256=digest, encounter_id="SYNTH-001")
        self.assertEqual(wrapped["source_sha256"], digest)
        self.assertIsNone(wrapped["candidates"][0]["date_as_written"])
        self.assertEqual(wrapped["candidates"][0]["status"], "UNVERIFIED")

    def test_prepare_and_extract_preserves_hash_and_warnings(self):
        raw = make_synthetic_png((400, 500), color=20)
        expected_hash = hashlib.sha256(raw).hexdigest()

        def fake_vision(_raw_bytes):
            return parse_candidates(
                json.dumps(
                    {
                        "document_type": "lab",
                        "candidates": [
                            {
                                "field": "lab.creatinine",
                                "transcription": "2.4",
                                "region": "table row 2",
                                "date_as_written": "11/1",
                            }
                        ],
                    }
                )
            )

        page = prepare_and_extract_page(raw, encounter_id="SYNTH-001", extractor=fake_vision)
        self.assertEqual(page["source_sha256"], expected_hash)
        self.assertIn("LOW_RESOLUTION", page["warnings"])
        self.assertIn("DARK_IMAGE", page["warnings"])
        self.assertIn("LOW_CONTRAST", page["warnings"])
        self.assertEqual(page["status"], "IDENTITY_REVIEW_REQUIRED")
        self.assertFalse(page["final_export_allowed"])
        self.assertEqual(page["extraction"]["candidates"][0]["status"], "UNVERIFIED")

    def test_prepare_and_extract_handles_extractor_failure_cleanly(self):
        raw = make_synthetic_png()

        def failing_extractor(_raw_bytes):
            raise RuntimeError("local ollama offline")

        page = prepare_and_extract_page(raw, encounter_id="SYNTH-001", extractor=failing_extractor)
        self.assertEqual(page["status"], "EXTRACTION_FAILED")
        self.assertIn("RuntimeError", page["extraction_error"])
        self.assertEqual(page["extraction"]["candidates"], [])
        self.assertFalse(page["final_export_allowed"])

    def test_promote_candidate_quarantines_identity_mismatch_and_requires_region(self):
        extraction = validate_extraction_v1(
            {
                "source_sha256": "c" * 64,
                "encounter_id": "SYNTH-001",
                "candidates": [
                    {
                        "field": "lab.creatinine",
                        "transcription": "3.2",
                        "region": None,
                        "date_as_written": "11/1",
                        "status": "UNVERIFIED",
                    }
                ],
            }
        )

        # Wrong patient must be quarantined, not admitted
        quarantined = promote_candidate(
            extraction,
            0,
            fact_id="f1",
            confirmed_encounter="SYNTH-OTHER",
            verified_by="res_01",
            page=1,
            field="lab.creatinine",
            value=3.2,
            clinical_date="2026-01-11",
            region="row 2",
        )
        self.assertEqual(quarantined["status"], "QUARANTINED_IDENTITY_MISMATCH")
        self.assertIsNone(quarantined["fact"])

        # Missing region with null candidate region must raise
        with self.assertRaises(ValueError):
            promote_candidate(
                extraction,
                0,
                fact_id="f1",
                confirmed_encounter="SYNTH-001",
                verified_by="res_01",
                page=1,
                field="lab.creatinine",
                value=3.2,
                clinical_date="2026-01-11",
                region=None,
            )

        # Valid human promotion succeeds
        promoted = promote_candidate(
            extraction,
            0,
            fact_id="f1",
            confirmed_encounter="SYNTH-001",
            verified_by="res_01",
            page=1,
            field="lab.creatinine",
            value=3.2,
            clinical_date="2026-01-11",
            region="row 2",
        )
        self.assertEqual(promoted["status"], "VERIFIED")
        self.assertEqual(promoted["fact"].source, "sha256:" + "c" * 64)
        self.assertEqual(promoted["fact"].verified_by, "res_01")

    def test_full_synthetic_pipeline_through_draft_benchmark_and_quality_gate(self):
        raw = make_synthetic_png((900, 1200), color=120)

        def fake_vision(_raw_bytes):
            return {
                "document_type": "admission",
                "candidates": [
                    {"field": "patient.sex", "transcription": "female", "region": "header", "date_as_written": ""},
                    {"field": "lab.creatinine", "transcription": "3.2", "region": "lab row 1", "date_as_written": "01/02"},
                ],
            }

        page = prepare_and_extract_page(raw, encounter_id="SYNTH-CASE-1", extractor=fake_vision)
        f1 = promote_candidate(
            page["extraction"],
            0,
            fact_id="f1",
            confirmed_encounter="SYNTH-CASE-1",
            verified_by="res_demo_01",
            page=1,
            field="patient.sex",
            value="female",
            clinical_date="2026-02-01",
        )["fact"]
        f2 = promote_candidate(
            page["extraction"],
            1,
            fact_id="f2",
            confirmed_encounter="SYNTH-CASE-1",
            verified_by="res_demo_01",
            page=1,
            field="lab.creatinine",
            value=3.2,
            clinical_date="2026-02-01",
        )["fact"]

        draft = build_draft_summary("SYNTH-CASE-1", [f1, f2])
        self.assertTrue(draft["ready_for_clinician_review"])
        self.assertEqual(draft["blocking_flags"], [])
        self.assertFalse(draft["final_export_allowed"])
        self.assertFalse(draft["clinical_release_allowed"])

        # Benchmark + provisional LCQI gate check on synthetic output
        ref = {
            "review_status": "clinician_approved",
            "facts": [{"case": "SYNTH-CASE-1", "id": "lab.creatinine", "category": "lab", "value": 3.2, "critical": True}],
        }
        preds = {
            "facts": [{"case": "SYNTH-CASE-1", "id": "lab.creatinine", "value": f2.value}],
        }
        metrics = evaluate_benchmark(ref, preds, "antigravity-synth-v1")
        self.assertEqual(metrics["accuracy"], 1.0)
        self.assertFalse(metrics["clinical_release_allowed"])

        gate = assess_quality(dict.fromkeys(WEIGHTS, 0.96), 0, True, True)
        self.assertTrue(gate["engineering_target_met"])
        self.assertFalse(gate["clinical_release_allowed"])


if __name__ == "__main__":
    unittest.main()
