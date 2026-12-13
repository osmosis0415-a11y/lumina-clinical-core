import tempfile
import unittest
from pathlib import Path
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.audit_log import AuditLog
from dsa.records import EncounterStore
from dsa.persistent_records import PersistentEncounterStore
from dsa.evidence_ledger import Fact

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"review.sqlite"
        self.reg=SessionRegistry()
        self.rec=EncounterRecord("case","hospital",{"res"})
        self.user=self.reg.start("res","hospital",{"resident"})
        self.store=self.open()

    def open(self):
        return PersistentEncounterStore(self.path,self.rec,self.reg)

    def add(self,ident,field,value,day="2026-12-01",assertion="present"):
        fact=Fact(ident,"case",field,value,"sha256:"+"a"*64,1,"row",day,assertion=assertion,institution="hospital")
        self.store.add_fact(self.user,fact)
        return fact

    def test_explicit_discharge_only_and_sources(self):
        self.add("m1","medication.demo",{"name":"Demo","status":"ordered","dose":1,"unit":"tablet"})
        self.add("m2","medication.demo",{"name":"Demo","status":"withheld"},"2026-12-02")
        view=self.open().clinical_review(self.user)
        med=view["medications"][0]
        self.assertEqual(med["discharge_entries"],[])
        self.assertEqual(med["discharge_review_status"],"NOT_DOCUMENTED")
        self.assertEqual(set(view["sources"]),{"m1","m2"})
        self.add("m3","medication.demo",{"name":"Demo","status":"discharge","dose":1,"unit":"tablet","frequency":"documented"})
        self.assertEqual(self.open().clinical_review(self.user)["medications"][0]["discharge_entries"][0]["evidence_id"],"m3")

    def test_discharge_contradictory_assertions(self):
        self.add("m1","medication.demo",{"status":"discharge","dose":1,"frequency":"documented"})
        self.add("m2","medication.demo",{"status":"discharge","dose":1,"frequency":"documented"},assertion="absent")
        self.assertEqual(self.store.clinical_review(self.user)["medications"][0]["discharge_review_status"],"REVIEW_REQUIRED")

    def test_grid_units_conflicts_and_undated(self):
        self.add("l1","lab.hemoglobin",{"value":9.4,"unit":"g/dL"})
        self.add("l2","lab.hemoglobin",{"value":10.1,"unit":"g/dL"},"2026-12-02")
        self.add("l3","lab.hemoglobin",{"value":10.2,"unit":"g/dL"},"2026-12-02")
        self.add("l4","lab.hemoglobin",{"value":94,"unit":"g/L"},"2026-12-03")
        self.add("l5","lab.hemoglobin",{"value":9,"unit":"g/dL"},None)
        v=self.open().clinical_review(self.user)
        self.assertEqual(v["investigations"]["columns"],["2026-12-01","2026-12-02","2026-12-03"])
        row=next(x for x in v["numeric_series"] if x["unit"]=="g/dL")
        self.assertEqual([p["value"] for g in row["groups"] for p in g],[9.4])
        self.assertEqual(row["omitted"][0]["date"],"2026-12-02")
        self.assertEqual(row["undated_evidence_ids"],["l5"])
        self.assertEqual(set(v["sources"]),{"l1","l2","l3","l4","l5"})
        self.assertTrue(any(k=="INV_UNIT_MISMATCH" for k,r in v["investigation_flags"] if False) if "investigation_flags" in v else any(k=="INV_UNIT_MISMATCH" for k,r in v["investigations"]["flags"]))

    def test_different_date_basis_not_combined(self):
        self.add("a","lab.creatinine",{"value":1,"unit":"mg/dL","collected":"2026-12-01"})
        self.add("b","lab.creatinine",{"value":2,"unit":"mg/dL","reported":"2026-12-02"},"2026-12-02")
        groups=self.store.clinical_review(self.user)["numeric_series"][0]["groups"]
        self.assertEqual(len(groups),2)

    def test_parity_and_retraction(self):
        f=self.add("a","lab.hemoglobin",{"value":9,"unit":"g/dL"})
        memory=EncounterStore(self.rec,self.reg,AuditLog())
        memory.add_fact(self.user,f)
        self.assertEqual(memory.clinical_review(self.user),self.open().clinical_review(self.user))
        self.store.retract_fact(self.user,"a","fictional correction")
        self.assertEqual(self.open().clinical_review(self.user)["sources"],{})

    def test_authorization_and_no_export(self):
        self.add("a","lab.hemoglobin",{"value":9,"unit":"g/dL"})
        other=self.reg.start("other","elsewhere",{"resident"})
        with self.assertRaises(PermissionError):
            self.open().clinical_review(other)
        self.assertFalse(self.store.clinical_review(self.user)["final_export_allowed"])
