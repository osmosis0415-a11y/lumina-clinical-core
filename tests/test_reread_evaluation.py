import copy
import hashlib
import io
import unittest
from PIL import Image, ImageDraw
from dsa.reread_evaluation import evaluate_second_pass, summarize_second_pass

class SecondPassEvaluationTests(unittest.TestCase):
    def setUp(self):
        image=Image.new("RGB",(1000,800),"white")
        ImageDraw.Draw(image).rectangle((100,160,400,280),fill="black")
        buf=io.BytesIO()
        image.save(buf,format="PNG")
        self.raw=buf.getvalue()
        self.reference=[{"text":"HB 8.4 G/DL","bbox":[.1,.2,.4,.35]}]

    def model(self,text):
        def recognize(raw,cap):
            return [{"text":text,"bbox":[.07,.12,.93,.88]}],"raw",False,10
        return recognize

    def test_counterfactual_improvement_does_not_change_primary(self):
        primary=[{"text":"HB 8.O G/DL","bbox":[.1,.2,.4,.35]}]
        original=copy.deepcopy(primary)
        result=evaluate_second_pass(self.raw,primary,self.model("HB 8.4 G/DL"),self.reference)
        self.assertEqual(primary,original)
        self.assertEqual(result["source_sha256"],hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(result["grounded_delta"],1)
        self.assertEqual(result["numeric_error_delta"],-1)
        self.assertFalse(result["promotion_allowed"])
        self.assertFalse(result["clinical_release_allowed"])

    def test_counterfactual_can_worsen_correct_row(self):
        primary=copy.deepcopy(self.reference)
        result=evaluate_second_pass(self.raw,primary,self.model("HB 84 G/DL"),self.reference)
        self.assertEqual(primary,self.reference)
        self.assertEqual(result["grounded_delta"],-1)
        self.assertEqual(result["numeric_error_delta"],1)
        summary=summarize_second_pass([result])
        self.assertEqual(summary["disagreements"],1)
        self.assertEqual(summary["counterfactual_grounded"],0)
        self.assertEqual(summary["baseline_grounded"],1)
        self.assertEqual(summary["tokens"],10)
        self.assertFalse(summary["promotion_allowed"])

    def test_no_primary_rows_no_model_dispatch(self):
        def fail(*args):
            self.fail("No eligible primary region")
        result=evaluate_second_pass(self.raw,[],fail,self.reference)
        self.assertEqual(result["reread"]["regions"],[])
        self.assertEqual(result["numeric_error_delta"],0)
        self.assertEqual(result["baseline_numeric_errors"],1)
        self.assertEqual(result["counterfactual_numeric_errors"],1)
