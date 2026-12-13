import unittest
from unittest.mock import patch
from dsa.local_ocr_benchmark import fixture, recognize, distance, LINES

class LocalOCRFixtureTests(unittest.TestCase):
    def test_frozen_seed_and_degradation(self):
        for i,ref in enumerate(LINES):
            self.assertEqual(fixture(ref,100+i),fixture(ref,100+i))
            self.assertNotEqual(fixture(ref,100+i),fixture(ref,100+i,True))

    def test_error_count(self):
        self.assertEqual(distance("WBC 8200","WBC 82700"),1)
        self.assertEqual(distance("K 3.8 MMOL/L","K 4.8 MMOL/L"),1)

    def test_empty_and_oversized_rejected_without_dispatch(self):
        with patch("dsa.local_ocr_benchmark.subprocess.run") as call:
            for raw in (b"",b"x"*(2*1024*1024+1)):
                with self.assertRaises(ValueError): recognize(raw)
            call.assert_not_called()

    def test_subprocess_failure_does_not_fabricate_output(self):
        with patch("dsa.local_ocr_benchmark.subprocess.run",side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError): recognize(fixture(LINES[0],100))
