import unittest
from dsa.quality_gate import WEIGHTS, assess_quality
class QualityTests(unittest.TestCase):
    def test_critical_error_blocks(self):
        self.assertFalse(assess_quality(dict.fromkeys(WEIGHTS,1),1,True,True)["engineering_target_met"])
    def test_unseen_required(self):
        self.assertFalse(assess_quality(dict.fromkeys(WEIGHTS,1),0,False,True)["engineering_target_met"])
    def test_complete_scores(self):
        with self.assertRaises(ValueError):
            assess_quality({},0,True,True)
    def test_no_clinical_release(self):
        r=assess_quality(dict.fromkeys(WEIGHTS,1),0,True,True)
        self.assertTrue(r["engineering_target_met"])
        self.assertFalse(r["clinical_release_allowed"])
