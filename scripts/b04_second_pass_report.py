"""Fictional benchmark report only. Never selects clinical corrections."""
import json
import os
import sys
from pathlib import Path
from copy import deepcopy
from dsa.discharge_e2e import DURATIONS
from dsa.document_vision_benchmark import evaluate
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.reread_evaluation import summarize_second_pass
from dsa.vision_metrics import iou

def require(condition):
    if not condition:
        raise ValueError("INVALID_SECOND_PASS_REPORT")

def recompute(row):
    p=row["second_pass_experiment"]
    result=p["reread"]
    require(p["source_sha256"]==row["sha256"])
    require(p["promotion_allowed"] is False and p["clinical_release_allowed"] is False)
    require(result["promotion_allowed"] is False and result["final_export_allowed"] is False and result["original_unchanged"] is True)
    primary=row["predictions"]
    candidate=deepcopy(primary)
    seen=set()
    require(len(result["regions"])<=3)
    for item in result["regions"]:
        i=item["index"]
        require(type(i) is int and 0<=i<len(primary) and i not in seen)
        seen.add(i)
        require(item["baseline"]==primary[i])
        require(type(item["tokens"]) is int and 0<=item["tokens"]<=96)
        alternative=item["alternative"]
        if alternative is None:
            require(item["state"]=="ABSTAINED")
        else:
            require(iou(primary[i]["bbox"],alternative["bbox"])>=.5)
            expected="AGREEMENT_UNVERIFIED" if alternative["text"]==primary[i]["text"] else "DISAGREEMENT_REVIEW_REQUIRED"
            require(item["state"]==expected)
            candidate[i]=alternative
    require(type(result["tokens"]) is int and result["tokens"]==sum(i["tokens"] for i in result["regions"])<=288)
    before=evaluate(row["reference"],primary,localization_supported=True)
    after=evaluate(row["reference"],candidate,localization_supported=True)
    bn=spatial_numeric_errors(row["reference"],primary)["error_count"]
    an=spatial_numeric_errors(row["reference"],candidate)["error_count"]
    require(p["baseline_grounded"]==before["grounded_exact_rows"] and p["counterfactual_metrics"]==after)
    require(p["baseline_numeric_errors"]==bn and p["counterfactual_numeric_errors"]==an)
    require(p["grounded_delta"]==after["grounded_exact_rows"]-before["grounded_exact_rows"] and p["numeric_error_delta"]==an-bn)
    return p

def main():
    root=Path(sys.argv[1])
    lines=["# Fictional second-pass counterfactual comparison",
        "Blind substitutions are hypothetical, including harmful changes. No clinical promotion.",
        "| Days | Pages | Regions | Grounded before / hypothetical | Numeric errors before / hypothetical | Disagreements | Abstentions | Tokens |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for days in DURATIONS:
        data=json.loads((root/f"e2e-{days}.json").read_text())
        require(data["complete"] is True and data["days"]==days and data["clinical_release_allowed"] is False)
        summary=summarize_second_pass([recompute(row) for row in data["rows"]])
        declared=data["second_pass_experiment"]
        require(all(declared[k]==v for k,v in summary.items()))
        s=summary
        lines.append(f"| {days} | {s['pages']} | {s['regions']} | {s['baseline_grounded']} / {s['counterfactual_grounded']} | {s['baseline_numeric_errors']} / {s['counterfactual_numeric_errors']} | {s['disagreements']} | {s['abstentions']} | {s['tokens']} |")
    out="\n".join(lines)+"\n"
    (root/"second-pass-summary.md").write_text(out)
    print(out)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(out)

if __name__=="__main__":main()
