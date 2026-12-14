import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from dsa.correction_learning import prepare_corrections,export_corrections

class CorrectionLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.samples=[]
        for i,split in enumerate(("development","heldout")):
            path=self.root/f"s{i}.png"
            im=Image.new("RGB",(400,200),"white")
            ImageDraw.Draw(im).text((20,20),f"Hb 8.{i+7} g/dL",fill="black")
            im.save(path)
            self.samples.append({"id":f"s{i}","file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                "writer":f"w{i}","split":split,"transcriber_a":"ta","transcriber_b":"tb","adjudicator":"ad",
                "stratum":"mixed","reference":[{"text":f"Hb 8.{i+7} g/dL","bbox":[.05,.1,.5,.3]}]})
        manifest={"version":1,"fictional_only":True,"no_patient_data":True,"samples":self.samples}
        raw=json.dumps(manifest).encode()
        (self.root/"manifest.json").write_bytes(raw);self.sha=hashlib.sha256(raw).hexdigest()
    def obs(self,i=0):
        s=self.samples[i]
        return {"sample_id":s["id"],"image_sha256":s["sha256"],"model_revision":"a"*40,
                "predictions":[{"text":"Hb 8.1 g/dL","bbox":[.05,.1,.5,.3]}]}
    def prepare(self,obs,**kwargs):
        return prepare_corrections(self.root,self.sha,obs,attest_fictional_consent=True,**kwargs)
    def test_verified_reference_not_prediction_used(self):
        o=self.obs();p=self.prepare([o]);r=p["records"][0]
        self.assertEqual(r["matches"][0]["state"],"TEXT_CORRECTION")
        self.assertTrue(r["target"].startswith("Hb 8.7 g/dL"))
        self.assertNotIn("8.1",r["target"])
        self.assertFalse(p["automatic_training"]);self.assertFalse(p["activation_allowed"])
        self.assertEqual(p,self.prepare([o]))
    def test_heldout_rejected(self):
        with self.assertRaises(PermissionError):self.prepare([self.obs(1)])
    def test_missing_and_false_positive_retained(self):
        o=self.obs();o["predictions"][0]["bbox"]=[.1,.1,.5,.3]
        r=self.prepare([o])["records"][0]
        self.assertEqual(r["matches"][0]["state"],"MISSING_OR_AMBIGUOUS_REGION")
        self.assertEqual(r["unmatched_predictions"],[0])
    def test_ambiguous_duplicate_geometry(self):
        o=self.obs();o["predictions"]*=2
        r=self.prepare([o])["records"][0]
        self.assertIsNone(r["matches"][0]["prediction_index"])
        self.assertEqual(r["unmatched_predictions"],[0,1])
    def test_source_binding_and_duplicates(self):
        o=self.obs()
        with self.assertRaises(ValueError):self.prepare([o,o])
        o["image_sha256"]="0"*64
        with self.assertRaises(ValueError):self.prepare([o])
    def test_consent_required(self):
        with self.assertRaises(PermissionError):prepare_corrections(self.root,self.sha,[self.obs()])
    def test_exclusive_private_export(self):
        path=self.root/"packet.json"
        export_corrections(self.root,self.sha,[self.obs()],path,attest_fictional_consent=True)
        self.assertTrue(path.is_file())
        with self.assertRaises(FileExistsError):export_corrections(self.root,self.sha,[self.obs()],path,attest_fictional_consent=True)
        (self.root/".git").mkdir()
        with self.assertRaises(PermissionError):self.prepare([self.obs()])

    def test_writer_pairs_source_binding(self):
        from dsa.writer_correction_pairs import build_writer_pairs
        p=build_writer_pairs(self.root,self.sha,[self.obs()],writer="w0",attest_fictional_consent=True)
        self.assertEqual(len(p["pairs"]),1)
        self.assertEqual(p["pairs"][0]["original"],"Hb 8.1 g/dL")
        self.assertEqual(p["pairs"][0]["reference"],"Hb 8.7 g/dL")
        self.assertEqual(p["pairs"][0]["image_sha256"],self.samples[0]["sha256"])
        self.assertFalse(p["activation_allowed"])

    def test_writer_pairs_isolation_and_ambiguity(self):
        from dsa.writer_correction_pairs import build_writer_pairs
        def build(obs,writer):
            return build_writer_pairs(self.root,self.sha,[obs],writer=writer,attest_fictional_consent=True)
        self.assertEqual(build(self.obs(),"w1")["pairs"],[])
        o=self.obs();o["predictions"]*=2
        self.assertEqual(build(o,"w0")["pairs"],[])
        with self.assertRaises(PermissionError):build(self.obs(1),"w1")

    def test_writer_pairs_consent(self):
        from dsa.writer_correction_pairs import build_writer_pairs
        with self.assertRaises(PermissionError):
            build_writer_pairs(self.root,self.sha,[self.obs()],writer="w0")
