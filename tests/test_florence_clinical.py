import io
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from PIL import Image,ImageDraw
from dsa.florence_clinical import (FlorenceTransport,MODEL_ID,MODEL_REVISION,OCR_FIELD,
    clinical_flags,prepare_pixels,supported_region)
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.numeric_integrity import AMBIGUOUS
from dsa.source_ingestion import ingest_source
from dsa.persistent_records import PersistentEncounterStore
from dsa.evidence_ledger import Fact

def picture(blank=False,size=(1000,800)):
    im=Image.new("RGB",size,"white")
    if not blank:
        d=ImageDraw.Draw(im)
        for x in range(110,380,20):d.rectangle((x,180,x+9,260),fill="black")
    out=io.BytesIO();im.save(out,format="PNG");return out.getvalue()

BOX=[.1,.2,.4,.35]
def output(text="HB 8. 4 G/DL",box=None):
    return ([{"text":text,"bbox":BOX if box is None else box}],"raw",False,30)

class FlorenceClinicalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.reg=SessionRegistry()
        self.record=EncounterRecord("case","hospital",{"res"})
        self.res=self.reg.start("res","hospital",{"resident"})
        self.store=PersistentEncounterStore(self.path/"records.sqlite",self.record,self.reg)
        self.calls=[]

    def source(self,blank=False):
        return ingest_source(self.res,self.record,self.reg,picture(blank),"image/png")

    def job(self,source,answer=None,approved=True,max_tokens=512):
        def recognize(raw,cap):
            self.calls.append((raw,cap))
            return output() if answer is None else answer
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=approved)
        limits=Limits(100,100000,1)
        cfg=GatewayConfig(routes={"local":route},
            institution_limits={("hospital",p):limits for p in ("day","month")},
            user_limits={("hospital","res",p):limits for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(self.path/"usage.sqlite")),cfg,self.reg,
            MultimodalAdapter(FlorenceTransport(recognize)),availability=lambda r:True)
        return gateway.extract(self.res,self.record,job_id="job",idempotency_key="key",
            source_sha256=source.sha256,pages=1,max_tokens=max_tokens,source=source,route="local")

    def promote(self,s,e,**kw):
        options=dict(expected_head=self.store.head(self.res),
            expected_review_digest=self.store.review_prepared_source(self.res,s,e)["review_digest"],
            confirmed_pages=[1],attest_read_source=True,fact_id="hb",field="lab.hemoglobin",
            value={"value":8.4,"unit":"g/dL"},clinical_date=None,assertion="present")
        options.update(kw)
        return self.store.promote_reviewed_source(self.res,s,e,0,**options)

    def test_blank_never_dispatched_to_model(self):
        out=self.job(self.source(True))
        self.assertEqual(out["state"],"ABSTAINED")
        self.assertEqual(self.calls,[])
        self.assertIsNone(out["result"]["evidence"])

    def test_unsupported_region_abstains(self):
        out=self.job(self.source(),output("CALIFORNIA",[.6,.6,.9,.9]))
        self.assertEqual(out["state"],"ABSTAINED")
        self.assertIsNone(out["result"]["evidence"])

    def test_resize_preserves_full_frame_and_blank(self):
        raw=picture(size=(2400,2400))
        data,original=prepare_pixels(raw)
        self.assertEqual(original.size,(2400,2400))
        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual(im.width,im.height)
            self.assertLessEqual(im.width*im.height,2_000_000)
        self.assertIsNone(prepare_pixels(picture(True))[0])

    def test_flags_are_not_automatic_corrections(self):
        self.assertIn("AMBIGUOUS_DECIMAL",clinical_flags("DOSE 0. 5 MG"))
        self.assertIn("UNIT_DOSE_REVIEW",clinical_flags("DOSE 0. 5 MG"))
        self.assertIn("NEGATION_REVIEW",clinical_flags("NO FEVER"))
        self.assertIn("DATE_REVIEW",clinical_flags("DATE 05/06/2026"))
        self.assertIn("IDENTITY_REVIEW",clinical_flags("UHID DEMO-731"))

    def test_review_explicit_numeric_attestation_and_restart(self):
        s=self.source();out=self.job(s)
        self.assertEqual(out["state"],"COMPLETED")
        e=out["result"]["evidence"]
        self.assertEqual(e["extraction"]["candidates"][0]["transcription"],"HB 8. 4 G/DL")
        self.assertEqual(out["result"]["tokens"],30)
        self.assertFalse(out["result"]["export_allowed"])
        self.assertEqual(self.store.facts(self.res),[])
        report=self.store.review_prepared_source(self.res,s,e)
        self.assertIn("AMBIGUOUS_DECIMAL",report["candidates"][0]["notes"])
        with self.assertRaises(ValueError):self.promote(s,e)
        with self.assertRaisesRegex(ValueError,"EXPLICIT_NUMERIC_READBACK_REQUIRED"):self.promote(s,e,attest_ocr_values=True)
        with self.assertRaisesRegex(ValueError,"READBACK_VALUE_MISMATCH"):self.promote(s,e,attest_ocr_values=True,ocr_numeric_readback="84 g/dL")
        f=self.promote(s,e,attest_ocr_values=True,ocr_numeric_readback="8.4 g/dL")
        self.assertEqual(f.verbatim,"HB 8. 4 G/DL")
        self.store=PersistentEncounterStore(self.path/"records.sqlite",self.record,self.reg)
        self.assertEqual(self.store.facts(self.res)[0].value,{"value":8.4,"unit":"g/dL"})
        with self.assertRaises(PermissionError):self.promote(s,e,attest_ocr_values=True,fact_id="duplicate")

    def test_wrong_labeled_identity_quarantined(self):
        self.store.add_fact(self.res,Fact("id","case","patient.uhid","DEMO-731","fixture",1,"header",None))
        s=self.source();e=self.job(s,output("UHID DEMO-732"))["result"]["evidence"]
        self.assertEqual(self.store.review_prepared_source(self.res,s,e)["document_status"],"QUARANTINED")
        with self.assertRaises(PermissionError):self.promote(s,e,attest_ocr_values=True)

    def test_unapproved_route_no_inference(self):
        self.assertEqual(self.job(self.source(),approved=False)["state"],"UNAVAILABLE")
        self.assertEqual(self.calls,[])

    def test_truncation_abstains(self):
        out=self.job(self.source(),([{"text":"HB","bbox":BOX}],"raw",True,30))
        self.assertEqual(out["state"],"ABSTAINED")

    def test_excess_tokens_fail_closed(self):
        self.assertEqual(self.job(self.source(),max_tokens=10)["state"],"UNKNOWN")

    def test_wrong_source_rejected_before_inference(self):
        with self.assertRaises(PermissionError):self.job(replace(self.source(),institution="other"))
        self.assertEqual(self.calls,[])

    def test_legacy_promotion_cannot_bypass_ocr_review(self):
        s=self.source();e=self.job(s)["result"]["evidence"]
        with self.assertRaisesRegex(PermissionError,"PREPARED_SOURCE_OCR_REVIEW_REQUIRED"):
            self.store.promote_candidate_evidence(self.res,e,0,page_count=1,fact_id="legacy",field="lab.hemoglobin",value={"value":84,"unit":"g/dL"},clinical_date=None,assertion="present",reviewer_read_source=True)
