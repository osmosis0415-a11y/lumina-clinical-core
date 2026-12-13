import copy
import unittest
from contracts.ai_gateway_v1 import AIRequest, Scope
from contracts.draft_result_v1 import validate_draft_result

class DraftContractTests(unittest.TestCase):
    def setUp(self):
        self.scope=Scope("demo","case")
        self.req=AIRequest(self.scope,"job","a"*64,1,100,"key")
        self.payload=dict(version=1,job_id="job",model="mock",state="COMPLETED",tokens=20,export_allowed=False,claims={"course":[dict(text="Fictional observation",evidence_ids=["f1"])]})
    def check(self,p=None,scope=None):
        return validate_draft_result(self.req,self.payload if p is None else p,authorized_scope=self.scope if scope is None else scope,approved_model="mock",sections=["course"])
    def test_valid(self):
        self.assertEqual(self.check(),self.payload)
    def test_scope(self):
        with self.assertRaises(ValueError): self.check(scope=Scope("other","case"))
    def test_bad_envelopes(self):
        for key,value in [("version",True),("tokens",101),("export_allowed",True),("model","other"),("job_id","other"),("state","FAILED"),("claims",{}),("claims",{"other":[]})]:
            with self.subTest(key=key):
                p=copy.deepcopy(self.payload);p[key]=value
                with self.assertRaises(ValueError): self.check(p)
    def test_bad_claims(self):
        for claim in [{},{"text":"fictional","evidence_ids":[]},{"text":" ","evidence_ids":["f1"]},{"text":"fictional","evidence_ids":["f1","f1"]},{"text":"fictional","evidence_ids":["f1"],"kind":"conflict"}]:
            p=copy.deepcopy(self.payload);p["claims"]["course"]=[claim]
            with self.assertRaises(ValueError): self.check(p)
    def test_abstention(self):
        p=dict(self.payload,state="ABSTAINED",claims=None)
        self.assertEqual(self.check(p),p)
