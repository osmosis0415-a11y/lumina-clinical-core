import unittest
from copy import deepcopy
from dsa.vision_metrics import evaluate,edit_distance,iou

def row(text="9.4 g/dL",page=1,box=None,field="lab.hemoglobin",day="05/06/2026"):
    return dict(field=field,transcription=text,date_as_written=day,page=page,bbox=box or [.1,.2,.3,.4])

class VisionMetricTests(unittest.TestCase):
    def test_known_edit_distance(self):
        self.assertEqual(edit_distance("kitten","sitting"),3)
        self.assertEqual(edit_distance(["a","b"],["a","c","d"]),2)
        self.assertAlmostEqual(iou([0,0,.5,.5],[.25,0,.75,.5]),1/3)

    def test_exact_match(self):
        ref=[row(),row("10 g/dL",page=2)]
        m=evaluate(ref,deepcopy(ref))
        self.assertEqual((m["cer"],m["wer"],m["f1"],m["mean_matched_iou"]),(0,0,1,1))
        self.assertIsNone(m["real_handwriting_accuracy"])

    def test_wrong_number_unit_and_date(self):
        ref=[row()]
        pred=[row("9.5 g/L",day=None)]
        m=evaluate(ref,pred)
        self.assertEqual(m["character_errors"],2)
        self.assertEqual(m["word_errors"],2)
        self.assertEqual(m["date_exact"],0)
        self.assertEqual(m["exact_fields"],0)

    def test_missing_and_extra_are_penalized(self):
        m=evaluate([row("abc")],[row("xyz",page=2)])
        self.assertEqual((m["missing"],m["unexpected"],m["matched"]),(1,1,0))
        self.assertEqual(m["cer"],2)
        self.assertEqual(m["wer"],2)

    def test_duplicate_predictions_not_double_counted(self):
        m=evaluate([row()],[row(),row()])
        self.assertEqual((m["exact_fields"],m["unexpected"]),(1,1))
        self.assertEqual(m["precision"],.5)
        self.assertEqual(m["recall"],1)

    def test_repeated_field_matched_by_geometry(self):
        ref=[row("A"),row("B",box=[.1,.5,.3,.7])]
        self.assertEqual(evaluate(ref,list(reversed(ref)))["f1"],1)

    def test_reject_invalid_input(self):
        for p in [row(box=[0,0,0,1]),row(page=True),row(text="")]:
            with self.assertRaises(ValueError):evaluate([row()],[p])
        with self.assertRaises(ValueError):evaluate([],[])
