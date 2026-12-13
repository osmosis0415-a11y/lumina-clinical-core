import copy
import unittest
from contracts.ai_gateway_v1 import AIRequest, BasicPolicy, Scope, validate_result

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope("synthetic-hospital", "fictional-encounter")
        self.request = AIRequest(self.scope, "job-1", "a"*64, 1, 100, "retry-1")
        self.result = {"version": 1, "job_id": "job-1", "model": "mock-v1", "state": "COMPLETED", "tokens": 20, "export_allowed": False, "evidence": {"version": 2, "extraction": {"source_sha256": "a"*64, "encounter_id": "fictional-encounter", "candidates": [{"field": "observation", "transcription": "fictional", "region": "page", "date_as_written": None, "status": "UNVERIFIED"}]}, "anchors": [[{"page": 1, "bbox": [0,0,1,1], "source_sha256": "a"*64}]]}}
    def check(self, result=None, scope=None):
        return validate_result(self.request, self.result if result is None else result, authorized_scope=self.scope if scope is None else scope, approved_model="mock-v1")
    def test_valid(self):
        self.assertEqual(self.check(), self.result)
    def test_default_disabled(self):
        self.assertFalse(BasicPolicy().permits(self.request, 0))
    def test_budget(self):
        self.assertTrue(BasicPolicy(1,100,50).permits(self.request, 50))
        self.assertFalse(BasicPolicy(1,100,50).permits(self.request, 51))
    def test_scope(self):
        with self.assertRaises(ValueError): self.check(scope=Scope("other", "fictional-encounter"))
    def test_result_mutations(self):
        for key, value in [("export_allowed", True), ("model", "other"), ("job_id","job-2"), ("tokens",101), ("tokens",True), ("state","RUNNING"), ("version",True)]:
            with self.subTest(key=key,value=value):
                bad=copy.deepcopy(self.result); bad[key]=value
                with self.assertRaises(ValueError): self.check(bad)
    def test_missing_anchor(self):
        self.result["evidence"]["anchors"]=[[]]
        with self.assertRaises(ValueError): self.check()
    def test_wrong_source(self):
        self.result["evidence"]["extraction"]["source_sha256"]="b"*64
        with self.assertRaises(ValueError): self.check()
    def test_failure_without_evidence(self):
        self.result.update(state="FAILED",evidence=None)
        self.assertEqual(self.check()["state"],"FAILED")
    def test_failure_with_evidence(self):
        self.result["state"]="FAILED"
        with self.assertRaises(ValueError): self.check()
    def test_wrong_page(self):
        self.result["evidence"]["anchors"][0][0]["page"]=2
        with self.assertRaises(ValueError): self.check()
if __name__ == "__main__":
    unittest.main()
