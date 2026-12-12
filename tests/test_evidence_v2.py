import unittest
from contracts.evidence_v2 import validate_evidence

class EvidenceTests(unittest.TestCase):
    def payload(self):
        digest = "a"*64
        return {"version":2,"extraction":{"source_sha256":digest,"encounter_id":"fictional","candidates":[{"field":"lab.hb","transcription":"7","region":None,"date_as_written":None,"status":"UNVERIFIED"}]},"anchors":[[{"page":1,"bbox":[0,0,0.5,0.5],"source_sha256":digest}]]}
    def test_valid(self):
        self.assertEqual(validate_evidence(self.payload())["version"],2)
    def test_unknown_anchor_remains_unverified(self):
        p=self.payload();p["anchors"]=[[]]
        self.assertEqual(validate_evidence(p)["extraction"]["candidates"][0]["status"],"UNVERIFIED")
    def test_bad_anchor(self):
        for key,value in [("page",True),("page",0),("bbox",[0,0,0,1]),("bbox",[0,0,float("nan"),1]),("source_sha256","b"*64)]:
            with self.subTest(key=key,value=value):
                p=self.payload();p["anchors"][0][0][key]=value
                with self.assertRaises(ValueError): validate_evidence(p)
    def test_missing_group(self):
        p=self.payload();p["anchors"]=[]
        with self.assertRaises(ValueError): validate_evidence(p)
    def test_no_promotion(self):
        p=self.payload();p["extraction"]["candidates"][0]["status"]="VERIFIED"
        with self.assertRaises(ValueError): validate_evidence(p)
