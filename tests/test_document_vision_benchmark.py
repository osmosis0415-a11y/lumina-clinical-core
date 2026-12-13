import unittest
from dsa.document_vision_benchmark import documents,evaluate,aggregate
from dsa.document_vision_models import florence_rows
class DocumentVisionTests(unittest.TestCase):
    def test_fixture_determinism_and_coverage(self):
        a=list(documents());b=list(documents())
        self.assertEqual(len(a),8)
        self.assertEqual(sum(len(d["reference"]) for d in a),26)
        self.assertEqual([d["sha256"] for d in a],[d["sha256"] for d in b])
        self.assertEqual(len(set(d["sha256"] for d in a)),8)
        for d in a:
            m=evaluate(d["reference"],d["reference"],localization_supported=True)
            self.assertEqual(m["exact_rows"],len(d["reference"]))
            self.assertEqual(m["grounded_exact_rows"],len(d["reference"]))
            self.assertEqual(m["character_errors"],0)

    def test_duplicate_and_wrong_number_penalized(self):
        ref=[{"text":"HB 9.4 G/DL","bbox":[.1,.1,.3,.2]}]
        pred=[{"text":"HB 9.5 G/DL","bbox":None}]*2
        m=evaluate(ref,pred,localization_supported=False)
        self.assertEqual(m["exact_rows"],0)
        self.assertEqual(m["numeric_missing"],1)
        self.assertEqual(m["numeric_extra"],2)
        self.assertIsNone(m["grounded_exact_rows"])

    def test_same_text_wrong_location_not_grounded(self):
        ref=[{"text":"NO FEVER","bbox":[.1,.1,.3,.2]}]
        m=evaluate(ref,[{"text":"NO FEVER","bbox":[.5,.5,.8,.6]}],localization_supported=True)
        self.assertEqual(m["exact_rows"],1)
        self.assertEqual(m["grounded_exact_rows"],0)

    def test_blank_hallucination_and_abstention(self):
        a=evaluate([],[],localization_supported=False)
        b=evaluate([], [{"text":"BP 120/80","bbox":None}],localization_supported=False)
        self.assertFalse(a["blank_hallucination"])
        self.assertTrue(b["blank_hallucination"])
        self.assertEqual(b["numeric_extra"],2)

    def test_unsupported_or_invalid_geometry(self):
        for box in ([0,0,1,1],[0,0,0,1],[0,0,float("nan"),1]):
            with self.assertRaises(ValueError):
                evaluate([], [{"text":"x","bbox":box}],localization_supported=False)
        with self.assertRaises(ValueError):
            evaluate([], [{"text":"x","bbox":[0,0,0,1]}],localization_supported=True)

    def test_florence_quad_conversion(self):
        task="<OCR_WITH_REGION>"
        rows=florence_rows({task:{"labels":["Hb"],"quad_boxes":[[10,20,30,20,30,40,10,40]]}},(100,100))
        self.assertEqual(rows,[{"text":"Hb","bbox":[.1,.2,.3,.4]}])
        with self.assertRaises(ValueError):
            florence_rows({task:{"labels":["Hb"],"quad_boxes":[]}},(100,100))

    def test_aggregate_not_average_of_percentages(self):
        ref=[{"text":"K 3.8","bbox":[0,0,1,1]}]
        a=evaluate(ref,[],localization_supported=False)
        b=evaluate([], [{"text":"X","bbox":None}],localization_supported=False)
        result=aggregate([{"metrics":a},{"metrics":b}])
        self.assertEqual(result["cer"],1.2)
        self.assertEqual(result["blank_hallucinations"],1)
        self.assertIsNone(result["grounded_exact_recall"])
