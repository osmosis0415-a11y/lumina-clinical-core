import hashlib
import unittest
from dsa.complex_form_benchmark import forms

class ComplexFormFixtureTests(unittest.TestCase):
    def test_five_unique_deterministic_pages(self):
        docs=list(forms())
        self.assertEqual([d["id"] for d in docs],["assessment","operation","progress","cbc","abg"])
        self.assertEqual(len({d["sha256"] for d in docs}),5)
        self.assertEqual([d["sha256"] for d in docs],[d["sha256"] for d in forms()])
        self.assertEqual(sum(len(d["reference"]) for d in docs if d["kind"]=="form"),17)
        self.assertEqual(sum(len(d["reference"]) for d in docs if d["kind"]=="table"),29)
        for d in docs:
            self.assertEqual(hashlib.sha256(d["image"]).hexdigest(),d["sha256"])
            if d["kind"]=="form":
                for r in d["reference"]:
                    l,t,x,y=r["bbox"];self.assertTrue(0<=l<x<=1 and 0<=t<y<=1)
