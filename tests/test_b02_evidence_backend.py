"""B02 preparation: backend compatibility with GPT's proposed evidence-v2 envelope. Synthetic only.

Store tests need contracts.evidence_v2 (PR #11); without it they skip and the fail-closed test runs.
"""
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.audit_log import AuditLog
from dsa.clinical_engine import run
from dsa.evidence_ledger import Fact
from dsa.records import EncounterStore

ENC, INST, SHA = "syn-b02", "inst-a", "e" * 64
try:
    import contracts.evidence_v2  # noqa: F401
    HAVE_CONTRACT = True
except ImportError:
    HAVE_CONTRACT = False


def anchor(page=1, box=(0.1, 0.1, 0.5, 0.3), sha=SHA):
    return {"page": page, "bbox": list(box), "source_sha256": sha}


def fact(anchors, page=1, source="sha256:" + SHA):
    return Fact("f1", ENC, "lab.hemoglobin", 7.0, source, page, "row 2", None, "dr", "present", INST, "7", anchors)


def evidence(anchor_groups, region="row 2", enc=ENC):
    return {"version": 2, "anchors": anchor_groups, "extraction": {"source_sha256": SHA, "encounter_id": enc, "candidates": [
        {"field": "hemoglobin", "transcription": "7.0", "region": region, "date_as_written": None, "status": "UNVERIFIED"}
        for _ in anchor_groups]}}


class FactAnchorTests(unittest.TestCase):
    def test_valid_multi_anchor_fact(self):
        f = fact([anchor(1), anchor(2, (0, 0, 1, 1))], page=2)
        self.assertEqual(len(f.anchors), 2)
        self.assertEqual(f.anchors[1]["bbox"], [0.0, 0.0, 1.0, 1.0])

    def test_unknown_location_is_allowed_and_empty(self):
        self.assertEqual(fact(()).anchors, ())

    def test_invalid_anchors_rejected(self):
        bad = [anchor(page=0), anchor(page=True), anchor(box=(0.5, 0, 0.5, 1)), anchor(box=(0, 0, float("nan"), 1)),
               anchor(box=(0, 0, 1.2, 1)), anchor(sha="b" * 64), {"page": 1, "bbox": [0, 0, 1, 1]}]
        for a in bad:
            with self.subTest(a=a), self.assertRaises(ValueError):
                fact([a])
        with self.assertRaises(ValueError):  # page not among anchored pages
            fact([anchor(1)], page=3)

    def test_anchors_flow_into_evidence_hash_and_draft(self):
        a = run(ENC, [fact([anchor(1)])], INST)["document"]["evidence_hash"]
        b = run(ENC, [fact([anchor(1, (0.2, 0.1, 0.5, 0.3))])], INST)["document"]["evidence_hash"]
        self.assertNotEqual(a, b)


class StoreEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.reg = SessionRegistry()
        self.store = EncounterStore(EncounterRecord(ENC, INST, {"res-1"}), self.reg, AuditLog())
        self.res = self.reg.start("res-1", INST, {"resident"})
        self.kw = dict(fact_id="h1", field="lab.hemoglobin", value=7.0, clinical_date=None, assertion="present")

    @unittest.skipIf(HAVE_CONTRACT, "contract present")
    def test_fails_closed_without_contract(self):
        with self.assertRaises(RuntimeError):
            self.store.promote_candidate_evidence(self.res, evidence([[anchor()]]), 0, page_count=2, **self.kw)

    @unittest.skipUnless(HAVE_CONTRACT, "needs contracts.evidence_v2 from PR #11")
    def test_promotes_with_anchors_and_session_reviewer(self):
        f = self.store.promote_candidate_evidence(self.res, evidence([[anchor(2), anchor(3)]]), 0, page_count=3, **self.kw)
        self.assertEqual((f.page, len(f.anchors), f.verified_by), (2, 2, "res-1"))

    @unittest.skipUnless(HAVE_CONTRACT, "needs contracts.evidence_v2 from PR #11")
    def test_refusals(self):
        with self.assertRaises(PermissionError):  # anchor beyond the server's known page count
            self.store.promote_candidate_evidence(self.res, evidence([[anchor(5)]]), 0, page_count=3, **self.kw)
        with self.assertRaises(ValueError):  # no anchor and no reviewer page
            self.store.promote_candidate_evidence(self.res, evidence([[]]), 0, page_count=3, **self.kw)
        with self.assertRaises(ValueError):  # contract rejects foreign-source anchor
            self.store.promote_candidate_evidence(self.res, evidence([[anchor(sha="b" * 64)]]), 0, page_count=3, **self.kw)
        with self.assertRaises(PermissionError):  # another encounter's extraction
            self.store.promote_candidate_evidence(self.res, evidence([[anchor()]], enc="other"), 0, page_count=3, **self.kw)
        self.assertEqual(self.store.facts(self.res), [])

    @unittest.skipUnless(HAVE_CONTRACT, "needs contracts.evidence_v2 from PR #11")
    def test_unanchored_with_reviewer_page(self):
        f = self.store.promote_candidate_evidence(self.res, evidence([[]]), 0, page_count=3, page=1, **self.kw)
        self.assertEqual((f.page, f.anchors), (1, ()))
