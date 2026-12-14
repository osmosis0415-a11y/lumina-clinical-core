import unittest
from dsa.form_layout import analyze_forms
from dsa.dual_extraction import build_transcript
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.source_ingestion import ingest_source
from PIL import Image
import io

class FormLayoutTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("reviewer","demo",{"resident"})
        self.record=EncounterRecord("fictional","demo",{"reviewer"});self.counter=0
    def pair(self,rows):
        self.counter+=1
        im=Image.new("RGB",(800,1000),"white");im.putpixel((self.counter,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        source=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"image/png")
        e={"version":2,"extraction":{"source_sha256":source.sha256,"encounter_id":"fictional",
            "candidates":[{"field":"progress.ocr_line","transcription":text,"region":"line","date_as_written":None,"status":"UNVERIFIED"} for text,_ in rows]},
            "anchors":[[{"source_sha256":source.sha256,"page":1,"bbox":box}] for _,box in rows]}
        return source,e
    def run_forms(self,*pairs):
        return analyze_forms(self.user,self.record,self.reg,list(pairs))
    def test_form_classification(self):
        for header,kind in (("ADMISSION RECORD [IP]","ADMISSION_RECORD"),("OBG INITIAL ASSESSMENT SHEET","OBG_ASSESSMENT"),("GENERAL MEDICINE CASE SHEET","MEDICINE_CASE_SHEET"),("OPERATION REPORT","OPERATION_REPORT"),("PATIENT PROGRESS RECORD","PROGRESS_RECORD")):
            with self.subTest(kind=kind):
                p=self.pair([(header,[.2,.1,.8,.15])]);out=self.run_forms(p)
                self.assertEqual(out["pages"][0]["form_hint"],kind)
                self.assertFalse(out["pages"][0]["identity_confirmed"])
                self.assertFalse(out["promotion_allowed"])
    def test_ambiguous_header_does_not_choose(self):
        p=self.pair([("OPERATION REPORT",[.1,.1,.6,.15]),("ADMISSION RECORD",[.1,.2,.6,.25])])
        self.assertEqual(self.run_forms(p)["pages"][0]["form_hint"],"UNKNOWN_OR_AMBIGUOUS")
    def test_column_and_crossing_row(self):
        p=self.pair([("PATIENT PROGRESS RECORD",[.2,.05,.8,.09]),("PROGRESS NOTES",[.2,.2,.4,.23]),("PLAN OF CARE",[.65,.2,.85,.23]),("Synthetic observation",[.2,.3,.4,.33]),("Review required",[.65,.3,.85,.33]),("Crossing text",[.4,.4,.7,.43])])
        out=self.run_forms(p)["pages"][0];rows=out["row_locations"]
        self.assertEqual(rows[3]["section_hint"],"progress")
        self.assertEqual(rows[4]["section_hint"],"plan")
        self.assertEqual(rows[5]["column_hint"],"CROSSES_BOUNDARY")
        self.assertIsNone(rows[5]["section_hint"])
    def test_procedure_discrepancy_not_resolved(self):
        a=self.pair([("OPERATION REPORT",[.2,.1,.8,.15]),("B/L tubectomy NOT done",[.1,.4,.8,.45])])
        b=self.pair([("PATIENT PROGRESS RECORD",[.2,.1,.8,.15]),("Bilateral tubectomy done",[.1,.4,.8,.45])])
        out=self.run_forms(a,b)
        self.assertEqual(len(out["discrepancies"]),1)
        self.assertEqual({x["status_hint"] for x in out["procedure_statement_hints"]},{"DONE","NOT_DONE"})
        self.assertFalse(out["final_export_allowed"])
    def test_no_procedure_inference_from_intent(self):
        p=self.pair([("Bilateral tubectomy planned",[.1,.4,.8,.45])])
        self.assertFalse(self.run_forms(p)["procedure_statement_hints"])
    def test_missing_page_not_inferred(self):
        a=self.pair([("OPERATION REPORT",[.2,.1,.8,.15])]);b=self.pair([("PROGRESS NOTES",[.2,.1,.8,.15])])
        out=self.run_forms(a,(b[0],None))
        self.assertEqual(out["pages"][1]["form_hint"],"UNAVAILABLE_OR_QUARANTINED")
        self.assertEqual(out["pages"][1]["row_locations"],[])
    def test_conflicting_patient_labels_remain_quarantined(self):
        a=self.pair([("UHID FICTION-X",[.1,.1,.5,.15])])
        b=self.pair([("UHID FICTION-Y",[.1,.1,.5,.15])])
        out=self.run_forms(a,b)
        self.assertEqual(out["status"],"QUARANTINED")
        self.assertIn("CROSS_SOURCE_IDENTITY_CONFLICT",out["quarantine_reasons"])
    def test_transcript_anchors_unchanged(self):
        p=self.pair([("OPERATION REPORT",[.2,.1,.8,.15]),("FINDINGS",[.1,.4,.3,.45])])
        before=build_transcript(self.user,self.record,self.reg,[p])
        out=self.run_forms(p)
        after=build_transcript(self.user,self.record,self.reg,[p])
        self.assertEqual(before,after)
        self.assertEqual(out["transcript_digest"],before["digest"])
    def test_revoked_session_refused(self):
        p=self.pair([("OPERATION REPORT",[.2,.1,.8,.15])]);self.reg.end(self.user)
        with self.assertRaises(PermissionError):self.run_forms(p)
