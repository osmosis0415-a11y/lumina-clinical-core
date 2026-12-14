import unittest
from dsa.hybrid_table_ocr import fixtures,cells,full_page_assign,hybrid,score

class HybridTableTests(unittest.TestCase):
    def test_fixed_fixture_coverage(self):
        docs=list(fixtures());self.assertEqual(len(docs),2)
        self.assertEqual(len({d["sha256"] for d in docs}),2)
        self.assertEqual([len(d["reference"]) for d in docs],[15,14])
        for d in docs:self.assertEqual(len(cells(d["x_edges"],d["y_edges"])),16)
    def test_full_page_crossing_is_not_split(self):
        grid=cells([0,.5,1],[0,.5,1])
        result=full_page_assign([{"text":"8.7 9.2","bbox":[.2,.1,.8,.2]}],grid)
        self.assertEqual(len(result["unassigned"]),1)
        self.assertTrue(all(r["text"] is None for r in result["cells"]))
    def test_matching_cell_is_not_matching_only_text(self):
        ref=[{"row":0,"column":0,"text":"8.7"},{"row":0,"column":1,"text":"9.2"}]
        pred=[{"row":0,"column":0,"text":"9.2"},{"row":0,"column":1,"text":"8.7"}]
        self.assertEqual(score(ref,pred)["exact_cells"],0)
    def test_duplicate_and_missing_cells_refused(self):
        r={"row":0,"column":0,"text":"x"}
        with self.assertRaises(ValueError):score([r],[r,r])
        with self.assertRaises(ValueError):score([r],[])
    def test_blank_hallucination_counted(self):
        ref=[{"row":0,"column":0,"text":"Hb"}]
        pred=ref+[{"row":0,"column":1,"text":"0"}]
        self.assertEqual(score(ref,pred)["blank_hallucinations"],1)
    def test_hybrid_routes_and_abstains_on_blank(self):
        doc=next(fixtures());a=[];b=[]
        def printed(raw):a.append(raw);return "printed"
        def hand(raw,cap):b.append(cap);return [],"",False,4
        out=hybrid(doc["image"],doc["x_edges"],doc["y_edges"],printed,hand)
        self.assertEqual(len(a),8);self.assertEqual(len(b),7)
        self.assertEqual(out["tokens"],28)
        self.assertFalse(out["promotion_allowed"]);self.assertFalse(out["final_export_allowed"])
        self.assertTrue(all(r["text"] is None for r in out["cells"] if r["engine"]=="FLORENCE"))
    def test_occlusion_prevents_dispatch(self):
        doc=next(fixtures())
        def fail(*a):raise AssertionError("occluded cells must not dispatch")
        out=hybrid(doc["image"],doc["x_edges"],doc["y_edges"],fail,fail,occlusions=[[0,0,1,1]])
        self.assertTrue(all(r["state"]=="OCCLUDED" for r in out["cells"]))
    def test_grid_and_token_caps(self):
        with self.assertRaises(ValueError):cells([0,.2,.4,.6,.8,1],[0,.2,.4,.6,.8,1])
        doc=next(fixtures())
        with self.assertRaises(ValueError):
            hybrid(doc["image"],doc["x_edges"],doc["y_edges"],lambda _:None,lambda _,cap:([],"",False,cap+1))
