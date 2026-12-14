"""Local-only human-written fictional sample protocol. No sample corpus bundled.
Manifest declarations are attestations, not proof of independence or consent.
No network, no auto release, no training on held-out samples.
"""
import hashlib
import json
import re
from pathlib import Path
from PIL import Image
from dsa.document_vision_benchmark import _box_valid,evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors

def load_manifest(directory,expected_digest):
    root=Path(directory).resolve();path=root/"manifest.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size>2*1024**2:raise ValueError("INVALID_MANIFEST")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_digest:raise ValueError("MANIFEST_NOT_FROZEN")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or set(obj)!={"version","fictional_only","no_patient_data","samples"} or type(obj["version"]) is not int or obj["version"]!=1 or obj["fictional_only"] is not True or obj["no_patient_data"] is not True:
        raise ValueError("FICTIONAL_ONLY_REQUIRED")
    rows=obj["samples"]
    if not isinstance(rows,list) or not 1<=len(rows)<=200:raise ValueError("SAMPLE_LIMIT")
    ids=set();hashes=set();writers={}
    required={"id","file","sha256","writer","split","transcriber_a","transcriber_b","adjudicator","reference","stratum"}
    opaque=lambda s:isinstance(s,str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}",s))
    for row in rows:
        if not isinstance(row,dict) or set(row)!=required:raise ValueError("INVALID_SAMPLE")
        for k in ("id","writer","transcriber_a","transcriber_b","adjudicator"):
            if not opaque(row[k]):raise ValueError("INVALID_PSEUDONYM")
        if len({row[k] for k in ("writer","transcriber_a","transcriber_b","adjudicator")})!=4:raise ValueError("INDEPENDENT_ROLES_REQUIRED")
        if row["split"] not in ("development","heldout") or row["stratum"] not in ("cursive","mixed","table","degraded","blank"):
            raise ValueError("INVALID_STRATUM")
        if row["writer"] in writers and writers[row["writer"]]!=row["split"]:raise ValueError("WRITER_SPLIT_LEAKAGE")
        writers[row["writer"]]=row["split"]
        if not isinstance(row["sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",row["sha256"]):raise ValueError("INVALID_IMAGE_DIGEST")
        if row["id"] in ids or row["sha256"] in hashes:raise ValueError("DUPLICATE_SAMPLE")
        ids.add(row["id"]);hashes.add(row["sha256"])
        if not isinstance(row["file"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.png",row["file"]):raise ValueError("INVALID_FILENAME")
        image=root/row["file"]
        if image.is_symlink() or not image.is_file() or image.stat().st_size>12*1024**2:raise ValueError("INVALID_IMAGE")
        data=image.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row["sha256"]:raise ValueError("IMAGE_DIGEST_MISMATCH")
        with Image.open(image) as im:
            if im.format!="PNG" or im.width*im.height>24_000_000 or getattr(im,"n_frames",1)!=1:raise ValueError("IMAGE_LIMIT")
            im.verify()
        ref=row["reference"]
        if not isinstance(ref,list) or len(ref)>200 or (not ref and row["stratum"]!="blank") or (ref and row["stratum"]=="blank"):raise ValueError("INVALID_REFERENCE")
        for a in ref:
            if not isinstance(a,dict) or set(a)!={"text","bbox"} or not isinstance(a["text"],str) or not a["text"].strip() or len(a["text"])>4000 or not _box_valid(a["bbox"]):
                raise ValueError("INVALID_REFERENCE_ROW")
        if sum(len(a["text"]) for a in ref)>6000:raise ValueError("REFERENCE_TEXT_LIMIT")
    return obj

def coverage(manifest):
    held=[x for x in manifest["samples"] if x["split"]=="heldout"]
    strata={k:sum(x["stratum"]==k for x in held) for k in ("cursive","mixed","table","degraded","blank")}
    writers=len({x["writer"] for x in held})
    # Proposed engineering floor, not a statistical or clinical release guarantee.
    return {"heldout_pages":len(held),"heldout_writers":writers,"strata":strata,
            "proposed_coverage_met":len(held)>=60 and writers>=10 and all(n>=5 for n in strata.values()),
            "independence_verified":False,"clinical_release_allowed":False}

def score_heldout(manifest,predictions):
    held=[r for r in manifest["samples"] if r["split"]=="heldout"]
    if not held or set(predictions)!={r["id"] for r in held}:raise ValueError("COMPLETE_HELDOUT_PREDICTIONS_REQUIRED")
    rows=[]
    for r in held:
        p=predictions[r["id"]]
        if set(p)!={"sha256","predictions"} or p["sha256"]!=r["sha256"]:raise ValueError("PREDICTION_SOURCE_MISMATCH")
        pred=p["predictions"]
        if not isinstance(pred,list) or len(pred)>200 or any(not isinstance(x,dict) or not isinstance(x.get("text"),str) for x in pred):raise ValueError("INVALID_PREDICTIONS")
        a=sum(len(x["text"])+1 for x in r["reference"]);b=sum(len(x["text"])+1 for x in pred)
        if b>6000 or a*b>20_000_000:raise ValueError("SCORING_WORK_LIMIT")
        m=evaluate(r["reference"],pred,localization_supported=True)
        rows.append({"id":r["id"],"stratum":r["stratum"],"metrics":m,"spatial_numeric":spatial_numeric_errors(r["reference"],pred)})
    return {"rows":rows,"overall":aggregate(rows),"coverage":coverage(manifest),
            "spatial_numeric_error_count":sum(r["spatial_numeric"]["error_count"] for r in rows),
            "B04_eligible":False}
