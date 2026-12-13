"""Multiple documents: one extraction job per source, reviewer promotion, then one encounter-level draft.

Sequential and synthetic. Simultaneous batch orchestration belongs to B06 and is not implemented here.
"""
import os
import tempfile
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import AIGateway, GatewayConfig, Limits, Route, UsageStore
from dsa.audit_log import AuditLog
from dsa.records import EncounterStore

INST, ENC = "synthetic-hospital", "fictional-encounter"
LAB, NOTE = "1" * 64, "2" * 64          # two source documents (digests of stored files)
PAGES = {LAB: 2, NOTE: 3}                # server-side page counts of the stored files
ROUTE = Route("basic-default", "mock", "mock-v1", per_page=10, per_1k_tokens=100, max_pages=10, max_tokens=4000,
              revision="r1", media=("image", "pdf", "text"), approved=True)
BIG = Limits(100, 100000, 100000)
CANDIDATES = {LAB: [("hemoglobin", "9.4 g/dL", 2)], NOTE: [("diagnosis", "Fictional pneumonia", 1),
                                                          ("complaint", "fever for 3 days", 3)]}


def provider(request, model):
    rows = CANDIDATES[request.source_sha256]
    return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": 300,
            "export_allowed": False, "evidence": {"version": 2, "extraction": {
                "source_sha256": request.source_sha256, "encounter_id": request.scope.encounter, "candidates": [
                    {"field": f, "transcription": t, "region": f"line {i}", "date_as_written": None, "status": "UNVERIFIED"}
                    for i, (f, t, _) in enumerate(rows)]},
                "anchors": [[{"page": p, "bbox": [0.1, 0.1, 0.9, 0.2], "source_sha256": request.source_sha256}]
                            for _, _, p in rows]}}


def echo_draft(request, model, items):
    return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": 500,
            "export_allowed": False, "claims": {s: [dict(c) for c in cs] for s, cs in items.items()}}


class MultiDocumentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = SessionRegistry()
        self.rec = EncounterRecord(ENC, INST, {"res-1"})
        self.res = self.reg.start("res-1", INST, {"resident"})
        config = GatewayConfig(routes={"basic-default": ROUTE},
                               institution_limits={(INST, p): BIG for p in ("day", "month")},
                               user_limits={(INST, "res-1", p): BIG for p in ("day", "month")})
        self.usage = UsageStore(os.path.join(self.tmp.name, "u.sqlite3"))
        self.gw = AIGateway(self.usage, config, self.reg, provider, availability=lambda r: True,
                            draft_provider=echo_draft)
        self.es = EncounterStore(self.rec, self.reg, AuditLog())

    def tearDown(self):
        self.tmp.cleanup()

    def extract_and_promote(self, sha, plan):
        out = self.gw.extract(self.res, self.rec, job_id=f"x-{sha[:4]}", idempotency_key=f"kx-{sha[:4]}",
                              source_sha256=sha, pages=PAGES[sha], max_tokens=2000, media="pdf")
        self.assertEqual(out["state"], "COMPLETED")
        evidence = out["result"]["evidence"]
        for i, (fact_id, field, value) in enumerate(plan):
            self.es.promote_candidate_evidence(self.res, evidence, i, page_count=PAGES[sha], fact_id=fact_id,
                                               field=field, value=value, clinical_date="2026-12-01", assertion="present")
        return evidence

    def test_two_documents_then_one_encounter_draft(self):
        self.extract_and_promote(LAB, [("lab-hb", "lab.hemoglobin", {"value": 9.4, "unit": "g/dL"})])
        self.extract_and_promote(NOTE, [("dx-1", "diagnosis.primary", "Fictional pneumonia"),
                                        ("cc-1", "complaint.fever", "fever for 3 days")])
        sources = {f.id: f.source for f in self.es.facts(self.res)}
        self.assertEqual(set(sources.values()), {"sha256:" + LAB, "sha256:" + NOTE})
        out = self.gw.draft(self.res, self.rec, self.es, job_id="draft-1", idempotency_key="kd-1", max_tokens=2000)
        self.assertEqual(out["verification"]["critical_count"], 0, out["verification"]["issues"])
        version = self.es.versions(self.res)[-1]
        self.assertEqual(version["provenance"]["model"], "mock-v1")
        cited = set()
        doc = [v for v in self.es.approvals(self.res)]  # no approvals yet
        self.assertEqual(doc, [])
        # every promoted fact from both documents is cited in the stored draft
        stored = self.es._versions[-1]["document"]["claims"]
        for c in stored:
            cited.update(c["evidence_ids"])
        self.assertTrue({"lab-hb", "dx-1", "cc-1"} <= cited)
        rows = self.usage.metering(INST, month=self.usage.get(INST, "kd-1")["month"])
        self.assertEqual(sorted(r["kind"] for r in rows), ["draft", "extract", "extract"])

    def test_anchor_from_another_document_is_refused(self):
        evidence = self.extract_and_promote(LAB, [("lab-hb", "lab.hemoglobin", {"value": 9.4, "unit": "g/dL"})])
        evidence["anchors"][0][0]["source_sha256"] = NOTE
        with self.assertRaises(ValueError):
            self.es.promote_candidate_evidence(self.res, evidence, 0, page_count=PAGES[LAB], fact_id="lab-hb2",
                                               field="lab.hemoglobin", value={"value": 9.4, "unit": "g/dL"},
                                               clinical_date="2026-12-01", assertion="present")

    def test_page_beyond_stored_document_is_refused(self):
        out = self.gw.extract(self.res, self.rec, job_id="x-lab", idempotency_key="kx-lab", source_sha256=LAB,
                              pages=PAGES[LAB], max_tokens=2000, media="pdf")
        with self.assertRaises(PermissionError):
            self.es.promote_candidate_evidence(self.res, out["result"]["evidence"], 0, page_count=1, fact_id="hb",
                                               field="lab.hemoglobin", value={"value": 9.4, "unit": "g/dL"},
                                               clinical_date=None, assertion="present")

    def test_new_document_needs_a_new_draft_job(self):
        self.extract_and_promote(NOTE, [("dx-1", "diagnosis.primary", "Fictional pneumonia"),
                                        ("cc-1", "complaint.fever", "fever for 3 days")])
        self.gw.draft(self.res, self.rec, self.es, job_id="draft-1", idempotency_key="kd-1", max_tokens=2000)
        self.extract_and_promote(LAB, [("lab-hb", "lab.hemoglobin", {"value": 9.4, "unit": "g/dL"})])
        with self.assertRaises(ValueError):       # evidence changed: the old draft request cannot be replayed
            self.gw.draft(self.res, self.rec, self.es, job_id="draft-1", idempotency_key="kd-1", max_tokens=2000)
        out = self.gw.draft(self.res, self.rec, self.es, job_id="draft-2", idempotency_key="kd-2", max_tokens=2000)
        self.assertEqual(out["verification"]["critical_count"], 0)
