"""Regression replay only: recorded actual synthetic OCR, no fresh model inference.

The archived prediction fixture is immutable, generated solely from fictional
development pages. The scripted reviewer is a test oracle, never a clinical user.
"""
import base64
import hashlib
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from dsa.discharge_e2e import case_pages
from dsa.source_ingestion import ingest_source
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.persistent_records import PersistentEncounterStore
from dsa.dual_extraction import extract_case
from dsa.vision_metrics import iou
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.florence_clinical import OCR_FIELD
from contracts.evidence_v2 import validate_evidence

ARCHIVE_RUN=49190191330
ARCHIVE_SHA="557958b513c294633405ece80d588a68a225d189c3d9c11c445986fcc87855dc"
FIXTURE_SHA="1aa3d85d33874fafe3eca42e198fe6bc148c2e62dcae716f2cfff5e2a157de86"
PATH=Path(__file__).parent/"fixtures/b04-e2e-49190191330.json.zlib.b64"

def load_recorded():
    compressed=base64.b64decode(PATH.read_bytes().strip(),validate=True)
    obj=zlib.decompressobj()
    raw=obj.decompress(compressed,65537)
    if not obj.eof or obj.unused_data or obj.unconsumed_tail or len(raw)>65536:
        raise ValueError("REPLAY_FIXTURE_LIMIT")
    if hashlib.sha256(raw).hexdigest()!=FIXTURE_SHA:raise ValueError("REPLAY_FIXTURE_CHANGED")
    data=json.loads(raw)
    if data["version"]!=1 or data["run"]!=ARCHIVE_RUN or data["archive_sha256"]!=ARCHIVE_SHA or set(data["cases"])!={"7","14","30"}:
        raise ValueError("REPLAY_PROVENANCE_MISMATCH")
    return data

def reconstruct(source,record,rows):
    # All archived source rows were COMPLETED, generic Florence OCR lines,
    # date_as_written=None, single page. Do not reconstruct new clinical text.
    return validate_evidence({"version":2,"extraction":{"source_sha256":source.sha256,
        "encounter_id":record.encounter,"candidates":[{"field":OCR_FIELD,"transcription":r["text"],
        "region":"Florence OCR region","date_as_written":None,"status":"UNVERIFIED"} for r in rows]},
        "anchors":[[{"page":1,"bbox":r["bbox"],"source_sha256":source.sha256}] for r in rows]})

class RecordedDischargeReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.archive=load_recorded()

    def test_actual_ocr_regression_replay_all_admissions(self):
        expected={7:(45,9,5,0),14:(74,22,18,0),30:(164,28,24,3)}
        for days in (7,14,30):
            with self.subTest(days=days),tempfile.TemporaryDirectory() as directory:
                old=self.archive["cases"][str(days)];docs=list(case_pages(days))
                self.assertEqual(len(docs),len(old["rows"]))
                self.assertEqual(old["baseline_critical"],expected[days][3])
                registry=SessionRegistry();user=registry.start("fixture-reviewer","demo",{"resident"})
                record=EncounterRecord("e2e-"+str(days),"demo",{user.user_id})
                db=Path(directory)/"record.sqlite";store=PersistentEncounterStore(db,record,registry)
                sources=[];metrics=[];numeric=0
                for doc,row in zip(docs,old["rows"]):
                    self.assertEqual((doc["id"],doc["sha256"]),(row["id"],row["sha256"]))
                    self.assertEqual(row["status"],"COMPLETED")
                    source=ingest_source(user,record,registry,doc["image"],"image/png")
                    self.assertEqual(source.sha256,row["sha256"])
                    evidence=reconstruct(source,record,row["predictions"]);sources.append((source,evidence))
                    metrics.append({"metrics":evaluate(doc["reference"],row["predictions"],localization_supported=True)})
                    numeric+=spatial_numeric_errors(doc["reference"],row["predictions"])["error_count"]
                m=aggregate(metrics)
                self.assertEqual(m["exact_rows"],expected[days][0]);self.assertEqual(m["grounded_exact_rows"],expected[days][0])
                self.assertEqual(numeric,expected[days][2])
                result=extract_case(user,record,registry,sources)
                self.assertFalse(result["promotion_allowed"]);self.assertEqual(result["review"]["status"],"REVIEW_REQUIRED")
                self.assertFalse(store.facts(user))
                proposed={p["row_id"] for group in result["proposals"].values() for p in group}
                promoted=rejected=0
                for n,((source,evidence),doc,row) in enumerate(zip(sources,docs,old["rows"])):
                    used=set();pred=row["predictions"]
                    for j,p in enumerate(pred):
                        k=next((i for i,r in enumerate(doc["reference"]) if i not in used and p["text"]==r["text"] and iou(p["bbox"],r["bbox"])>=.5),None)
                        current=store.review_prepared_source(user,source,evidence)
                        if (k is None or source.sha256+":"+str(j) not in proposed or current["document_status"]=="QUARANTINED"
                            or current["candidates"][j]["flags"]):
                            rejected+=1;continue
                        label=doc["labels"][k];date_ref=doc["reference"][1]
                        verified_date=doc["date"] if any(q["text"]==date_ref["text"] and iou(q["bbox"],date_ref["bbox"])>=.5 for q in pred) else None
                        store.promote_reviewed_source(user,source,evidence,j,expected_head=store.head(user),
                            expected_review_digest=current["review_digest"],confirmed_pages=[1],attest_read_source=True,
                            attest_ocr_values=True,fact_id=f"p{n}-r{j}",field=label["field"],value=label["value"],
                            clinical_date=verified_date,assertion="present",ocr_numeric_readback=label["readback"])
                        used.add(k);promoted+=1
                    store=PersistentEncounterStore(db,record,registry)
                    self.assertEqual(len(store.facts(user)),promoted)
                self.assertEqual((promoted,rejected),(old["scripted_promoted"],old["scripted_rejected"]))
                self.assertEqual((promoted,rejected),expected[days][:2])
                draft=store.draft(user,department="general_medicine",expected_head=store.head(user))
                readiness=store.discharge_readiness(user);check=draft["verification"]
                self.assertEqual(check["critical_count"],0,check["issues"])
                self.assertTrue(check["release_blocked"]);self.assertFalse(check["final_export_allowed"])
                self.assertEqual(readiness["status"],"BLOCKED");self.assertFalse(readiness["final_export_allowed"])
                self.assertTrue(readiness["missing_essential"])
                if days==30:
                    self.assertTrue(any(c["kind"]=="conflict" and {"p22-r3","p23-r3"}<=set(c["evidence_ids"])
                        for c in draft["document"]["claims"]))
                with self.assertRaises(PermissionError):store.approve(user,draft["version"],attest_reviewed_sources=True)
                print("RECORDED OCR REPLAY",days,"days",len(docs),"pages",promoted,"promoted",rejected,"rejected",
                      numeric,"original numerical errors",check["critical_count"],"current critical draft issues; release blocked")

if __name__=="__main__":unittest.main()
