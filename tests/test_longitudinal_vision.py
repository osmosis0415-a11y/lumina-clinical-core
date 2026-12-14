import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from dsa.longitudinal_vision import pages
from dsa.numeric_integrity import verify_readback,spatial_numeric_errors
from dsa.handwriting_validation import load_manifest,coverage,score_heldout

class LongitudinalValidationTests(unittest.TestCase):
    def test_three_durations_and_distinct_days(self):
        hashes=set()
        for days in (7,14,30):
            a=list(pages(days));self.assertEqual(len(a),days)
            self.assertEqual([x["day"] for x in a],list(range(1,days+1)))
            self.assertEqual(len({x["date"] for x in a}),days)
            for p in a:
                self.assertEqual(len(p["reference"]),6)
                self.assertEqual(p["sha256"],hashlib.sha256(p["image"]).hexdigest())
                self.assertNotIn(p["sha256"],hashes);hashes.add(p["sha256"])
            self.assertEqual(a[0]["sha256"],next(pages(days))["sha256"])
        self.assertEqual(len(hashes),51)
        with self.assertRaises(ValueError):list(pages(8))

    def test_readback_exact_value_and_unit(self):
        v={"value":0.5,"unit":"mg"}
        verify_readback(v,"present","0.5 mg")
        for text in ("5 mg","0.5 mcg","0. 5 mg","0,5 mg",".5 mg",None,"5e-1 mg"):
            with self.subTest(text=text),self.assertRaises(ValueError):verify_readback(v,"present",text)

    def test_uncertain_does_not_store_structured_number(self):
        with self.assertRaises(ValueError):verify_readback({"value":0.5,"unit":"mg"},"uncertain",None)
        verify_readback("[unreadable]","uncertain",None,ambiguous=True)

    def test_ambiguous_text_needs_explicit_corrected_readback(self):
        with self.assertRaises(ValueError):verify_readback("DOSE 0. 5 MG","present","DOSE 0. 5 MG",ambiguous=True)
        verify_readback("DOSE 0.5 MG","present","DOSE 0.5 MG",ambiguous=True)
        with self.assertRaises(ValueError):verify_readback("DOSE 5 MG","present","DOSE 0.5 MG",ambiguous=True)

    def test_spatial_numeric_swaps_detected(self):
        a=[{"text":"HB 8.4 G/DL","bbox":[0,0,.5,.3]},{"text":"K 3.8 MMOL/L","bbox":[0,.4,.5,.7]}]
        b=[{"text":"HB 3.8 G/DL","bbox":a[0]["bbox"]},{"text":"K 8.4 MMOL/L","bbox":a[1]["bbox"]}]
        self.assertEqual(spatial_numeric_errors(a,b)["error_count"],2)
        self.assertEqual(spatial_numeric_errors(a,[])["error_count"],2)
        self.assertEqual(spatial_numeric_errors(a,a)["error_count"],0)
        b=[{"text":"HB 8.4 MG/DL","bbox":a[0]["bbox"]},a[1]]
        self.assertEqual(spatial_numeric_errors(a,b)["errors"][0]["kind"],"LABEL_UNIT_OR_TEXT_MISMATCH")

    def test_manifest_freeze_split_and_source_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=next(pages(7));(root/"sample.png").write_bytes(p["image"])
            row={"id":"sample","file":"sample.png","sha256":p["sha256"],"writer":"w1","split":"heldout",
                "transcriber_a":"a1","transcriber_b":"b1","adjudicator":"c1","reference":p["reference"],"stratum":"mixed"}
            obj={"version":1,"fictional_only":True,"no_patient_data":True,"samples":[row]}
            def freeze():
                raw=json.dumps(obj).encode();(root/"manifest.json").write_bytes(raw);return hashlib.sha256(raw).hexdigest()
            digest=freeze();manifest=load_manifest(root,digest)
            self.assertFalse(coverage(manifest)["proposed_coverage_met"])
            self.assertFalse(score_heldout(manifest,{"sample":{"sha256":p["sha256"],"predictions":p["reference"]}})["B04_eligible"])
            with self.assertRaises(ValueError):score_heldout(manifest,{})
            with self.assertRaises(ValueError):load_manifest(root,"0"*64)
            row["transcriber_b"]="w1"
            with self.assertRaises(ValueError):load_manifest(root,freeze())
            row["transcriber_b"]="b1"
            obj["samples"].append({**row,"id":"other","split":"development"})
            with self.assertRaisesRegex(ValueError,"WRITER_SPLIT_LEAKAGE"):load_manifest(root,freeze())
