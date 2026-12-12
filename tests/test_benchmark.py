import unittest
from dsa.benchmark import evaluate
class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.ref={"review_status":"clinician_approved","facts":[{"case":"fictional","id":"a","category":"lab","value":3.2,"critical":True},{"case":"fictional","id":"b","category":"conflict","value":True,"critical":True}]}
    def test_missing_and_wrong(self):
        r=evaluate(self.ref,{"facts":[{"case":"fictional","id":"a","value":2.3}]},"test")
        self.assertEqual(r["totals"]["critical_errors"],2)
        self.assertEqual(r["accuracy"],0)
    def test_exact(self):
        r=evaluate(self.ref,{"facts":self.ref["facts"]},"test")
        self.assertEqual(r["accuracy"],1)
        self.assertFalse(r["clinical_release_allowed"])
    def test_unreviewed(self):
        with self.assertRaises(ValueError):
            evaluate({"review_status":"pending","facts":self.ref["facts"]},{"facts":[]},"test")
    def test_extra(self):
        r=evaluate(self.ref,{"facts":self.ref["facts"]+[{"case":"fictional","id":"c","value":1}]},"test")
        self.assertEqual(r["unexpected_predictions"],1)
        self.assertAlmostEqual(r["accuracy"],2/3)
        self.assertEqual(r["recall"],1)
        self.assertAlmostEqual(r["precision"],2/3)
        self.assertTrue(r["unexpected_predictions_require_review"])
    def test_extra_case_and_empty(self):
        r=evaluate(self.ref,{"facts":[{"case":"unknown","id":"a","value":3.2}]},"test")
        self.assertEqual(r["unexpected_case_count"],1)
        self.assertEqual(r["accuracy"],0)
        self.assertEqual(evaluate(self.ref,{"facts":[]},"test")["f1"],0)
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(self.ref,{"facts":[self.ref["facts"][0]]*2},"test")
