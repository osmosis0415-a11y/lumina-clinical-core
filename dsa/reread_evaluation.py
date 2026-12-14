"""Fictional benchmark only. Reference labels are used after inference.
Blind replacement is a counterfactual metric, never a clinical decision.
"""
from copy import deepcopy
from hashlib import sha256
from dsa.targeted_reread import reread
from dsa.document_vision_benchmark import evaluate
from dsa.numeric_integrity import spatial_numeric_errors

def evaluate_second_pass(raw, predictions, recognize, reference):
    original=deepcopy(predictions)
    result=reread(raw,deepcopy(original),recognize)
    hypothetical=deepcopy(original)
    for item in result["regions"]:
        if item["alternative"] is not None:
            hypothetical[item["index"]]=deepcopy(item["alternative"])
    before=evaluate(reference,original,localization_supported=True)
    after=evaluate(reference,hypothetical,localization_supported=True)
    numeric_before=spatial_numeric_errors(reference,original)["error_count"]
    numeric_after=spatial_numeric_errors(reference,hypothetical)["error_count"]
    return {"source_sha256":sha256(raw).hexdigest(),"reread":result,
        "counterfactual_metrics":after,"baseline_grounded":before["grounded_exact_rows"],
        "baseline_numeric_errors":numeric_before,"counterfactual_numeric_errors":numeric_after,
        "grounded_delta":after["grounded_exact_rows"]-before["grounded_exact_rows"],
        "numeric_error_delta":numeric_after-numeric_before,
        "promotion_allowed":False,"clinical_release_allowed":False}

def summarize_second_pass(pages):
    return {"pages":len(pages),"regions":sum(len(p["reread"]["regions"]) for p in pages),
        "tokens":sum(p["reread"]["tokens"] for p in pages),
        "disagreements":sum(x["state"]=="DISAGREEMENT_REVIEW_REQUIRED" for p in pages for x in p["reread"]["regions"]),
        "abstentions":sum(x["state"]=="ABSTAINED" for p in pages for x in p["reread"]["regions"]),
        "baseline_grounded":sum(p["baseline_grounded"] for p in pages),
        "counterfactual_grounded":sum(p["counterfactual_metrics"]["grounded_exact_rows"] for p in pages),
        "baseline_numeric_errors":sum(p["baseline_numeric_errors"] for p in pages),
        "counterfactual_numeric_errors":sum(p["counterfactual_numeric_errors"] for p in pages),
        "promotion_allowed":False,"clinical_release_allowed":False}
