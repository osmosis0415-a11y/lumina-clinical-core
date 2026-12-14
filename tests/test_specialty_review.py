import io
import unittest
from PIL import Image
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.specialty_review import review_specialty
from dsa.dual_extraction import build_transcript

class SpecialtyReviewTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("resident","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident"});self.counter=0
    def pair(self,texts):
        self.counter+=1
        im=Image.new("RGB",(800,1000),"white");im.putpixel((self.counter,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        source=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"image/png")
        return source,{"version":2,"extraction":{"source_sha256":source.sha256,"encounter_id":"case",
            "candidates":[{"field":"progress.ocr_line","transcription":t,"region":"line","date_as_written":None,"status":"UNVERIFIED"} for t in texts]},
            "anchors":[[{"source_sha256":source.sha256,"page":1,"bbox":[.1,.05+i*.08,.9,.10+i*.08]}] for i in range(len(texts))]}
    def review(self,*sources,department="obg"):
        return review_specialty(self.user,self.record,self.reg,list(sources),department=department)
    def test_obg_explicit_fields_and_dates_preserved(self):
        p=self.pair(["OBG INITIAL ASSESSMENT SHEET","LMP: 3/6","EDD: 4/3","FHR: 140","POD: 2"])
        result=self.review(p);g=result["groups"]
        self.assertEqual(g["menstrual_history"][0]["value_as_written"],"3/6")
        self.assertEqual(g["pregnancy_dating"][0]["value_as_written"],"4/3")
        self.assertEqual(g["fetal_assessment"][0]["value_as_written"],"140")
        self.assertEqual(g["postoperative_course"][0]["value_as_written"],"2")
        self.assertFalse(result["clinical_completeness_verified"])
        self.assertFalse(result["promotion_allowed"])
    def test_medicine_preserves_negation_and_values(self):
        p=self.pair(["GENERAL MEDICINE CASE SHEET","BP: 110/70","DIAGNOSIS: Not confirmed","PROGRESS NOTES: No fever"])
        out=self.review(p,department="general_medicine")
        self.assertEqual(out["groups"]["vitals"][0]["value_as_written"],"110/70")
        self.assertEqual(out["groups"]["diagnosis_documented"][0]["value_as_written"],"Not confirmed")
        self.assertEqual(out["groups"]["progress"][0]["value_as_written"],"No fever")
        self.assertNotIn("obstetric_history",out["groups"])
    def test_empty_headings_are_not_findings(self):
        p=self.pair(["OBG INITIAL ASSESSMENT SHEET","PROVISIONAL DIAGNOSIS","FHR:","EDD: NOT DOCUMENTED"])
        out=self.review(p)
        self.assertEqual(out["groups"]["diagnosis_documented"],[])
        self.assertEqual(out["groups"]["fetal_assessment"],[])
        self.assertEqual(out["groups"]["pregnancy_dating"],[])
        self.assertEqual(len(out["explicit_missing_statements"]),1)
    def test_incompatible_form_needs_review(self):
        p=self.pair(["GENERAL MEDICINE CASE SHEET","BP: 110/70"])
        out=self.review(p)
        self.assertEqual(len(out["department_mismatch_pages"]),1)
        self.assertEqual(out["groups"]["vitals"],[])
    def test_procedure_discrepancy_is_retained(self):
        p=self.pair(["OPERATION REPORT","Bilateral tubectomy NOT done"])
        q=self.pair(["PATIENT PROGRESS RECORD","Bilateral tubectomy done"])
        out=self.review(p,q)
        self.assertEqual(len(out["procedure_discrepancies"]),1)
        self.assertFalse(out["final_export_allowed"])
    def test_cross_patient_quarantine(self):
        a=self.pair(["UHID FICTION-X","BP: 110/70"])
        b=self.pair(["UHID FICTION-Y","BP: 100/60"])
        out=self.review(a,b)
        self.assertEqual(out["status"],"QUARANTINED")
        self.assertFalse(any(out["groups"].values()))
    def test_duplicate_observations_not_collapsed(self):
        p=self.pair(["FHR: 140","FHR: 150"])
        out=self.review(p)
        self.assertEqual([r["value_as_written"] for r in out["groups"]["fetal_assessment"]],["140","150"])
    def test_anchors_and_transcript_unchanged(self):
        p=self.pair(["LMP: 3/6"])
        before=build_transcript(self.user,self.record,self.reg,[p])
        out=self.review(p)
        self.assertEqual(out["transcript_digest"],before["digest"])
        self.assertEqual(before,build_transcript(self.user,self.record,self.reg,[p]))
        self.assertEqual(out["groups"]["menstrual_history"][0]["row_id"],before["rows"][0]["id"])
    def test_invalid_department_and_revoked_session(self):
        p=self.pair(["BP: 110/70"])
        with self.assertRaises(ValueError):self.review(p,department="unknown")
        self.reg.end(self.user)
        with self.assertRaises(PermissionError):self.review(p)
