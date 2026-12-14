import unittest
import threading
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from contracts.ai_gateway_v1 import AIRequest,Scope
from dsa.ai_gateway import NotDispatched
from dsa.turbo_engine import TurboAdapter,turbo_plan
from dsa.florence_clinical import MODEL_ID
from dsa.source_ingestion import ingest_source
from dsa.access_control import SessionRegistry,EncounterRecord
from test_florence_clinical import picture,output

class TurboTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("res","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"res"})
        self.s=ingest_source(self.user,self.record,self.reg,picture(),"image/png")
        self.calls=0;self.now=0
    def recognize(self,raw,cap):
        self.calls+=1;return output()
    def adapter(self,**kw):
        return TurboAdapter(self.recognize,fingerprint="test",clock=lambda:self.now,**kw)
    def request(self,s=None,job="a",tokens=512):
        s=s or self.s
        return AIRequest(Scope(s.institution,s.encounter),job,s.sha256,len(s.pages),tokens,job)
    def call(self,a,job="a",s=None,tokens=512):
        s=s or self.s
        return a(self.request(s,job,tokens),MODEL_ID,s)
    def test_cache_preserves_unverified_result_and_tokens(self):
        a=self.adapter();x=self.call(a);y=self.call(a,"b")
        self.assertEqual(self.calls,1);self.assertEqual(y["job_id"],"b")
        self.assertEqual(x["tokens"],y["tokens"]);self.assertFalse(y["export_allowed"])
        self.assertEqual(y["evidence"]["extraction"]["candidates"][0]["status"],"UNVERIFIED")
        y["evidence"]["extraction"]["candidates"][0]["transcription"]="tamper"
        self.assertNotEqual(self.call(a,"c")["evidence"],y["evidence"])
    def test_scope_budget_expiry_and_clear(self):
        a=self.adapter(ttl_seconds=1)
        self.call(a);self.call(a,"b",replace(self.s,encounter="other"))
        self.call(a,"c",replace(self.s,institution="other"));self.call(a,"d",tokens=256)
        self.assertEqual(self.calls,4)
        self.now=2;self.call(a,"e");self.assertEqual(self.calls,5)
        a.clear();self.call(a,"f");self.assertEqual(self.calls,6)
    def test_cache_disabled_and_byte_limit(self):
        for a in (self.adapter(cache_entries=0),self.adapter(cache_bytes=1)):
            self.call(a);self.call(a,"b");self.assertEqual(a.stats()["entries"],0)
        self.assertEqual(self.calls,4)
    def test_tamper_rejected_before_hit(self):
        a=self.adapter();self.call(a)
        with self.assertRaises(ValueError):self.call(a,"b",replace(self.s,original=b"bad"))
        self.assertEqual(self.calls,1)
    def test_same_key_backpressure_and_serialized_inference(self):
        started=threading.Event();release=threading.Event()
        def recognize(raw,cap):
            started.set()
            if not release.wait(5):raise RuntimeError("test timeout")
            return output()
        a=TurboAdapter(recognize,fingerprint="test",concurrent_jobs=1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future=pool.submit(self.call,a)
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaises(NotDispatched):self.call(a,"b")
                with self.assertRaises(NotDispatched):self.call(a,"c",replace(self.s,encounter="other"))
                a.clear()
            finally:release.set()
            self.assertEqual(future.result()["state"],"COMPLETED")
        self.assertEqual(a.stats()["entries"],0)
    def test_blank_not_cached(self):
        a=self.adapter();s=ingest_source(self.user,self.record,self.reg,picture(True),"image/png")
        self.assertEqual(self.call(a,s=s)["state"],"ABSTAINED")
        self.assertEqual(a.stats()["entries"],0)
    def test_routing_does_not_unlock_model(self):
        p=turbo_plan(self.user,self.record,self.reg,self.s,{1:"HANDWRITTEN"})
        self.assertEqual(p["pages"][0]["state"],"MODEL_UNAPPROVED")
        self.assertFalse(p["automatic_dispatch"])
        self.reg.end(self.user)
        with self.assertRaises(PermissionError):turbo_plan(self.user,self.record,self.reg,self.s,{1:"PRINTED"})
