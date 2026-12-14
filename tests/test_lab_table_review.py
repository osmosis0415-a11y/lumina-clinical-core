import io
import unittest
from PIL import Image
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.source_ingestion import ingest_source
from dsa.lab_table_review import review_table

class LabTableReviewTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("resident","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident"});self.counter=0
        self.x=[.1,.3,.5,.7,.9];self.y=[.1,.2,.3,.4]
    def pair(self,entries):
        self.counter+=1;im=Image.new("RGB",(800,1000),"white");im.putpixel((self.counter,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        s=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"image/png")
        rows=[];anchors=[]
        for text,box in entries:
            rows.append({"field":"progress.ocr_line","transcription":text,"region":"cell","date_as_written":None,"status":"UNVERIFIED"})
            anchors.append([{"page":1,"source_sha256":s.sha256,"bbox":box}])
        return s,{"version":2,"extraction":{"source_sha256":s.sha256,"encounter_id":"case","candidates":rows},"anchors":anchors}
    def example(self):
        return self.pair([("1/6",[.52,.12,.63,.18]),("1/6",[.72,.12,.83,.18]),
            ("Hb",[.12,.22,.23,.28]),("12-15 g/dL",[.32,.22,.43,.28]),
            ("8.7",[.52,.22,.63,.28]),("9.2",[.72,.22,.83,.28]),
            ("K",[.12,.32,.23,.38]),("4.1",[.72,.32,.83,.38])])
    def review(self,p,**kw):
        args=dict(source_sha256=p[0].sha256,page=1,derivative_sha256=p[0].pages[0].derivative_sha256,
            panel="CBC",x_edges=self.x,y_edges=self.y,attest_grid=True)
        args.update(kw);sources=args.pop("sources",[p])
        return review_table(self.user,self.record,self.reg,sources,**args)
    def test_grid_keeps_dates_ranges_and_missing_cells_separate(self):
        out=self.review(self.example())
        self.assertEqual([c["date"]["text_as_written"] for c in out["columns"]],["1/6","1/6"])
        self.assertEqual(out["rows"][0]["reference_range"]["text_as_written"],"12-15 g/dL")
        self.assertEqual([v["number_as_written"] for v in out["rows"][0]["values"]],["8.7","9.2"])
        self.assertEqual(out["rows"][1]["values"][0]["state"],"NO_RECOGNIZED_TEXT")
        self.assertIsNone(out["rows"][1]["values"][0]["number_as_written"])
        self.assertFalse(out["rows"][0]["values"][0]["unit_verified"])
        self.assertFalse(out["promotion_allowed"]);self.assertFalse(out["final_export_allowed"])
    def test_occlusion_overrides_recognition(self):
        out=self.review(self.example(),occlusions=[[.51,.21,.69,.29]])
        cell=out["rows"][0]["values"][0]
        self.assertEqual(cell["state"],"OCCLUDED_REVIEW");self.assertIsNone(cell["number_as_written"])
        self.assertEqual(len(cell["row_ids"]),1)
    def test_cross_boundary_never_split(self):
        p=self.pair([("8.7 9.2",[.55,.22,.85,.28])])
        out=self.review(p);self.assertEqual(len(out["unassigned"]),1)
        self.assertTrue(all(v["number_as_written"] is None for v in out["rows"][0]["values"]))
    def test_multiple_candidates_and_ambiguous_decimal(self):
        p=self.pair([("8.7",[.52,.22,.57,.25]),("9.2",[.59,.25,.65,.28]),("4. 1",[.72,.22,.83,.28])])
        values=self.review(p)["rows"][0]["values"]
        self.assertEqual(values[0]["state"],"MULTIPLE_CANDIDATES_REVIEW")
        self.assertIsNone(values[0]["number_as_written"]);self.assertIsNone(values[1]["number_as_written"])
    def test_abg_time_row_and_qualitative_values(self):
        p=self.pair([("2/6",[.35,.12,.45,.18]),("06:30",[.35,.22,.45,.28]),
            ("Mode",[.12,.32,.23,.38]),("SIMV",[.35,.32,.45,.38])])
        out=self.review(p,panel="ABG",has_reference_range=False,has_time_row=True,x_edges=[.1,.3,.5,.7])
        self.assertEqual(out["columns"][0]["time"]["text_as_written"],"06:30")
        self.assertEqual(out["rows"][0]["values"][0]["text_as_written"],"SIMV")
        self.assertIsNone(out["rows"][0]["values"][0]["number_as_written"])
    def test_bad_grid_and_derivative_refused(self):
        p=self.example()
        for args in ({"x_edges":[.1,.3,.2,.9]},{"derivative_sha256":"0"*64},{"y_edges":[.1,.10001,.4]}):
            with self.subTest(args=args),self.assertRaises(ValueError):self.review(p,**args)
        with self.assertRaises(PermissionError):self.review(p,attest_grid=False)
    def test_cross_patient_quarantine(self):
        a=self.pair([("UHID FICTION-X",[.12,.02,.4,.06]),("Hb",[.12,.22,.23,.28])])
        b=self.pair([("UHID FICTION-Y",[.12,.02,.4,.06])])
        out=self.review(a,sources=[a,b]);self.assertEqual(out["status"],"QUARANTINED_OR_MISSING")
        self.assertEqual(out["rows"],[])
    def test_missing_result_stays_missing(self):
        p=self.example();out=self.review((p[0],None))
        self.assertEqual(out["status"],"QUARANTINED_OR_MISSING")
        self.assertEqual(out["rows"],[])
    def test_revoked_access(self):
        p=self.example();self.reg.end(self.user)
        with self.assertRaises(PermissionError):self.review(p)
