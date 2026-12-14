import hashlib
import unittest
from dsa.discharge_e2e import case_pages,boundary
from dsa.longitudinal_vision import DURATIONS

class EndToEndFixtureTests(unittest.TestCase):
    def test_full_case_page_and_reference_coverage(self):
        hashes=set()
        for days in DURATIONS:
            docs=list(case_pages(days))
            self.assertEqual(len(docs),days+2)
            self.assertEqual(sum(len(d["reference"]) for d in docs),(days+2)*6)
            self.assertEqual(docs[0]["id"],"admission")
            self.assertEqual(docs[-1]["id"],"discharge")
            for d in docs:
                self.assertEqual(d["sha256"],hashlib.sha256(d["image"]).hexdigest())
                self.assertNotIn(d["sha256"],hashes);hashes.add(d["sha256"])
                for row in d["reference"]:
                    l,t,r,b=row["bbox"];self.assertTrue(0<=l<r<=1 and 0<=t<b<=1)
                self.assertEqual(len(d["labels"]),len(d["reference"]))
        self.assertEqual(len(hashes),57)
    def test_boundary_labels_keep_missing_advice_as_missing(self):
        labels=boundary(7,True)["labels"]
        self.assertNotIn("advice.",[x["field"][:7] for x in labels])
        self.assertNotIn("followup.",[x["field"][:9] for x in labels])
        self.assertIn("encounter.discharge_date",[x["field"] for x in labels])
        self.assertIn("encounter.admission_date",[x["field"] for x in boundary(7)["labels"]])
    def test_unsupported_duration_refused(self):
        with self.assertRaises(ValueError):list(case_pages(8))
