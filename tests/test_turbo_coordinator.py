import io
import tempfile
import threading
import unittest
from pathlib import Path
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
from dsa.source_ingestion import ingest_source
from dsa.turbo_engine import TurboAdapter
from dsa.turbo_coordinator import TurboCoordinator
from test_florence_clinical import picture,output
from PIL import Image

class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)
        self.reg=SessionRegistry();self.user=self.reg.start("resident","demo",{"resident"})
        self.other=self.reg.start("second","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident","second"})
        self.source=ingest_source(self.user,self.record,self.reg,picture(),"image/png")
        self.calls=0;self.now=0
    def build(self,recognize=None,approved=True,limit=None,revision=MODEL_REVISION):
        def normal(raw,cap):
            self.calls+=1;return output()
        a=TurboAdapter(recognize or normal,fingerprint="test",concurrent_jobs=2)
        r=Route("local","local",MODEL_ID,0,0,20,10240,revision=revision,approved=approved)
        l=limit or Limits(100,100000,1)
        c=GatewayConfig(routes={"local":r},institution_limits={("demo",p):l for p in ("day","month")},
            user_limits={("demo",u,p):l for u in ("resident","second") for p in ("day","month")})
        self.gateway=AIGateway(UsageStore(str(self.path/"usage.sqlite")),c,self.reg,a,availability=lambda r:True)
        return TurboCoordinator(self.gateway,clock=lambda:self.now,ttl_seconds=2)
    def execute(self,c,job="a",user=None,source=None,**kwargs):
        return c.execute(user or self.user,self.record,source or self.source,job_id=job,idempotency_key=job,max_tokens=512,**kwargs)

    def test_progress_cache_and_no_duplicate_dispatch(self):
        c=self.build();a=self.execute(c);b=self.execute(c,"b")
        self.assertEqual(a["progress"]["pages"],{1:"COMPLETED"})
        self.assertEqual(b["progress"]["pages"],{1:"CACHED"})
        self.assertEqual(self.calls,1)
        self.assertFalse(a["result"]["result"]["export_allowed"])
        self.assertFalse(a["progress"]["promotion_allowed"])
        self.assertIsNone(self.execute(c)["result"])
        self.assertEqual(self.calls,1)
        self.now=3
        self.assertEqual(self.execute(c)["progress"]["state"],"RECOVERY_REQUIRED")
        self.assertEqual(self.calls,1)

    def test_live_progress_and_per_resident_limit(self):
        entered=threading.Event();release=threading.Event()
        def blocking(raw,cap):
            entered.set()
            if not release.wait(5):raise RuntimeError("test deadline")
            return output()
        c=self.build(blocking)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future=pool.submit(self.execute,c)
            try:
                self.assertTrue(entered.wait(5))
                p=c.poll(self.user,self.record,"a")
                self.assertEqual(p["state"],"RUNNING")
                self.assertEqual(p["pages"],{1:"PROCESSING"})
                self.assertNotIn("result",p)
                self.assertEqual(self.execute(c,"b")["progress"]["state"],"BUSY")
                self.assertIsNone(self.gateway.store.get("demo","b"))
                with self.assertRaises(LookupError):c.poll(self.other,self.record,"a")
            finally:release.set()
            self.assertEqual(future.result()["progress"]["state"],"COMPLETED")

    def test_unknown_failure_is_not_retried(self):
        def bad(raw,cap):
            self.calls+=1;raise RuntimeError("synthetic fault")
        c=self.build(bad)
        a=self.execute(c)
        self.assertEqual(a["progress"]["state"],"UNKNOWN")
        self.assertEqual(a["progress"]["pages"],{1:"FAILED"})
        self.assertFalse(a["progress"]["retry_allowed"])
        self.assertIsNone(self.execute(c)["result"])
        self.assertEqual(self.calls,1)

    def test_unapproved_route_never_dispatches(self):
        c=self.build(approved=False)
        self.assertEqual(self.execute(c)["progress"]["state"],"UNAVAILABLE")
        self.assertEqual(self.calls,0)
        self.assertIsNone(self.gateway.store.get("demo","a"))

    def test_revoked_session_cannot_poll_or_execute(self):
        c=self.build();self.execute(c);self.reg.end(self.user)
        with self.assertRaises(PermissionError):c.poll(self.user,self.record,"a")
        with self.assertRaises(PermissionError):self.execute(c,"b")

    def test_wrong_model_revision_rejected_before_reservation(self):
        c=self.build(revision="wrong")
        with self.assertRaises(PermissionError):self.execute(c)
        self.assertEqual(self.calls,0)
        self.assertIsNone(self.gateway.store.get("demo","a"))

    def test_quota_denial_no_dispatch(self):
        c=self.build(limit=Limits(0,0,1))
        self.assertEqual(self.execute(c)["progress"]["state"],"DENIED")
        self.assertEqual(self.calls,0)

    def test_source_binding_and_owner(self):
        c=self.build();self.execute(c)
        blank=ingest_source(self.user,self.record,self.reg,picture(True),"image/png")
        with self.assertRaises(ValueError):self.execute(c,source=blank)
        with self.assertRaises(LookupError):self.execute(c,user=self.other)

    def test_two_residents_retry_only_proven_no_dispatch(self):
        entered=threading.Event();release=threading.Event()
        def blocking(raw,cap):
            self.calls+=1;entered.set()
            if not release.wait(5):raise RuntimeError("test deadline")
            return output()
        c=self.build(blocking)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future=pool.submit(self.execute,c)
            try:
                self.assertTrue(entered.wait(5))
                pending=self.execute(c,"b",user=self.other)
                self.assertEqual(pending["progress"]["state"],"RETRY_PENDING")
                self.assertTrue(pending["progress"]["retry_allowed"])
                self.assertEqual(self.gateway.store.get("demo","b")["state"],"RESERVED")
                self.assertEqual(self.calls,1)
            finally:release.set()
            self.assertEqual(future.result()["progress"]["state"],"COMPLETED")
        done=self.execute(c,"b",user=self.other)
        self.assertEqual(done["progress"]["state"],"COMPLETED")
        self.assertEqual(done["progress"]["pages"],{1:"CACHED"})
        self.assertEqual(self.calls,1)

    def test_partial_multipage_source_cannot_promote(self):
        first=Image.open(io.BytesIO(picture())).convert("RGB")
        second=Image.open(io.BytesIO(picture(True))).convert("RGB")
        buf=io.BytesIO();first.save(buf,format="PDF",save_all=True,append_images=[second])
        source=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"application/pdf")
        c=self.build()
        result=c.execute(self.user,self.record,source,job_id="pdf",idempotency_key="pdf",max_tokens=1024)
        self.assertEqual(result["progress"]["pages"],{1:"COMPLETED",2:"ABSTAINED"})
        self.assertEqual(result["progress"]["state"],"ABSTAINED")
        self.assertIsNone(result["result"]["result"]["evidence"])
        self.assertFalse(result["progress"]["promotion_allowed"])
