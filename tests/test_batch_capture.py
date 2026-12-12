import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from dsa.batch_capture import process_batch
class BatchTests(unittest.TestCase):
    def test_duplicates_and_review(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"a.jpg";p.write_bytes(b"synthetic")
            r=process_batch("demo",[p,p],lambda p:{"candidates":[]})
            self.assertEqual(r["pages"][0]["status"],"IDENTITY_REVIEW_REQUIRED")
            self.assertEqual(r["pages"][1]["status"],"EXACT_DUPLICATE")
            self.assertFalse(r["final_export_allowed"])
    def test_failure(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"a.jpg";p.write_bytes(b"synthetic")
            def fail(p): raise RuntimeError()
            self.assertEqual(process_batch("demo",[p],fail)["pages"][0]["status"],"EXTRACTION_FAILED")
