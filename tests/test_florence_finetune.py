import unittest
from dsa.florence_finetune import TRAIN,EVAL,make_pages,target,separate

class FineTuneContractTests(unittest.TestCase):
    def test_region_target_preserves_decimal_and_coordinates(self):
        self.assertEqual(target([{"text":"Hb 8.7 g/dL","bbox":[.125,.25,.75,1]}]),
            "Hb 8.7 g/dL<loc_125><loc_250><loc_750><loc_250><loc_750><loc_999><loc_125><loc_999>")
    def test_generated_splits_unique_and_reproducible(self):
        a=list(make_pages(TRAIN));b=list(make_pages(EVAL))
        separate(a,b)
        self.assertEqual(len(a),4);self.assertEqual(len(b),3)
        self.assertEqual([p["sha256"] for p in a],[p["sha256"] for p in make_pages(TRAIN)])
    def test_duplicate_source_rejected(self):
        a=list(make_pages(TRAIN))
        with self.assertRaises(ValueError):separate(a,[dict(a[0],id="eval-copy")])
    def test_duplicate_supervision_rejected(self):
        a=list(make_pages(TRAIN))
        with self.assertRaises(ValueError):separate(a,[dict(a[0],id="eval-copy",sha256="0"*64)])
    def test_invalid_target_rejected(self):
        for row in ({"text":"<loc_1>","bbox":[0,0,1,1]},{"text":"Hb","bbox":[0,0,2,1]},{"text":"","bbox":[0,0,1,1]}):
            with self.subTest(row=row),self.assertRaises(ValueError):target([row])
