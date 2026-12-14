import io
import unittest
from PIL import Image
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.unified_review import review_case
from dsa.dual_extraction import build_transcript

class UnifiedReviewTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("resident","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident"});self.n=0
    def pair(self,items):
        self.n+=1;im=Image.new("RGB",(800,1000),"white");im.putpixel((self.n,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        s=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"image/png")
        return s,{"version":2,"extraction":{"source_sha256":s.sha256,"encounter_id":"case",
            "candidates":[{"field":"progress.ocr_line","transcription":t,"region":"line","date_as_written":None,"status":"UNVERIFIED"} for t,b in items]},
            "anchors":[[{"page":1,"source_sha256":s.sha256,"bbox":b}] for t,b in items]}
    def run_case(self,*sources,**kw):
        return review_case(self.user,self.record,self.reg,list(sources),department="obg",**kw)
    def test_same_snapshot_all_modules(self):
        a=self.pair([("OBG INITIAL ASSESSMENT SHEET",[.1,.05,.8,.1]),("FHR: 140",[.1,.2,.5,.25]),("NAD",[.1,.3,.5,.35])])
        out=self.run_case(a)
        self.assertEqual(out["status"],"REVIEW_REQUIRED")
        self.assertEqual(out["transcript"],build_transcript(self.user,self.record,self.reg,[a]))
        for key in ("form_review","shorthand_review","specialty_review"):
            self.assertEqual(out[key]["transcript_digest"],out["transcript"]["digest"])
        self.assertEqual(out["specialty_review"]["groups"]["fetal_assessment"][0]["value_as_written"],"140")
        self.assertIn("SHORTHAND_REVIEW",{t["kind"] for t in out["review_tasks"]})
        for k in ("clinical_completeness_verified","promotion_allowed","final_export_allowed"):self.assertFalse(out[k])
    def test_quarantine_suppresses_interpretive_views(self):
        a=self.pair([("UHID FICTION-A",[.1,.05,.8,.1]),("FHR: 140",[.1,.2,.5,.25])])
        b=self.pair([("UHID FICTION-B",[.1,.05,.8,.1]),("FHR: 150",[.1,.2,.5,.25])])
        out=self.run_case(a,b)
        self.assertEqual(out["status"],"QUARANTINED")
        for k in ("form_review","dual_proposals","completeness_review","shorthand_review","specialty_review"):self.assertIsNone(out[k])
        self.assertEqual(out["tables"],[])
        self.assertEqual(len(out["transcript"]["rows"]),4)
    def test_discrepancy_and_missing_source_tasks(self):
        a=self.pair([("Bilateral tubectomy NOT done",[.1,.2,.8,.25])])
        b=self.pair([("Bilateral tubectomy done",[.1,.2,.8,.25])])
        c=self.pair([("POD: 2",[.1,.2,.8,.25])])
        out=self.run_case(a,b,(c[0],None))
        kinds={t["kind"] for t in out["review_tasks"]}
        self.assertTrue({"PROCEDURE_DISCREPANCY","SOURCE_PAGE_REVIEW"}<=kinds)
    def test_table_missing_cell_and_boundary_crossing(self):
        a=self.pair([("3/6",[.52,.12,.63,.18]),("Hb",[.12,.22,.23,.28]),("8.7 9.2",[.55,.22,.85,.28])])
        spec=dict(source_sha256=a[0].sha256,page=1,derivative_sha256=a[0].pages[0].derivative_sha256,
            panel="CBC",x_edges=[.1,.3,.5,.7,.9],y_edges=[.1,.2,.3],attest_grid=True)
        out=self.run_case(a,tables=[spec]);self.assertEqual(len(out["tables"]),1)
        kinds={t["kind"] for t in out["review_tasks"]}
        self.assertTrue({"TABLE_CELL_REVIEW","TABLE_UNASSIGNED_TEXT"}<=kinds)
        with self.assertRaises(ValueError):self.run_case(a,tables=[spec,spec])
        with self.assertRaises(ValueError):self.run_case(a,tables=[dict(spec,facts=[])])
    def test_department_mismatch_task(self):
        a=self.pair([("GENERAL MEDICINE CASE SHEET",[.1,.05,.8,.1]),("BP: 110/70",[.1,.2,.5,.25])])
        out=self.run_case(a)
        self.assertIn("DEPARTMENT_MISMATCH",{t["kind"] for t in out["review_tasks"]})
    def test_revoked_access(self):
        a=self.pair([("FHR: 140",[.1,.2,.5,.25])]);self.reg.end(self.user)
        with self.assertRaises(PermissionError):self.run_case(a)
