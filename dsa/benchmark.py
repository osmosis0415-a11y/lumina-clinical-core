"""Offline benchmark of frozen clinician-reviewed reference facts.
Never publish reference files or prediction files containing patient data.
Usage: python -m dsa.benchmark reference.json predictions.json metrics.json --version V3
"""
import argparse
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

def index(rows):
    result={}
    for row in rows:
        key=(row["case"],row["id"])
        if key in result:
            raise ValueError("Duplicate benchmark key")
        result[key]=row
    return result

def equal(a,b):
    return json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)

def evaluate(reference,predictions,version):
    if reference.get("review_status")!="clinician_approved":
        raise ValueError("Reference requires clinician approval")
    expected=index(reference["facts"])
    observed=index(predictions["facts"])
    if not expected:
        raise ValueError("Empty reference")
    groups={}
    for key,row in expected.items():
        group=groups.setdefault(row["category"],{"total":0,"correct":0,"missing":0,"incorrect":0,"critical_errors":0})
        group["total"]+=1
        pred=observed.get(key)
        if pred is None:
            group["missing"]+=1
        elif equal(row["value"],pred["value"]):
            group["correct"]+=1
            continue
        else:
            group["incorrect"]+=1
        if row.get("critical",False):
            group["critical_errors"]+=1
    extra_keys=observed.keys()-expected.keys()
    extra=len(extra_keys)
    totals={k:sum(g[k] for g in groups.values()) for k in ("total","correct","missing","incorrect","critical_errors")}
    refhash=hashlib.sha256(json.dumps(reference,sort_keys=True,allow_nan=False).encode()).hexdigest()
    prediction_hash=hashlib.sha256(json.dumps(predictions,sort_keys=True,allow_nan=False).encode()).hexdigest()
    correct=totals["correct"]
    precision=correct/len(observed) if observed else 0.0
    recall=correct/len(expected)
    return {"schema":2,"scoring_method":"exact_union_v2","prediction_hash":prediction_hash,"precision":precision,"recall":recall,"f1":2*precision*recall/(precision+recall) if precision+recall else 0.0,"version":version,"reference_hash":refhash,"timestamp":datetime.now(timezone.utc).isoformat(),
            "cases":len({k[0] for k in expected}),"totals":totals,"categories":groups,
            "unexpected_predictions":extra,"accuracy":correct/(len(expected)+extra),"reference_accuracy":recall,"unexpected_case_count":len({k[0] for k in extra_keys}-{k[0] for k in expected}),"unexpected_predictions_require_review":extra>0,
            "clinical_release_allowed":False}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("reference");p.add_argument("predictions");p.add_argument("output")
    p.add_argument("--version",required=True)
    args=p.parse_args()
    def load(path): return json.loads(Path(path).read_text(encoding="utf-8"))
    result=evaluate(load(args.reference),load(args.predictions),args.version)
    Path(args.output).write_text(json.dumps(result,indent=2),encoding="utf-8")

if __name__=="__main__":
    main()
