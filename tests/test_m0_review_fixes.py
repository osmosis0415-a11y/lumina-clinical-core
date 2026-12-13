"""Regression tests for defects raised in GPT's G2 interface review (PR #11). Synthetic only."""
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.audit_log import AuditLog
from dsa.fact_intake import validate_extraction, promote
from dsa.records import EncounterStore
from dsa.vision_adapter import ingest

ENC, INST = "syn-m0", "inst-a"


def payload(*rows, enc=ENC, sha="d" * 64):
    return {"source_sha256": sha, "encounter_id": enc, "candidates": [
        {"field": f, "transcription": t, "region": r, "date_as_written": None, "status": "UNVERIFIED"} for f, t, r in rows]}


class ValidatorAlignmentTests(unittest.TestCase):
    def test_digest_with_trailing_newline_rejected(self):
        with self.assertRaises(ValueError):
            validate_extraction(payload(("creatinine", "1.4", "row 1"), sha="d" * 64 + "\n"))

    def test_blank_field_and_encounter_rejected(self):
        with self.assertRaises(ValueError):
            validate_extraction(payload(("   ", "1.4", "row 1")))
        with self.assertRaises(ValueError):
            validate_extraction(payload(("creatinine", "1.4", "row 1"), enc="  "))


class AssertionAndUnreadableTests(unittest.TestCase):
    def test_assertion_has_no_default(self):
        with self.assertRaises(TypeError):
            promote(payload(("creatinine", "1.4", "row 1")), 0, fact_id="x", confirmed_encounter=ENC, verified_by="dr",
                    page=1, field="lab.creatinine", value=1.4, clinical_date=None)

    def test_unreadable_needs_explicit_source_read(self):
        p = payload(("creatinine", "[unreadable]", "row 1"))
        kw = dict(fact_id="x", confirmed_encounter=ENC, verified_by="dr", page=1, field="lab.creatinine", value=1.4,
                  clinical_date=None, assertion="present")
        with self.assertRaises(ValueError):
            promote(p, 0, **kw)
        self.assertEqual(promote(p, 0, reviewer_read_source=True, **kw).verbatim, "[unreadable]")


class DuplicateComparisonTests(unittest.TestCase):
    def test_decimals_signs_and_negation_are_not_merged(self):
        for a, b in [("1.4", "14"), ("-2", "2"), ("no edema", "edema")]:
            r = ingest(payload(("creatinine", a, "row 1"), ("creatinine", b, "row 2")), expected_encounter=ENC)
            reasons = [x for e in r["quarantined"] for x in e["reasons"]]
            self.assertIn("CONFLICTING_CANDIDATES_ON_PAGE", reasons, (a, b))

    def test_case_and_spacing_only_differences_agree(self):
        r = ingest(payload(("diagnosis", "Severe  preeclampsia", "row 1"), ("diagnosis", "severe preeclampsia", "row 2")),
                   expected_encounter=ENC)
        self.assertEqual(len(r["accepted"]), 2)

    def test_identity_comparison_ignores_punctuation_only(self):
        r = ingest(payload(("UHID", "SYN 0001", "header")), expected_encounter=ENC, known_identity={"patient.uhid": "SYN-0001"})
        self.assertEqual(r["document_status"], "ACCEPTED")


class StorePromotionTests(unittest.TestCase):
    def setUp(self):
        self.reg = SessionRegistry()
        self.store = EncounterStore(EncounterRecord(ENC, INST, {"res-1"}), self.reg, AuditLog())
        self.res = self.reg.start("res-1", INST, {"resident"})
        self.kw = dict(fact_id="c1", field="lab.creatinine", value=1.4, clinical_date="2026-02-02", assertion="present", page=1)

    def test_reviewer_and_scope_from_session(self):
        fact = self.store.promote_candidate(self.res, payload(("creatinine", "1.4", "row 1")), 0, **self.kw)
        self.assertEqual((fact.verified_by, fact.institution, fact.encounter), ("res-1", INST, ENC))
        self.assertEqual(self.store.history(self.res)[0]["action"], "add")

    def test_quarantined_sources_and_candidates_refused(self):
        with self.assertRaises(PermissionError):  # another encounter's sheet
            self.store.promote_candidate(self.res, payload(("creatinine", "1.4", "row 1"), enc="other"), 0, **self.kw)
        with self.assertRaises(PermissionError):  # wrong patient identity on the sheet
            self.store.promote_candidate(self.res, payload(("UHID", "SYN-9", "header"), ("creatinine", "1.4", "r")), 1,
                                         known_identity={"patient.uhid": "SYN-1"}, **self.kw)
        conflicting = payload(("creatinine", "1.4", "row 1"), ("creatinine", "14", "row 2"))
        with self.assertRaises(PermissionError):  # conflicting candidates stay review-only
            self.store.promote_candidate(self.res, conflicting, 0, **self.kw)
        self.assertEqual(self.store.facts(self.res), [])

    def test_unauthenticated_promotion_refused(self):
        outsider = self.reg.start("res-9", INST, {"resident"})
        with self.assertRaises(PermissionError):
            self.store.promote_candidate(outsider, payload(("creatinine", "1.4", "row 1")), 0, **self.kw)
