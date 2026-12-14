import copy
import io
import unittest
from PIL import Image,ImageDraw
from dsa.targeted_reread import priority,crop_region,map_box,reread

class RereadTests(unittest.TestCase):
    def setUp(self):
        im=Image.new("RGB",(1000,800),"white")
        d=ImageDraw.Draw(im);d.rectangle((100,160,400,280),fill="black")
        b=io.BytesIO();im.save(b,format="PNG");self.raw=b.getvalue()
        self.row={"text":"HB 8. 4 G/DL","bbox":[.1,.2,.4,.35]}
    def test_priority_does_not_use_reference(self):
        self.assertEqual(priority("HB 8. 4 G/DL"),0)
        self.assertEqual(priority("DATE 01/06/2020"),1)
        self.assertEqual(priority("K 4.2 MMOL/L"),2)
        self.assertIsNone(priority("NO FEVER"))
    def test_mapping_round_trip(self):
        raw,region=crop_region(self.raw,self.row["bbox"])
        with Image.open(io.BytesIO(raw)) as im:self.assertGreater(im.width,300)
        l,t,r,b=region;a,c,x,y=self.row["bbox"]
        local=[(a-l)/(r-l),(c-t)/(b-t),(x-l)/(r-l),(y-t)/(b-t)]
        for v,w in zip(map_box(local,region),self.row["bbox"]):self.assertAlmostEqual(v,w)
    def test_disagreement_never_replaces_baseline(self):
        baseline=[copy.deepcopy(self.row)]
        def model(raw,cap):return [{"text":"HB 8.4 G/DL","bbox":[.07,.12,.93,.88]}],"raw",False,10
        out=reread(self.raw,baseline,model)
        self.assertEqual(out["regions"][0]["state"],"DISAGREEMENT_REVIEW_REQUIRED")
        self.assertEqual(baseline,[self.row]);self.assertEqual(out["regions"][0]["baseline"],self.row)
        self.assertFalse(out["promotion_allowed"]);self.assertFalse(out["final_export_allowed"])
    def test_token_and_region_caps(self):
        calls=[]
        def model(raw,cap):
            calls.append(cap);return [],"",True,cap
        out=reread(self.raw,[self.row]*5,model,max_regions=3,total_tokens=100)
        self.assertEqual(calls,[96,4]);self.assertEqual(out["tokens"],100)
        self.assertEqual(len(out["regions"]),2)
        self.assertTrue(all(i["alternative"] is None for i in out["regions"]))
    def test_invalid_geometry_and_budget_refused(self):
        for box in ([0,0,0,1],[0,0,2,1],[float("nan"),0,1,1]):
            with self.assertRaises(ValueError):crop_region(self.raw,box)
        with self.assertRaises(ValueError):reread(self.raw,[self.row],lambda *a:None,max_regions=4)
    def test_multiple_rows_abstain(self):
        def model(raw,cap):return [{"text":"a","bbox":[0,0,1,1]}]*2,"raw",False,10
        self.assertIsNone(reread(self.raw,[self.row],model)["regions"][0]["alternative"])
    def test_blank_region_abstains_without_model(self):
        row={"text":"HB 8.4 G/DL","bbox":[.7,.7,.8,.8]}
        def model(*args):raise AssertionError("blank must not dispatch")
        self.assertIsNone(reread(self.raw,[row],model)["regions"][0]["alternative"])

    def test_suspicious_glyph_priority(self):
        for text in ("HB 8.O G/DL","K O.4 MMOL/L","HB 8I4 G/DL","HB ٨.٤ G/DL"):
            with self.subTest(text=text):self.assertEqual(priority(text),0)
        self.assertEqual(priority("K 4.2 MMOL/L"),2)

    def test_overlapping_row_abstains(self):
        other={"text":"OTHER","bbox":[.11,.21,.41,.36]}
        def model(raw,cap):return [{"text":"HB 8.4 G/DL","bbox":[.07,.12,.93,.88]}],"raw",False,10
        out=reread(self.raw,[self.row,other],model)
        self.assertIsNone(out["regions"][0]["alternative"])
        self.assertFalse(out["promotion_allowed"])
