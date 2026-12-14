"""Synthetic benchmark report validation; cannot authorize clinical use."""
import json
import os
import sys
from pathlib import Path

def main():
    from dsa.longitudinal_vision import pages,DURATIONS
    from dsa.document_vision_benchmark import evaluate,aggregate
    from dsa.numeric_integrity import spatial_numeric_errors
    from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
    from dsa.document_vision_models import MODELS
    root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
    results={}
    lines=["# B04 longitudinal synthetic recognition benchmark",
           "Generated strokes only. Scripted review is not independent human validation.",
           "| Days | Completed pages | Exact rows | Grounded rows | CER | Spatial numeric errors | Scripted promoted/rejected | Inference + gateway seconds |",
           "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n in DURATIONS:
        expected=list(pages(n))
        try:
            data=json.loads((root/f"longitudinal-{n}.json").read_text())
            if data["complete"] is not True or data["days"]!=n or data["model"]!=MODEL_ID or data["revision"]!=MODEL_REVISION or data["model_files_sha256"]["model.safetensors"]!=MODELS["florence"][2]:
                raise ValueError("MODEL_OR_COMPLETION_MISMATCH")
            rows=data["rows"]
            if [(x["day"],x["date"],x["sha256"],x["reference"]) for x in rows]!=[(x["day"],x["date"],x["sha256"],x["reference"]) for x in expected]:
                raise ValueError("FIXTURE_MISMATCH")
            if data["restart_verified"] is not True or data["draft_export_allowed"] is not False or data["B04_eligible"] is not False:
                raise ValueError("INVALID_SAFETY_STATUS")
            for row in rows:
                if row["status"] not in ("COMPLETED","ABSTAINED","UNKNOWN"):raise ValueError("INVALID_RESULT")
                row["metrics"]=evaluate(row["reference"],row["predictions"],localization_supported=True)
                row["spatial_numeric"]=spatial_numeric_errors(row["reference"],row["predictions"])
            m=aggregate(rows);errors=sum(x["spatial_numeric"]["error_count"] for x in rows)
            data.update(overall=m,spatial_numeric_error_count=errors)
            results[str(n)]=data
            lines.append(f"| {n} | {len(rows)} | {m['exact_rows']}/{m['reference_rows']} | {m['grounded_exact_rows']} | {m['cer']:.2%} | {errors} | {data['scripted_promoted']}/{data['scripted_rejected']} | {data['seconds']:.3f} |")
        except (ValueError,OSError,KeyError,TypeError) as exc:
            results[str(n)]={"complete":False,"reason":type(exc).__name__}
            lines.append(f"| {n} | INCOMPLETE | — | — | — | — | — | — |")
    complete=all(x["complete"] for x in results.values())
    (root/"comparison.json").write_text(json.dumps({"complete":complete,"results":results,"B04_eligible":False,"clinical_release_allowed":False},indent=2,allow_nan=False))
    lines.extend(["","B04 acceptance BLOCKED: no independent representative handwriting corpus or clinical validation."])
    summary="\n".join(lines)+"\n";(root/"summary.md").write_text(summary);print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
    if not complete:raise SystemExit(1)
if __name__=="__main__":main()
