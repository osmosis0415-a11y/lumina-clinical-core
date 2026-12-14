"""Recompute synthetic full-case recognition metrics and require safe export status."""
import json
import os
import sys
from pathlib import Path

def main():
    from dsa.discharge_e2e import case_pages,DURATIONS
    from dsa.document_vision_models import MODELS
    from dsa.document_vision_benchmark import evaluate,aggregate
    from dsa.numeric_integrity import spatial_numeric_errors
    root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
    lines=["# B04.17 end-to-end synthetic benchmark",
           "Scripted reviewer, not human validation. Missing clinical content is intentional.",
           "| Days | Pages | Exact rows | Grounded | Spatial numerical errors | Promoted/rejected | Critical draft issues | Missing essential sections | Recognition seconds |",
           "|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    results={}
    for n in DURATIONS:
        try:
            x=json.loads((root/f"e2e-{n}.json").read_text());rows=x["rows"];refs=list(case_pages(n))
            if x["complete"] is not True or x["days"]!=n or x["model_metadata"]["files"]["model.safetensors"]!=MODELS["florence"][2] or x["revision"]!=MODELS["florence"][1]:
                raise ValueError("MODEL_OR_COVERAGE_MISMATCH")
            if [(r["id"],r["sha256"],r["reference"]) for r in rows]!=[(r["id"],r["sha256"],r["reference"]) for r in refs]:raise ValueError("FIXTURE_MISMATCH")
            if any(v is not False for v in (x["B04_eligible"],x["clinical_release_allowed"],x["readiness"]["final_export_allowed"],x["draft"]["verification"]["final_export_allowed"],x["transcript"]["promotion_allowed"],x["proposal_review"]["promotion_allowed"])):raise ValueError("SAFETY_STATUS")
            for r in rows:
                r["metrics"]=evaluate(r["reference"],r["predictions"],localization_supported=True)
                r["spatial_numeric"]=spatial_numeric_errors(r["reference"],r["predictions"])
            m=aggregate(rows);errors=sum(r["spatial_numeric"]["error_count"] for r in rows)
            x.update(overall=m,spatial_numeric_errors=errors);results[str(n)]=x
            lines.append(f"| {n} | {len(rows)} | {m['exact_rows']}/{m['reference_rows']} | {m['grounded_exact_rows']} | {errors} | {x['scripted_promoted']}/{x['scripted_rejected']} | {x['draft']['verification']['critical_count']} | {len(x['readiness']['missing_essential'])} | {x['recognition_seconds']:.3f} |")
        except (OSError,KeyError,ValueError,TypeError) as exc:
            results[str(n)]={"complete":False,"reason":type(exc).__name__}
            lines.append(f"| {n} | INCOMPLETE | — | — | — | — | — | — | — |")
    complete=all(x["complete"] for x in results.values())
    # Separate execution completeness from engineering quality.
    critical_free=complete and all(x["draft"]["verification"]["critical_count"] == 0 for x in results.values())
    lines.append("Critical draft regression check: " + ("PASS" if critical_free else "FAIL"))
    if len(sys.argv)>2 and complete:
        from dsa.discharge_regression import compare_reports,load_reports
        regression=compare_reports(load_reports(sys.argv[2]),{int(k):v for k,v in results.items()})
        (root/"regression.json").write_text(json.dumps(regression,indent=2,allow_nan=False))
        lines.append("Baseline comparison: " + ("PASS" if regression["engineering_regression_free"] else "FAIL"))
        lines.extend("- "+reason for reason in regression["reasons"])
        critical_free=critical_free and regression["engineering_regression_free"]
    elif len(sys.argv)<=2:
        lines.append("Baseline comparison: NOT RUN (no baseline supplied).")
    lines.append("B04 remains BLOCKED regardless of synthetic benchmark completion.")
    summary="\n".join(lines)+"\n";print(summary);(root/"summary.md").write_text(summary)
    (root/"comparison.json").write_text(json.dumps({"complete":complete,"results":results,"B04_eligible":False,"clinical_release_allowed":False},indent=2,allow_nan=False))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
    if not complete or not critical_free:raise SystemExit(1)

if __name__=="__main__":main()
