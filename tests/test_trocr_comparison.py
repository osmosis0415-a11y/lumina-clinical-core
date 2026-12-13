import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dsa.trocr_comparison import score, same_fixtures, manifest, compare, LocalTrOCR

def row(ref="WBC 8200",pred="WBC 82700",digest="a",seconds=.2):
    return {"reference":ref,"prediction":pred,"sha256":digest,"seconds":seconds,"degraded":False}

class ComparisonTests(unittest.TestCase):
    def test_numeric_error_count_and_exact(self):
        result=score([row(),row("K 3.8 MMOL/L","K 4.8 MMOL/L"),row("NO FEVER","NO FEVER"),
                      row("DATE 05/06/2026","DATE. 05/06/2026")])
        self.assertEqual(result["numeric_lines"],3)
        self.assertEqual(result["numeric_error_lines"],2)
        self.assertEqual(result["exact"],1)
        self.assertEqual(result["median_line_seconds"],.2)

    def test_fixture_hash_order_must_match(self):
        a={"rows":[row(digest="a"),row(digest="b")]}
        self.assertTrue(same_fixtures(a,{"rows":[row(digest="a",pred="x"),row(digest="b")]}))
        self.assertFalse(same_fixtures(a,{"rows":list(reversed(a["rows"]))}))

    def test_missing_weights_fail_before_import(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError): LocalTrOCR(d)
            (Path(d)/"pytorch_model.bin").write_bytes(b"synthetic")
            with self.assertRaises(FileNotFoundError): manifest(d)

    def test_manifest_hashes_local_files(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"model.safetensors"
            p.write_bytes(b"fixture bytes only")
            h=manifest(d)
            p.write_bytes(b"changed")
            self.assertNotEqual(h,manifest(d))

    def test_unavailable_model_is_not_a_score(self):
        with patch("dsa.trocr_comparison.subprocess.run",side_effect=FileNotFoundError):
            r=compare()
        self.assertFalse(r["matched_comparison"])
        self.assertEqual(r["results"]["trocr"]["status"],"NOT_RUN")
        self.assertNotIn("overall",r["results"]["trocr"])
        self.assertIsNone(r["real_handwriting_accuracy"])
        self.assertFalse(r["clinical_release_allowed"])
