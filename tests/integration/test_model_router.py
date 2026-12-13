import json
import unittest
from pathlib import Path
from dataclasses import replace
from contracts.ai_gateway_v1 import AIRequest, Scope
from contracts.model_router_v1 import ModelManifest, select_basic

class RouterTests(unittest.TestCase):
    def setUp(self):
        self.scope=Scope("demo", "case")
        self.request=AIRequest(self.scope,"job","a"*64,1,100,"key")
        self.manifest=ModelManifest("mock","demo","v1",("image","pdf"),2,200,True)
    def route(self, **changes):
        args=dict(authorized_scope=self.scope,plan="basic",media="image",manifest=self.manifest,available=True,synthetic=True)
        args.update(changes)
        return select_basic(self.request, **args)
    def test_ready(self):
        self.assertEqual(self.route().model,self.manifest)
        self.assertEqual(self.route().state,"READY")
    def test_fail_closed(self):
        for changes, reason in [
            ({"plan":"premium"},"ENTITLEMENT_DENIED"),
            ({"synthetic":False},"SYNTHETIC_ONLY"),
            ({"manifest":None},"NO_APPROVED_MODEL"),
            ({"manifest":replace(self.manifest,approved=False)},"NO_APPROVED_MODEL"),
            ({"available":False},"PROVIDER_UNAVAILABLE"),
            ({"media":"text"},"CAPABILITY_LIMIT"),
            ({"authorized_scope":Scope("other","case")},"SCOPE_MISMATCH"),
            ({"manifest":replace(self.manifest,max_tokens=99)},"CAPABILITY_LIMIT")]:
            with self.subTest(reason=reason):
                decision=self.route(**changes)
                self.assertEqual(decision.reason,reason)
                self.assertIsNone(decision.model)
    def test_defaults(self):
        self.assertEqual(select_basic(self.request,authorized_scope=self.scope,plan="basic",media="image").state,"REJECTED")
    def test_invalid_manifest(self):
        for changes in ({"max_pages":True},{"media":("image","image")},{"approved":1}):
            with self.assertRaises(ValueError):
                replace(self.manifest,**changes)
    def test_schema_shape(self):
        root=Path(__file__).resolve().parents[2]/"contracts"
        for name in ("ai-request-v1","ai-result-v1","basic-policy-v1","model-manifest-v1","evidence-v2"):
            schema=json.loads((root/(name+".schema.json")).read_text())
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]),set(schema["properties"]))
            self.assertEqual(schema["$schema"],"https://json-schema.org/draft/2020-12/schema")
