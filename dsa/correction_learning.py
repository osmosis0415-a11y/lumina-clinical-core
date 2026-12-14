"""Offline correction-to-supervision preparation. Fictional development only.

No automatic learning from live clinical records. The independently adjudicated
reference is authoritative; a proposed correction never edits the reference.
"""
import hashlib
import re
from pathlib import Path
from dsa.handwriting_validation import load_manifest
from dsa.handwriting_evaluation import read_pixels,_json,_write
from dsa.document_vision_benchmark import _box_valid
from dsa.florence_finetune import target

HEX=re.compile(r"[a-f0-9]{64}")
OPAQUE=re.compile(r"[A-Za-z0-9_-]{1,64}")

def digest(value):
    return hashlib.sha256(_json(value)).hexdigest()

def private_path(path):
    p=Path(path).resolve()
    if any((d/".git").exists() for d in (p,*p.parents)):
        raise PermissionError("LEARNING_DATA_OUTSIDE_REPOSITORY")
    return p

def prepare_corrections(directory,manifest_sha256,observations,*,attest_fictional_consent=False):
    """Pair actual observed OCR rows with independently frozen dev references.

    Observations are untrusted predictions, not labels. Only an exact
    source-bound reference row can become a supervision target. Missing
    detections are retained. False positive rows remain separate review items.
    """
    if attest_fictional_consent is not True:raise PermissionError("FICTIONAL_CONSENT_REQUIRED")
    root=private_path(directory);manifest=load_manifest(root,manifest_sha256)
    if not isinstance(observations,list) or len(observations)>12:raise ValueError("DEVELOPMENT_LIMIT")
    dev={s["id"]:s for s in manifest["samples"] if s["split"]=="development"}
    seen=set();out=[]
    for obs in observations:
        if not isinstance(obs,dict) or set(obs)!={"sample_id","image_sha256","model_revision","predictions"}:
            raise ValueError("INVALID_OBSERVATION")
        sid=obs["sample_id"]
        if not isinstance(sid,str) or sid not in dev:raise PermissionError("DEVELOPMENT_SAMPLE_REQUIRED")
        if sid in seen:raise ValueError("DUPLICATE_OBSERVATION")
        seen.add(sid);sample=dev[sid]
        if obs["image_sha256"]!=sample["sha256"]:raise ValueError("IMAGE_BINDING_MISMATCH")
        if not isinstance(obs["model_revision"],str) or not HEX.fullmatch(obs["model_revision"].ljust(64,"0")) or len(obs["model_revision"]) not in (40,64):
            raise ValueError("MODEL_REVISION_REQUIRED")
        read_pixels(root,sample)
        pred=obs["predictions"]
        if not isinstance(pred,list) or len(pred)>200:raise ValueError("PREDICTION_LIMIT")
        for p in pred:
            if not isinstance(p,dict) or set(p)!={"text","bbox"} or not isinstance(p["text"],str) or not p["text"].strip() or len(p["text"])>4000 or not _box_valid(p["bbox"]):
                raise ValueError("INVALID_PREDICTION")
        if sum(len(p["text"]) for p in pred)>6000:raise ValueError("PREDICTION_TEXT_LIMIT")
        ref=sample["reference"];matches=[];used=set()
        # Exact geometry matching is deliberately conservative. Overlapping
        # but nonidentical boxes require a human mapping in a future tool.
        for i,r in enumerate(ref):
            indexes=[j for j,p in enumerate(pred) if p["bbox"]==r["bbox"]]
            if len(indexes)==1 and indexes[0] not in used and sum(x["bbox"]==r["bbox"] for x in ref)==1:
                j=indexes[0];used.add(j)
                state="MATCH" if pred[j]["text"]==r["text"] else "TEXT_CORRECTION"
                matches.append({"reference_index":i,"prediction_index":j,"state":state})
            else:matches.append({"reference_index":i,"prediction_index":None,"state":"MISSING_OR_AMBIGUOUS_REGION"})
        training_target=None;state="REVIEW_ONLY"
        if ref:
            try:training_target=target(ref);state="SUPERVISION_PREPARED"
            except ValueError:state="UNSUPPORTED_TARGET_REVIEW"
        out.append({"sample_id":sid,"image_sha256":sample["sha256"],"writer":sample["writer"],
                    "model_revision":obs["model_revision"],"observation_digest":digest(obs),
                    "reference_digest":digest(ref),"matches":matches,
                    "unmatched_predictions":[j for j in range(len(pred)) if j not in used],
                    "reference":ref,"target":training_target,"status":state})
    result={"version":1,"manifest_sha256":manifest_sha256,"records":out,
            "development_only":True,"fictional_only":True,"independence_verified":False,
            "automatic_training":False,"activation_allowed":False,"B04_eligible":False}
    result["packet_digest"]=digest(result)
    return result

def export_corrections(directory,manifest_sha256,observations,output,*,attest_fictional_consent=False):
    output=private_path(output)
    result=prepare_corrections(directory,manifest_sha256,observations,attest_fictional_consent=attest_fictional_consent)
    _write(output,result)
    return result
