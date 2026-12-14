"""B04.18: locally supervised fictional handwriting evaluation.
References are separated from recognition input; no real patient data.
Use private local directories outside the repository, never Actions artifacts.
The evaluator does not establish independent clinical approval.
"""
import argparse
import hashlib
import io
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path
from PIL import Image
from dsa.handwriting_validation import load_manifest,score_heldout
from dsa.document_vision_benchmark import aggregate
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
from dsa.turbo_engine import TurboAdapter
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.source_ingestion import ingest_source

PIPELINE="B04.18-frozen-florence-v1"
HEX=re.compile(r"[a-f0-9]{64}")
OPAQUE=re.compile(r"[A-Za-z0-9_-]{1,64}")

def _hash(raw):return hashlib.sha256(raw).hexdigest()
def _json(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def _write(path,obj):
    path=Path(path)
    # Exclusive creation: no silent overwrite or resuming with altered inputs.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(_json(obj))

def _read(path,digest,limit):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:raise ValueError("INVALID_FROZEN_FILE")
    raw=path.read_bytes()
    if not isinstance(digest,str) or not HEX.fullmatch(digest) or _hash(raw)!=digest:raise ValueError("FROZEN_DIGEST_MISMATCH")
    return json.loads(raw)

def make_plan(directory,manifest_digest):
    m=load_manifest(directory,manifest_digest)
    samples=[{k:r[k] for k in ("id","file","sha256")} for r in m["samples"] if r["split"]=="heldout"]
    if not samples:raise ValueError("NO_HELDOUT_SAMPLES")
    return {"version":1,"fictional_only":True,"pipeline":PIPELINE,"manifest_sha256":manifest_digest,
        "model":MODEL_ID,"revision":MODEL_REVISION,"cpu_threads":2,"max_tokens":512,"samples":samples}

def validate_plan(plan):
    keys={"version","fictional_only","pipeline","manifest_sha256","model","revision","cpu_threads","max_tokens","samples"}
    if not isinstance(plan,dict) or set(plan)!=keys or type(plan["version"]) is not int or plan["version"]!=1 or plan["fictional_only"] is not True:
        raise ValueError("INVALID_BLIND_PLAN")
    if (plan["pipeline"],plan["model"],plan["revision"],plan["cpu_threads"],plan["max_tokens"])!=(PIPELINE,MODEL_ID,MODEL_REVISION,2,512):
        raise ValueError("PIPELINE_MISMATCH")
    if not isinstance(plan["manifest_sha256"],str) or not HEX.fullmatch(plan["manifest_sha256"]):raise ValueError("INVALID_MANIFEST_DIGEST")
    samples=plan["samples"]
    if not isinstance(samples,list) or not 1<=len(samples)<=200:raise ValueError("SAMPLE_LIMIT")
    ids=set();hashes=set()
    for s in samples:
        if not isinstance(s,dict) or set(s)!={"id","file","sha256"}:raise ValueError("REFERENCE_DATA_IN_BLIND_PLAN")
        if not isinstance(s["id"],str) or not OPAQUE.fullmatch(s["id"]) or not isinstance(s["file"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.png",s["file"]) or not isinstance(s["sha256"],str) or not HEX.fullmatch(s["sha256"]):
            raise ValueError("INVALID_SAMPLE_BINDING")
        if s["id"] in ids or s["sha256"] in hashes:raise ValueError("DUPLICATE_SAMPLE")
        ids.add(s["id"]);hashes.add(s["sha256"])
    return plan

def read_pixels(root,sample):
    p=Path(root)/sample["file"]
    if p.is_symlink() or not p.is_file() or p.stat().st_size>12*1024**2:raise ValueError("INVALID_SAMPLE_IMAGE")
    raw=p.read_bytes()
    if _hash(raw)!=sample["sha256"]:raise ValueError("IMAGE_DIGEST_MISMATCH")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="PNG" or im.width*im.height>24_000_000 or getattr(im,"n_frames",1)!=1:raise ValueError("IMAGE_LIMIT")
        # Pillow PNG metadata access may load image data, invalidating verify().
        # Verify on the original open; inspect orientation on a fresh handle.
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        if im.getexif().get(274,1)!=1:raise ValueError("ORIENTATION_MUST_BE_NORMALIZED")
    return raw

def recognize_plan(root,plan,plan_digest,model_directory,output_directory):
    validate_plan(plan)
    if _hash(_json(plan))!=plan_digest:raise ValueError("NONCANONICAL_OR_CHANGED_PLAN")
    output=Path(output_directory);output.mkdir(mode=0o700,parents=False,exist_ok=False)
    # Verify all bindings before loading or invoking the model.
    for s in plan["samples"]:read_pixels(root,s)
    adapter=TurboAdapter.from_local_model(model_directory,cpu_threads=2,cache_entries=0)
    rows={}
    with tempfile.TemporaryDirectory() as tmp:
        registry=SessionRegistry();user=registry.start("local-evaluator","fictional",{"resident"})
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limits=Limits(len(plan["samples"]),512*len(plan["samples"]),1)
        cfg=GatewayConfig(routes={"local":route},institution_limits={("fictional",p):limits for p in ("day","month")},
            user_limits={("fictional",user.user_id,p):limits for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(Path(tmp)/"usage.sqlite")),cfg,registry,adapter,availability=lambda r:True)
        for i,s in enumerate(plan["samples"]):
            start=time.perf_counter();record=EncounterRecord("sample-"+str(i),"fictional",{user.user_id})
            source=ingest_source(user,record,registry,read_pixels(root,s),"image/png")
            answer=gateway.extract(user,record,job_id="job-"+str(i),idempotency_key="key-"+str(i),
                source_sha256=source.sha256,pages=1,max_tokens=512,source=source,route="local")
            result=answer.get("result");pred=[]
            if result and result["evidence"]:
                evidence=result["evidence"]
                pred=[{"text":c["transcription"],"bbox":g[0]["bbox"]} for c,g in zip(evidence["extraction"]["candidates"],evidence["anchors"])]
            row={"sha256":source.sha256,"predictions":pred,"status":answer["state"],"seconds":time.perf_counter()-start}
            rows[s["id"]]=row
            _write(output/("sample-"+str(i)+".json"),row)
    report={"plan_sha256":plan_digest,"manifest_sha256":plan["manifest_sha256"],"pipeline":PIPELINE,
        "model_metadata":adapter.model_metadata,"samples":rows,"complete":len(rows)==len(plan["samples"]),
        "clinical_release_allowed":False,"B04_eligible":False}
    _write(output/"predictions.json",report)
    return report

def score_report(directory,manifest_digest,plan,report,plan_digest):
    expected=make_plan(directory,manifest_digest)
    if _json(expected)!=_json(plan) or _hash(_json(plan))!=plan_digest:raise ValueError("PLAN_REFERENCE_MISMATCH")
    if report["plan_sha256"]!=plan_digest or report["manifest_sha256"]!=manifest_digest or report["pipeline"]!=PIPELINE or report["complete"] is not True:
        raise ValueError("INCOMPLETE_OR_FOREIGN_REPORT")
    from dsa.document_vision_models import MODELS
    metadata=report["model_metadata"]
    if metadata["files"]["model.safetensors"]!=MODELS["florence"][2] or metadata["cpu_threads"]!=2:
        raise ValueError("MODEL_MISMATCH")
    if report["B04_eligible"] is not False or report["clinical_release_allowed"] is not False:raise ValueError("RELEASE_STATUS")
    samples=report["samples"]
    if set(samples)!={s["id"] for s in plan["samples"]}:raise ValueError("INCOMPLETE_REPORT")
    for v in samples.values():
        if v["status"] not in ("COMPLETED","ABSTAINED","UNKNOWN","FAILED","UNAVAILABLE","CANCELLED","RETRY_PENDING"):
            raise ValueError("INVALID_RESULT_STATUS")
        if v["status"]!="COMPLETED" and v["predictions"]:raise ValueError("FAILED_PAGE_WITH_PREDICTIONS")
        if v["status"]=="COMPLETED" and not v["predictions"]:raise ValueError("EMPTY_COMPLETED_PAGE")
        if type(v["seconds"]) not in (int,float) or not math.isfinite(v["seconds"]) or v["seconds"]<0:raise ValueError("INVALID_TIMING")
    m=load_manifest(directory,manifest_digest)
    score=score_heldout(m,{k:{a:v[a] for a in ("sha256","predictions")} for k,v in samples.items()})
    score["strata"]={s:aggregate([r for r in score["rows"] if r["stratum"]==s]) for s in sorted({r["stratum"] for r in score["rows"]})}
    score["status_counts"]={s:sum(v["status"]==s for v in samples.values()) for s in sorted({v["status"] for v in samples.values()})}
    score["inference_complete"]=all(v["status"] in ("COMPLETED","ABSTAINED") for v in samples.values())
    score["recognition_seconds"]=sum(v["seconds"] for v in samples.values())
    score["clinical_release_allowed"]=False
    return score

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("freeze");a.add_argument("reference_directory");a.add_argument("manifest_sha256");a.add_argument("plan")
    a=sub.add_parser("recognize");a.add_argument("image_directory");a.add_argument("plan");a.add_argument("plan_sha256");a.add_argument("model_directory");a.add_argument("output_directory")
    a=sub.add_parser("score");a.add_argument("reference_directory");a.add_argument("manifest_sha256");a.add_argument("plan");a.add_argument("plan_sha256");a.add_argument("predictions");a.add_argument("predictions_sha256");a.add_argument("output")
    a=p.parse_args()
    if a.command=="freeze":
        plan=make_plan(a.reference_directory,a.manifest_sha256);_write(a.plan,plan);print(_hash(_json(plan)))
    elif a.command=="recognize":
        plan=_read(a.plan,a.plan_sha256,2*1024**2)
        report=recognize_plan(a.image_directory,plan,a.plan_sha256,a.model_directory,a.output_directory)
        print(_hash(_json(report)))
    else:
        plan=_read(a.plan,a.plan_sha256,2*1024**2);report=_read(a.predictions,a.predictions_sha256,32*1024**2)
        score=score_report(a.reference_directory,a.manifest_sha256,plan,report,a.plan_sha256)
        _write(a.output,score);print("Scored; B04 acceptance remains blocked.")

if __name__=="__main__":main()
