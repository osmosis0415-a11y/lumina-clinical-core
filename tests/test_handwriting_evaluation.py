import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from dsa.handwriting_evaluation import make_plan,validate_plan,read_pixels,score_report,_json,_hash,_write
from dsa.document_vision_models import MODELS
from dsa.florence_clinical import explicit_identity
from dsa.longitudinal_vision import pages

class HandwritingEvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);p=next(pages(7))
        (self.root/"sample.png").write_bytes(p["image"])
        self.sample={"id":"s1","file":"sample.png","sha256":p["sha256"],"writer":"w1","split":"heldout",
            "transcriber_a":"t1","transcriber_b":"t2","adjudicator":"a1","reference":p["reference"],"stratum":"mixed"}
        raw=_json({"version":1,"fictional_only":True,"no_patient_data":True,"samples":[self.sample]})
        (self.root/"manifest.json").write_bytes(raw);self.digest=_hash(raw)
        self.plan=make_plan(self.root,self.digest);self.plan_digest=_hash(_json(self.plan))

    def report(self,status="COMPLETED",pred=None):
        return {"plan_sha256":self.plan_digest,"manifest_sha256":self.digest,"pipeline":self.plan["pipeline"],
            "model_metadata":{"files":{"model.safetensors":MODELS["florence"][2]},"cpu_threads":2},
            "samples":{"s1":{"sha256":self.sample["sha256"],"status":status,"seconds":1.0,
                "predictions":self.sample["reference"] if pred is None else pred}},
            "complete":True,"clinical_release_allowed":False,"B04_eligible":False}

    def test_plan_contains_no_reference_or_writer_metadata(self):
        self.assertEqual(set(self.plan["samples"][0]),{"id","file","sha256"})
        self.assertEqual(validate_plan(self.plan),self.plan)
        bad=copy.deepcopy(self.plan);bad["samples"][0]["reference"]=self.sample["reference"]
        with self.assertRaises(ValueError):validate_plan(bad)

    def test_pixels_bound_and_tampered_image_rejected(self):
        self.assertEqual(_hash(read_pixels(self.root,self.plan["samples"][0])),self.sample["sha256"])
        (self.root/"sample.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"IMAGE_DIGEST_MISMATCH"):read_pixels(self.root,self.plan["samples"][0])

    def test_plan_model_and_duplicate_refused(self):
        bad=copy.deepcopy(self.plan);bad["cpu_threads"]=4
        with self.assertRaises(ValueError):validate_plan(bad)
        bad=copy.deepcopy(self.plan);bad["samples"].append(bad["samples"][0])
        with self.assertRaises(ValueError):validate_plan(bad)

    def test_scoring_per_stratum_and_release_block(self):
        score=score_report(self.root,self.digest,self.plan,self.report(),self.plan_digest)
        self.assertEqual(score["strata"]["mixed"]["exact_rows"],len(self.sample["reference"]))
        self.assertTrue(score["inference_complete"])
        self.assertFalse(score["coverage"]["proposed_coverage_met"])
        self.assertFalse(score["B04_eligible"]);self.assertFalse(score["clinical_release_allowed"])

    def test_failed_page_counts_as_missing_not_success(self):
        score=score_report(self.root,self.digest,self.plan,self.report("UNKNOWN",[]),self.plan_digest)
        self.assertFalse(score["inference_complete"])
        self.assertEqual(score["overall"]["exact_rows"],0)
        with self.assertRaises(ValueError):
            score_report(self.root,self.digest,self.plan,self.report("UNKNOWN"),self.plan_digest)

    def test_score_refuses_changed_plan_model_or_status(self):
        for field in ("complete","plan_sha256","manifest_sha256","pipeline","B04_eligible"):
            r=self.report();r[field]="changed"
            with self.subTest(field=field),self.assertRaises(ValueError):
                score_report(self.root,self.digest,self.plan,r,self.plan_digest)
        r=self.report();r["model_metadata"]["files"]["model.safetensors"]="0"*64
        with self.assertRaises(ValueError):score_report(self.root,self.digest,self.plan,r,self.plan_digest)
        with self.assertRaises(ValueError):score_report(self.root,self.digest,self.plan,self.report("COMPLETED",[]),self.plan_digest)

    def test_no_overwrite_of_frozen_files(self):
        path=self.root/"plan.json";_write(path,self.plan)
        with self.assertRaises(FileExistsError):_write(path,{})
        self.assertEqual(_hash(path.read_bytes()),self.plan_digest)

    def test_explicit_identity_variants(self):
        for value in ("UHID:DEMO-731","UHID #DEMO-731","MRN DEMO-731"):
            self.assertEqual(explicit_identity(value),("patient.uhid","DEMO-731"))
        self.assertEqual(explicit_identity("IP NO:DEMO-731"),("patient.ip_number","DEMO-731"))
        self.assertIsNone(explicit_identity("UHIDDEMO-731"))
        self.assertIsNone(explicit_identity("UHID:DEMO-731 other"))
