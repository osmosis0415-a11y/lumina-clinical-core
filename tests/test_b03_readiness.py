import tempfile
import unittest
from pathlib import Path
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore

class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"case.sqlite"
        self.registry=SessionRegistry()
        self.record=EncounterRecord("case","hospital",{"res","dr","audit"})
        self.res=self.registry.start("res","hospital",{"resident"})
        self.dr=self.registry.start("dr","hospital",{"treating_clinician"})
        self.audit=self.registry.start("audit","hospital",{"auditor"})
        self.store=self.open()

    def open(self):
        return PersistentEncounterStore(self.path,self.record,self.registry)

    def add(self,ident,value):
        self.store.add_fact(self.res,Fact(ident,"case","lab.hemoglobin",
            {"value":value,"unit":"g/dL"},"sha256:"+"a"*64,1,"row",
            "2026-12-01",institution="hospital"))

    def conflict(self):
        self.add("a",9)
        self.add("b",11)
        view=self.store.discharge_readiness(self.res)
        group=next(g for g in view["conflicts"] if g["kind"]=="INVESTIGATION")
        return view,group

    def resolve(self,view,group,ids,**kw):
        options=dict(expected_head=self.store.head(self.res),
            expected_evidence_hash=view["evidence_hash"],reason="fictional source correction",
            attest_reviewed_sources=True)
        options.update(kw)
        return self.store.resolve_conflict(self.res,group["key"],retract_ids=ids,**options)

    def test_conflict_resolution_restart(self):
        v,g=self.conflict()
        self.assertEqual(set(v["sources"]),{"a","b"})
        self.resolve(v,g,["b"])
        new=self.open().discharge_readiness(self.res)
        self.assertEqual(new["conflicts"],[])
        self.assertEqual([f.id for f in self.open().facts(self.res)],["a"])
        self.assertEqual(self.open().history(self.res)[-1]["action"],"retract")
        self.assertFalse(new["final_export_allowed"])

    def test_resolution_refuses_stale_and_unreviewed(self):
        v,g=self.conflict()
        head=self.store.head(self.res)
        for ids,options in [(["b"],{"attest_reviewed_sources":False}),
                            (["a","b"],{}),(["foreign"],{}),
                            (["b"],{"expected_head":head-1}),
                            (["b"],{"expected_evidence_hash":"wrong"})]:
            with self.assertRaises(ValueError):
                self.resolve(v,g,ids,**options)
        self.assertEqual(self.store.head(self.res),head)
        self.assertEqual(len(self.store.facts(self.res)),2)

    def test_missing_and_stale_draft(self):
        self.add("a",9)
        self.assertEqual(self.store.discharge_readiness(self.res)["status"],"DRAFT_REQUIRED")
        self.store.draft(self.res)
        v=self.open().discharge_readiness(self.res)
        self.assertEqual(v["status"],"BLOCKED")
        self.assertIn("diagnoses",v["missing_essential"])
        self.add("b",9)
        self.assertTrue(any(i["type"]=="EVIDENCE_CHANGED" for i in
            self.open().discharge_readiness(self.res)["verification"]["issues"]))

    def test_conflict_refusal_is_persistent(self):
        self.conflict()
        version=self.store.draft(self.res)
        with self.assertRaises(ValueError):
            self.store.approve(self.dr,version["version"],attest_reviewed_sources=True)
        self.assertEqual(self.open().approvals(self.res),[])
        self.assertEqual(self.open().audit_entries(self.audit)[-1]["action"],"approval_refused")

    def test_access_denied(self):
        other=self.registry.start("other","elsewhere",{"resident"})
        with self.assertRaises(PermissionError):
            self.store.discharge_readiness(other)
