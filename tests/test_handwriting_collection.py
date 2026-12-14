import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from dsa.handwriting_collection import collection_plan,assemble
from dsa.handwriting_validation import load_manifest

class CollectionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.tasks=collection_plan()["tasks"][:2]
        self.roles=["R-A","R-B","R-C"]
        for i,t in enumerate(self.tasks):
            im=Image.new("RGB",(100,100),"white");im.putpixel((10+i,10),(0,0,0))
            p=self.root/t["file"];im.save(p)
            digest=hashlib.sha256(p.read_bytes()).hexdigest()
            row={"text":"FICTIONAL","bbox":[.1,.1,.2,.2]}
            base={"version":1,"sample_id":t["id"],"image_sha256":digest,"fictional_only":True,"rows":[row]}
            paths=[self.root/f"{t['id']}.{s}.json" for s in ("a","b","adjudicated")]
            for role,person,path in zip(("transcriber_a","transcriber_b"),self.roles,paths):
                path.write_text(json.dumps(dict(base,annotator=person,role=role)))
            paths[2].write_text(json.dumps(dict(base,annotator=self.roles[2],role="adjudicator",
                annotation_a_sha256=hashlib.sha256(paths[0].read_bytes()).hexdigest(),
                annotation_b_sha256=hashlib.sha256(paths[1].read_bytes()).hexdigest(),resolution_note="")))
    def assemble_small(self,**kw):
        with patch("dsa.handwriting_collection.collection_plan",return_value={"tasks":self.tasks}):
            return assemble(self.root,**kw)
    def change(self,sid,suffix,**kw):
        p=self.root/f"{sid}.{suffix}.json";a=json.loads(p.read_text());a.update(kw);p.write_text(json.dumps(a))
        if suffix in ("a","b"):
            self.change(sid,"adjudicated",**{f"annotation_{suffix}_sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
    def test_assignment_coverage_and_no_writer_leak(self):
        tasks=collection_plan()["tasks"];self.assertEqual(len(tasks),72)
        held=[t for t in tasks if t["split"]=="heldout"];dev=[t for t in tasks if t["split"]=="development"]
        self.assertEqual(len(held),60);self.assertEqual(len(dev),12)
        self.assertEqual(len({t["writer"] for t in held}),10)
        self.assertFalse({t["writer"] for t in held}&{t["writer"] for t in dev})
        self.assertEqual(len({t["id"] for t in tasks}),72)
        for stratum in ("cursive","mixed","table","degraded","blank"):
            self.assertGreaterEqual(sum(t["stratum"]==stratum for t in held),5)
    def test_consent_required(self):
        with self.assertRaises(PermissionError):self.assemble_small()
        self.assertFalse((self.root/"manifest.json").exists())
    def test_valid_collection_frozen_once(self):
        result=self.assemble_small(attest_fictional_consent=True)
        m=load_manifest(self.root,result["manifest_sha256"])
        self.assertEqual(len(m["samples"]),2);self.assertFalse(result["coverage"]["proposed_coverage_met"])
        self.assertFalse(result["coverage"]["independence_verified"])
        with self.assertRaises(FileExistsError):self.assemble_small(attest_fictional_consent=True)
    def test_wrong_annotation_digest_rejected(self):
        self.change(self.tasks[0]["id"],"adjudicated",annotation_a_sha256="0"*64)
        with self.assertRaisesRegex(ValueError,"BINDING_MISMATCH"):self.assemble_small(attest_fictional_consent=True)
        self.assertFalse((self.root/"manifest.json").exists())
    def test_cross_role_overlap_rejected(self):
        self.change(self.tasks[1]["id"],"a",annotator="R-B")
        self.change(self.tasks[1]["id"],"b",annotator="R-A")
        with self.assertRaisesRegex(ValueError,"COLLECTION_ROLE_OVERLAP"):self.assemble_small(attest_fictional_consent=True)
    def test_disagreement_needs_adjudication_reason(self):
        self.change(self.tasks[0]["id"],"b",rows=[{"text":"DIFFERENT","bbox":[.1,.1,.2,.2]}])
        with self.assertRaisesRegex(ValueError,"DISAGREEMENT_REQUIRES_RESOLUTION"):self.assemble_small(attest_fictional_consent=True)
        self.change(self.tasks[0]["id"],"adjudicated",resolution_note="Checked visible fictional text.")
        self.assemble_small(attest_fictional_consent=True)
    def test_repository_storage_refused(self):
        (self.root/".git").mkdir()
        with self.assertRaisesRegex(PermissionError,"OUTSIDE_REPOSITORY"):self.assemble_small(attest_fictional_consent=True)
    def test_writer_cannot_annotate(self):
        t=self.tasks[0];self.change(t["id"],"a",annotator=t["writer"])
        with self.assertRaisesRegex(ValueError,"INDEPENDENT_ROLE_REQUIRED"):self.assemble_small(attest_fictional_consent=True)
