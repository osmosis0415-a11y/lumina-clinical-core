import unittest
from dsa.numeric_integrity import verify_readback

class NumericReadbackEdges(unittest.TestCase):
    def test_exact_decimal_and_unit(self):
        verify_readback({"value": 1.25, "unit": "mg/dL"}, "present", "1.25 mg/dL")

    def test_reject_nonfinite(self):
        for value in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                verify_readback({"value": value, "unit": "mg/dL"}, "present", "1 mg/dL")

    def test_reject_unicode_decimal(self):
        with self.assertRaises(ValueError):
            verify_readback("١ mg", "present", "١ mg", ambiguous=True)

    def test_uncertain_unit_only(self):
        with self.assertRaises(ValueError):
            verify_readback({"unit": "mg"}, "uncertain", None)

    def test_no_unit_conversion(self):
        with self.assertRaises(ValueError):
            verify_readback({"value": 1, "unit": "mg"}, "present", "1 g")
