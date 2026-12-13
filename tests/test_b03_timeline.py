import unittest
from dataclasses import replace
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.audit_log import AuditLog
from dsa.evidence_ledger import Fact
from dsa.records import EncounterStore

class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.reg = SessionRegistry()
        self.record = EncounterRecord("case", "hospital", {"resident"})
        self.user = self.reg.start("resident", "hospital", {"resident"})
        self.store = EncounterStore(self.record, self.reg, AuditLog())

    def fact(self, ident="f1", day="2026-12-01", value=None, assertion="present"):
        return Fact(ident, "case", "lab.hemoglobin",
                    {"value": 9.4, "unit": "g/dL"} if value is None else value,
                    "sha256:" + "a"*64, 1, "row 2", day, "spoofed", assertion, "hospital",
                    anchors=[{"page":1,"bbox":[0,0,1,1],"source_sha256":"a"*64}])

    def test_input_and_output_cannot_mutate_stored_evidence(self):
        f = self.fact()
        saved = self.store.add_fact(self.user, f)
        before = self.store.timeline(self.user)
        f.value["value"] = 999
        f.anchors[0]["bbox"][0] = .5
        saved.value["value"] = 888
        before["sources"]["f1"]["anchors"][0]["bbox"][0] = .4
        actual = self.store.facts(self.user)[0]
        self.assertEqual(actual.value["value"], 9.4)
        self.assertEqual(actual.anchors[0]["bbox"][0], 0)
        self.assertEqual(actual.verified_by, "resident")

    def test_dates_sources_and_no_export(self):
        for f in [self.fact("late","2026-12-03"), self.fact("unknown",None), self.fact("early","2026-12-01")]:
            self.store.add_fact(self.user,f)
        t = self.store.timeline(self.user)
        self.assertEqual([d["date"] for d in t["dated"]], ["2026-12-01","2026-12-03"])
        self.assertIsNone(t["undated"][0]["date"])
        self.assertEqual(set(t["sources"]), {"late","unknown","early"})
        self.assertEqual(t["sources"]["early"]["page"],1)
        self.assertFalse(t["final_export_allowed"])

    def test_correction_and_retraction_change_projection(self):
        self.store.add_fact(self.user,self.fact())
        old = self.store.timeline(self.user)["evidence_hash"]
        self.store.correct_fact(self.user,"f1",self.fact("f2"),"fictional correction")
        t = self.store.timeline(self.user)
        self.assertNotEqual(t["evidence_hash"],old)
        self.assertEqual(set(t["sources"]),{"f2"})
        self.store.retract_fact(self.user,"f2","fictional retraction")
        self.assertEqual(self.store.timeline(self.user)["sources"],{})
        self.assertEqual([e["action"] for e in self.store.history(self.user)],["add","correct","retract"])

    def test_denied_access(self):
        for user in [self.reg.start("outsider","hospital",{"resident"}),
                     self.reg.start("foreign","other",{"resident"}),
                     self.reg.start("audit","hospital",{"auditor"})]:
            with self.assertRaises(PermissionError):
                self.store.timeline(user)
        self.reg.end(self.user)
        with self.assertRaises(PermissionError):
            self.store.timeline(self.user)

    def test_foreign_facts_refused(self):
        for f in [replace(self.fact(),encounter="other"),replace(self.fact(),institution="other")]:
            with self.assertRaises(PermissionError):
                self.store.add_fact(self.user,f)
        self.assertEqual(self.store.timeline(self.user)["sources"],{})

    def test_unanchored_page_must_be_within_source(self):
        evidence = {"version":2,"anchors":[[]],"extraction":{"source_sha256":"a"*64,
            "encounter_id":"case","candidates":[{"field":"hemoglobin","transcription":"9.4",
            "region":"row 2","date_as_written":None,"status":"UNVERIFIED"}]}}
        for page in (0,3,True):
            with self.assertRaises(PermissionError):
                self.store.promote_candidate_evidence(self.user,evidence,0,page_count=2,
                    page=page,fact_id="hb",field="lab.hemoglobin",value=9.4,
                    clinical_date=None,assertion="present")
        self.assertEqual(self.store.facts(self.user),[])
