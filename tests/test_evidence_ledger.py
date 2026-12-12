import unittest
from dsa.evidence_ledger import Fact, assess, draft_packet

def fact(id="a", encounter="demo", field="patient.sex", value="male", verified_by="reviewer"):
    return Fact(id, encounter, field, value, "synthetic-page", 1, "r1", "2026-01-01", verified_by)

class EvidenceTests(unittest.TestCase):
    def test_conflicting_sex(self):
        self.assertIn(("CONFLICT","patient.sex"), assess("demo",[fact(),fact("b",value="female")]))
    def test_conflicting_procedure(self):
        a=fact(field="procedure.tubectomy_status",value="done")
        b=fact("b",field="procedure.tubectomy_status",value="not done")
        self.assertIn(("CONFLICT","procedure.tubectomy_status"),assess("demo",[a,b]))
    def test_cross_patient(self):
        p=draft_packet("demo",[fact(),fact("b",encounter="other")])
        self.assertEqual(len(p["facts"]),1)
        self.assertIn(("CROSS_PATIENT","b"),p["flags"])
    def test_unverified(self):
        self.assertIn(("UNVERIFIED","a"),assess("demo",[fact(verified_by="")]))
    def test_duplicate(self):
        self.assertIn(("DUPLICATE_FACT_ID","a"),assess("demo",[fact(),fact()]))
    def test_missing(self):
        self.assertIn(("MISSING_VALUE","a"),assess("demo",[fact(value=None)]))
    def test_final_export_always_disabled(self):
        self.assertFalse(draft_packet("demo",[fact()])["final_export_allowed"])
    def test_invalid_date(self):
        with self.assertRaises(ValueError):
            Fact("a","demo","x",1,"source",1,"r","invalid")
    def test_integrity_hash(self):
        self.assertNotEqual(draft_packet("demo",[fact()])["evidence_hash"],
                            draft_packet("demo",[fact(value="female")])["evidence_hash"])

if __name__ == "__main__":
    unittest.main()
