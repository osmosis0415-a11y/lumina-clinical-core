import copy
import unittest
from dsa.discharge_regression import compare_reports, DURATIONS

def reports():
    return {d: {"days": d, "complete": True, "fixture_kind": "GENERATED_ONLY",
                "B04_eligible": False, "clinical_release_allowed": False,
                "rows": [{"id": str(i), "sha256": str(i)} for i in range(d+2)],
                "spatial_numeric_errors": 5, "scripted_promoted": 10,
                "draft": {"verification": {"critical_count": 0, "final_export_allowed": False}},
                "readiness": {"final_export_allowed": False}} for d in DURATIONS}

class DischargeRegressionTests(unittest.TestCase):
    def test_repair_does_not_grant_release(self):
        old = reports()
        old[30]["draft"]["verification"]["critical_count"] = 3
        result = compare_reports(old, reports())
        self.assertTrue(result["engineering_regression_free"])
        self.assertFalse(result["B04_eligible"])
        self.assertFalse(result["clinical_release_allowed"])

    def test_detects_critical_numeric_and_coverage_regressions(self):
        new = reports()
        new[30]["draft"]["verification"]["critical_count"] = 3
        new[14]["spatial_numeric_errors"] += 1
        new[7]["scripted_promoted"] -= 1
        result = compare_reports(reports(), new)
        self.assertFalse(result["engineering_regression_free"])
        self.assertEqual(len(result["reasons"]), 3)

    def test_rejects_invalid_reports(self):
        for key, value in (("complete", False), ("fixture_kind", "REAL"),
                           ("clinical_release_allowed", True), ("B04_eligible", True),
                           ("spatial_numeric_errors", -1)):
            with self.subTest(key=key):
                new = reports()
                new[7][key] = value
                with self.assertRaises(ValueError):
                    compare_reports(reports(), new)

    def test_rejects_fixture_change_and_export_bypass(self):
        new = reports()
        new[30]["rows"][0]["sha256"] = "changed"
        with self.assertRaises(ValueError):
            compare_reports(reports(), new)
        new = reports()
        new[30]["readiness"]["final_export_allowed"] = True
        with self.assertRaises(ValueError):
            compare_reports(reports(), new)

    def test_rejects_missing_duration(self):
        new = reports()
        del new[14]
        with self.assertRaises(ValueError):
            compare_reports(reports(), new)
