"""Synthetic transport tests; no actual handwriting recognition or network."""
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace

from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.ai_gateway import AIGateway, GatewayConfig, Route, Limits, UsageStore, QuotaExceeded
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.source_ingestion import ingest_source
from dsa.vision_adapter import ingest
from dsa.persistent_records import PersistentEncounterStore
from test_source_ingestion import photo, pdf

def response(request):
    return {"tokens":100,"pages":[{"page":p["page"],"sha256":p["sha256"],"state":"COMPLETED",
        "candidates":[{"field":"lab.hemoglobin" if p["page"]==1 else "medication.order",
            "transcription":"9.4 g/dL" if p["page"]==1 else "[unreadable] mg oral",
            "region":"row one","date_as_written":"05/06/2026","uncertainty":"READABLE" if p["page"]==1 else "PARTIAL",
            "bbox":[.1,.2,.3,.4]}]} for p in request["pages"]]}

class MultimodalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg=SessionRegistry()
        self.rec=EncounterRecord("case","hospital",{"res"})
        self.res=self.reg.start("res","hospital",{"resident"})
        self.usage=UsageStore(str(Path(self.tmp.name)/"usage.sqlite"))
        self.calls=[]
        self.route=Route("basic-default","mock","mock-v1",1,1,20,4000,media=("image","pdf"),approved=True)
        self.big=Limits(100,100000,100000)

    def source(self,multipage=False):
        return ingest_source(self.res,self.rec,self.reg,pdf() if multipage else photo(6),
                             "application/pdf" if multipage else "image/jpeg")

    def gateway(self,fn=response,allowed=True,available=True):
        def transport(request):
            self.calls.append(request)
            return fn(request)
        limits=self.big if allowed else Limits(0,0,0)
        cfg=GatewayConfig(routes={"basic-default":self.route},
            institution_limits={("hospital",p):limits for p in ("day","month")},
            user_limits={("hospital","res",p):limits for p in ("day","month")})
        return AIGateway(self.usage,cfg,self.reg,MultimodalAdapter(transport),availability=lambda r:available)

    def run_job(self,g,s,**kw):
        args=dict(job_id="job",idempotency_key="key",source_sha256=s.sha256,pages=len(s.pages),
                  max_tokens=500,media="pdf" if s.media_type=="application/pdf" else "image",source=s)
        args.update(kw)
        return g.extract(self.res,self.rec,**args)

    def test_multi_page_and_verbatim_uncertainty(self):
        s=self.source(True)
        out=self.run_job(self.gateway(),s)
        self.assertEqual(out["state"],"COMPLETED")
        ev=out["result"]["evidence"]
        self.assertEqual([g[0]["page"] for g in ev["anchors"]],[1,2])
        self.assertTrue(all(g[0]["source_sha256"]==s.sha256 for g in ev["anchors"]))
        rows=ev["extraction"]["candidates"]
        self.assertEqual(rows[1]["transcription"],"[unreadable] mg oral")
        self.assertEqual(rows[1]["date_as_written"],"05/06/2026")
        self.assertTrue(all(r["status"]=="UNVERIFIED" for r in rows))
        self.assertFalse(out["result"]["export_allowed"])
        self.assertEqual(len(self.calls),1)
        self.assertEqual(len(self.calls[0]["pages"]),2)
        self.assertNotIn("encounter",self.calls[0])
        review=ingest(ev["extraction"],expected_encounter="case")
        self.assertIn("UNREADABLE_SEGMENT",review["accepted"][1]["notes"])
        store=PersistentEncounterStore(Path(self.tmp.name)/"records.sqlite",self.rec,self.reg)
        self.assertEqual(store.facts(self.res),[])

    def test_orientation_mapping_and_replay(self):
        s=self.source()
        g=self.gateway()
        out=self.run_job(g,s)
        box=out["result"]["evidence"]["anchors"][0][0]["bbox"]
        for a,b in zip(box,[.2,.7,.4,.9]): self.assertAlmostEqual(a,b)
        again=self.run_job(g,s)
        self.assertTrue(again["replay"])
        self.assertEqual(len(self.calls),1)

    def test_abstained_page_blocks_partial_document(self):
        s=self.source(True)
        def abstain(req):
            r=response(req)
            r["pages"][1].update(state="ABSTAINED",candidates=[])
            return r
        out=self.run_job(self.gateway(abstain),s)
        self.assertEqual(out["state"],"ABSTAINED")
        self.assertIsNone(out["result"]["evidence"])

    def test_missing_page_wrong_hash_bad_box_uncertainty_or_extra_key(self):
        s=self.source(True)
        def mutate(req,which):
            r=response(req)
            if which==0:r["pages"].pop()
            if which==1:r["pages"][0]["sha256"]="wrong"
            if which==2:r["pages"][0]["candidates"][0]["bbox"]=[0,0,0,1]
            if which==3:r["pages"][1]["candidates"][0]["uncertainty"]="READABLE"
            if which==4:r["pages"][0]["candidates"][0]["status"]="VERIFIED"
            if which==5:r["tokens"]=501
            if which==6:r["pages"].reverse()
            return r
        for i in range(7):
            with self.subTest(i=i):
                out=self.run_job(self.gateway(lambda req:mutate(req,i)),s,job_id="j"+str(i),idempotency_key="k"+str(i))
                self.assertEqual(out["state"],"UNKNOWN")
                self.assertIsNone(out["result"])

    def test_wrong_scope_digest_or_tampered_derivative_not_dispatched(self):
        s=self.source()
        g=self.gateway()
        for wrong in [replace(s,institution="other"),replace(s,sha256="a"*64),
                      replace(s,pages=(replace(s.pages[0],derivative=b"changed"),))]:
            with self.assertRaises((ValueError,PermissionError)):
                self.run_job(g,wrong)
        self.assertEqual(self.calls,[])

    def test_unavailable_and_quota_denied_do_not_dispatch(self):
        s=self.source()
        out=self.run_job(self.gateway(available=False),s)
        self.assertEqual(out["state"],"UNAVAILABLE")
        with self.assertRaises(QuotaExceeded):
            self.run_job(self.gateway(allowed=False),s)
        self.assertEqual(self.calls,[])

    def test_identity_mismatch_quarantines_intake(self):
        def wrong(req):
            r=response(req)
            r["pages"][0]["candidates"][0].update(field="patient.uhid",transcription="WRONG")
            return r
        out=self.run_job(self.gateway(wrong),self.source())
        review=ingest(out["result"]["evidence"]["extraction"],expected_encounter="case",
                      known_identity={"patient.uhid":"EXPECTED"})
        self.assertEqual(review["document_status"],"QUARANTINED")
        self.assertEqual(review["accepted"],[])
