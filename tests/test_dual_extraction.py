import copy
import unittest
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.dual_extraction import build_transcript,extract_case,validate_and_repair
from test_florence_clinical import picture
from PIL import Image
import io

class DualExtractionTests(unittest.TestCase):
    def setUp(self):
        self.registry=SessionRegistry()
        self.user=self.registry.start("resident","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident"})
        self.counter=0

    def source(self,texts):
        self.counter+=1
        im=Image.open(io.BytesIO(picture())).convert("RGB")
        im.putpixel((self.counter,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        source=ingest_source(self.user,self.record,self.registry,buf.getvalue(),"image/png")
        ext={"source_sha256":source.sha256,"encounter_id":"case","candidates":[]}
        anchors=[]
        for i,text in enumerate(texts):
            ext["candidates"].append({"field":"progress.ocr_line","transcription":text,
                "region":"line","date_as_written":None,"status":"UNVERIFIED"})
            anchors.append([{"page":1,"source_sha256":source.sha256,"bbox":[.1,.05+i*.08,.9,.10+i*.08]}])
        return source,{"version":2,"extraction":ext,"anchors":anchors}

    def run_case(self,*sources):
        return extract_case(self.user,self.record,self.registry,list(sources))

    def test_parallel_extraction_and_repeated_labs(self):
        pair=self.source(["UHID DEMO-01","DATE 05/06/2026","HB 8.4 G/DL","HB 9.4 G/DL","DOSE HELD","NO FEVER"])
        out=self.run_case(pair);rows=out["transcript"]["rows"];labs=out["proposals"]["labs"]
        self.assertEqual(len(rows),6);self.assertEqual(len(labs),2)
        self.assertEqual([x["number_as_written"] for x in labs],["8.4","9.4"])
        self.assertEqual([x["unit_as_written"] for x in labs],["G/DL","G/DL"])
        self.assertEqual(out["review"]["date_test_review_grid"]["05/06/2026"]["hemoglobin"],[x["row_id"] for x in labs])
        self.assertEqual(rows[2]["anchors"],pair[1]["anchors"][2])
        self.assertIn("diagnosis",out["review"]["missing_candidate_sections"])
        self.assertFalse(out["review"]["clinical_completeness_verified"])
        self.assertFalse(out["promotion_allowed"]);self.assertFalse(out["final_export_allowed"])

    def test_ambiguous_numbers_never_corrected(self):
        p=self.source(["HB 8. 4 G/DL","K 3.8 MMOL/L"])
        out=self.run_case(p);lab=out["proposals"]["labs"][0]
        self.assertEqual(lab["value_as_written"],"8. 4 G/DL")
        self.assertIsNone(lab["number_as_written"])
        self.assertIn(lab["row_id"],out["review"]["unparsed_numeric_rows"])
        self.assertEqual(len(out["review"]["undated_lab_rows"]),2)

    def test_multiple_dates_never_assign_date(self):
        out=self.run_case(self.source(["DATE 05/06/2026","DATE 06/06/2026","HB 8.4 G/DL"]))
        self.assertIsNone(out["proposals"]["labs"][0]["page_date_hint"])
        self.assertEqual(out["review"]["date_test_review_grid"],{})

    def test_missing_document_reported(self):
        a=self.source(["NO FEVER"]);b=self.source(["HB 8.4 G/DL"])
        out=self.run_case(a,(b[0],None))
        self.assertEqual(out["review"]["missing_or_quarantined_pages"],[{"source_sha256":b[0].sha256,"page":1}])
        self.assertEqual(len(out["transcript"]["rows"]),1)

    def test_cross_source_wrong_identity(self):
        a=self.source(["UHID DEMO-01","HB 8.4 G/DL"])
        b=self.source(["UHID DEMO-02","HB 9.4 G/DL"])
        out=self.run_case(a,b)
        self.assertIn("CROSS_SOURCE_IDENTITY_CONFLICT",out["review"]["quarantine_reasons"])
        self.assertEqual(out["review"]["status"],"QUARANTINED")
        self.assertFalse(out["promotion_allowed"])

    def test_structural_repair_but_not_content_repair(self):
        out=self.run_case(self.source(["HB 8.4 G/DL","HB 9.4 G/DL","NO FEVER"]))
        p=copy.deepcopy(out["proposals"]);p["labs"]={"rows":list(reversed(p["labs"]))}
        fixed,repairs=validate_and_repair(out["transcript"],p)
        self.assertEqual(fixed,out["proposals"]);self.assertEqual(len(repairs),2)
        for change in ("value","missing","extra","duplicate"):
            p=copy.deepcopy(out["proposals"])
            if change=="value":p["labs"][0]["value_as_written"]="84 G/DL"
            elif change=="missing":p["labs"].pop()
            elif change=="extra":p["labs"][0]["row_id"]="invented"
            else:p["labs"].append(p["labs"][0])
            with self.subTest(change=change),self.assertRaises(ValueError):
                validate_and_repair(out["transcript"],p)

    def test_duplicate_source_refused(self):
        p=self.source(["NO FEVER"])
        with self.assertRaisesRegex(ValueError,"DUPLICATE_SOURCE"):self.run_case(p,p)

    def test_mismatched_evidence_source_refused(self):
        a=self.source(["NO FEVER"]);b=self.source(["HB 8.4 G/DL"])
        with self.assertRaises(PermissionError):self.run_case((a[0],b[1]))

    def test_revoked_session_refused(self):
        p=self.source(["NO FEVER"]);self.registry.end(self.user)
        with self.assertRaises(PermissionError):self.run_case(p)

    def test_unreadable_row_not_extracted(self):
        out=self.run_case(self.source(["HB [unreadable]","NO FEVER"]))
        self.assertEqual(out["proposals"]["labs"],[])
        self.assertEqual(out["review"]["excluded_rows"],[out["transcript"]["rows"][0]["id"]])
