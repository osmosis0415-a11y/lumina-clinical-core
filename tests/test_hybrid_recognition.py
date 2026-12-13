import unittest
from dataclasses import replace
from unittest.mock import patch
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.source_ingestion import ingest_source
from dsa.hybrid_recognition import plan_recognition,preview_local_page,_printed_lines
from test_source_ingestion import photo,pdf

HEADER="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"

def sample_tsv():
    return HEADER+"5\t1\t1\t1\t1\t1\t10\t20\t30\t20\t90\tHb\n5\t1\t1\t1\t1\t2\t50\t20\t40\t20\t80\t9.4\n"

class HybridTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry()
        self.rec=EncounterRecord("case","hospital",{"res"})
        self.res=self.reg.start("res","hospital",{"resident"})

    def source(self, multi=False):
        return ingest_source(self.res,self.rec,self.reg,pdf() if multi else photo(6),
                             "application/pdf" if multi else "image/jpeg")

    def plan(self,s,kinds):
        return plan_recognition(self.res,self.rec,self.reg,s,kinds)

    def preview(self,s,**kw):
        return preview_local_page(self.res,self.rec,self.reg,s,**kw)

    def test_mixed_page_routing_and_no_auto_dispatch(self):
        s=self.source(True)
        plan=self.plan(s,{1:"NATIVE_PDF",2:"HANDWRITTEN"})
        self.assertEqual([x["route"] for x in plan["pages"]],["PDF_TEXT_PREVIEW","MULTIMODAL_REVIEW"])
        self.assertEqual(plan["pages"][1]["state"],"MODEL_UNAPPROVED")
        self.assertFalse(plan["automatic_dispatch"])
        self.assertFalse(plan["automatic_fallback"])

    def test_unknown_mixed_and_incomplete_labels(self):
        s=self.source(True)
        p=self.plan(s,{1:"UNKNOWN",2:"MIXED"})
        self.assertEqual(p["pages"][0]["state"],"REVIEW_REQUIRED")
        self.assertEqual(p["pages"][1]["state"],"MODEL_UNAPPROVED")
        for kinds in ({1:"PRINTED"},{True:"PRINTED",2:"PRINTED"},{1:"PRINTED",2:"fake"}):
            with self.assertRaises(ValueError):self.plan(s,kinds)

    def test_native_pdf_preview_actual_scanned_pdf_no_text(self):
        s=self.source(True)
        p=self.preview(s,page=1,kind="NATIVE_PDF",attest_quality_review=True)
        self.assertEqual(p["text"],"")
        self.assertEqual(p["reason"],"NO_NATIVE_TEXT")
        self.assertFalse(p["promotion_allowed"])
        self.assertEqual(p["lines"],[])

    def test_printed_preview_source_anchor_and_no_promotion(self):
        s=self.source()
        with patch("dsa.hybrid_recognition._capture",return_value=sample_tsv()) as call:
            p=self.preview(s,page=1,kind="PRINTED",attest_quality_review=True)
        self.assertIn("tesseract",call.call_args.args[0])
        self.assertEqual(p["lines"][0]["transcription"],"Hb 9.4")
        self.assertEqual(p["lines"][0]["anchor"]["source_sha256"],s.sha256)
        self.assertEqual(p["lines"][0]["min_word_confidence"],80)
        self.assertFalse(p["promotion_allowed"])
        self.assertFalse(p["final_export_allowed"])

    def test_quality_and_no_automatic_fallback(self):
        s=self.source()
        s=replace(s,pages=(replace(s.pages[0],warnings=("DARK_IMAGE",)),))
        self.assertEqual(self.plan(s,{1:"PRINTED"})["pages"][0]["state"],"QUALITY_REVIEW_REQUIRED")
        with patch("dsa.hybrid_recognition._capture") as call:
            with self.assertRaises(ValueError):self.preview(s,page=1,kind="PRINTED")
            with self.assertRaises(ValueError):self.preview(s,page=1,kind="HANDWRITTEN",attest_quality_review=True)
            call.assert_not_called()

    def test_wrong_scope_and_media(self):
        s=self.source()
        with self.assertRaises(PermissionError):self.plan(replace(s,institution="foreign"),{1:"PRINTED"})
        with self.assertRaises(ValueError):self.plan(s,{1:"NATIVE_PDF"})

    def test_invalid_ocr_geometry_and_output(self):
        p=self.source().pages[0]
        for raw in ("bad",sample_tsv().replace("\t10\t20\t30","\t-10\t20\t30"),sample_tsv().replace("\t90\tHb","\tnan\tHb")):
            with self.assertRaises(ValueError):_printed_lines(raw,p)
        self.assertEqual(_printed_lines(HEADER,p),[])
