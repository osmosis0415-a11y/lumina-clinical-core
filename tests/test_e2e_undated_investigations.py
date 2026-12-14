import copy
import unittest
from dsa.clinical_engine import run
from dsa.claim_verifier import verify
from dsa.narrative import document_hash
from dsa.evidence_ledger import Fact

def lab(fid,field,value,unit,day=None):
    return Fact(fid,"case","lab."+field,{"value":value,"unit":unit},"fictional",1,"line",day,
                "fixture-reviewer","present","demo")

class UndatedInvestigationTests(unittest.TestCase):
    def setUp(self):
        self.facts=[lab("h1","hemoglobin",9.0,"g/dL","2026-06-17"),
                    lab("h2","hemoglobin",10.6,"g/dL"),
                    lab("k1","potassium",4.3,"mmol/L","2026-06-16"),
                    lab("k2","potassium",4.9,"mmol/L"),
                    lab("k3","potassium",3.0,"mmol/L")]
    def test_benchmark_negation_and_conflict_regression(self):
        result=run("case",self.facts,"demo")
        check=result["verification"]
        self.assertEqual(check["critical_count"],0,check["issues"])
        conflicts=[c for c in result["document"]["claims"] if c["kind"]=="conflict"]
        self.assertTrue(any(set(c["evidence_ids"])=={"k2","k3"} for c in conflicts))
        self.assertFalse(check["final_export_allowed"])
        self.assertTrue(check["release_blocked"])
    def test_real_negation_still_rejected_with_undated_evidence(self):
        result=run("case",self.facts,"demo")
        doc=copy.deepcopy(result["document"])
        claim=next(c for c in doc["claims"] if c["section"]=="investigations" and "h2" in c["evidence_ids"])
        claim["text"]="No "+claim["text"]
        doc["document_hash"]=document_hash(doc)
        self.assertIn("NEGATION_INTRODUCED",{x["type"] for x in verify(doc,self.facts)["issues"]})
    def test_conflict_omission_still_rejected(self):
        result=run("case",self.facts,"demo")
        doc=copy.deepcopy(result["document"])
        doc["claims"]=[c for c in doc["claims"] if c["kind"]!="conflict"]
        doc["document_hash"]=document_hash(doc)
        self.assertIn("CONFLICT_NOT_SURFACED",{x["type"] for x in verify(doc,self.facts)["issues"]})
    def test_dated_result_does_not_get_undated_exception(self):
        facts=[lab("h1","hemoglobin",9.0,"g/dL","2026-06-17")]
        doc=run("case",facts,"demo")["document"]
        claim=next(c for c in doc["claims"] if c["section"]=="investigations")
        claim["text"]+=" (date not documented)"
        doc["document_hash"]=document_hash(doc)
        self.assertIn("NEGATION_INTRODUCED",{x["type"] for x in verify(doc,facts)["issues"]})

    def test_conflict_superset_does_not_count_as_surfaced(self):
        doc=run("case",self.facts,"demo")["document"]
        claim=next(c for c in doc["claims"] if c["kind"]=="conflict" and set(c["evidence_ids"])=={"k2","k3"})
        claim["evidence_ids"].append("h1")
        doc["document_hash"]=document_hash(doc)
        kinds={x["type"] for x in verify(doc,self.facts)["issues"]}
        self.assertIn("CONFLICT_CLAIM_INVALID",kinds)
        self.assertIn("CONFLICT_NOT_SURFACED",kinds)

    def test_duplicate_conflict_evidence_does_not_count(self):
        doc=run("case",self.facts,"demo")["document"]
        claim=next(c for c in doc["claims"] if c["kind"]=="conflict" and set(c["evidence_ids"])=={"k2","k3"})
        claim["evidence_ids"].append("k2")
        doc["document_hash"]=document_hash(doc)
        kinds={x["type"] for x in verify(doc,self.facts)["issues"]}
        self.assertIn("CONFLICT_CLAIM_INVALID",kinds)
        self.assertIn("CONFLICT_NOT_SURFACED",kinds)
