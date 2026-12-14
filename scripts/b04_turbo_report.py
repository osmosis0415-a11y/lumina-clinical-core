"""Synthetic Turbo comparison; fail on incomplete or changed outputs."""
import json
import os
import sys
from pathlib import Path

def main():
    from dsa.document_vision_benchmark import documents,evaluate,aggregate
    from dsa.document_vision_models import MODELS
    from dsa.numeric_integrity import spatial_numeric_errors
    root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
    refs=list(documents());results={}
    lines=["# B04 Turbo actual CPU benchmark","Generated fixtures only; cache hits are not fresh inference.",
           "| Threads | Exact rows | Grounded rows | Numeric errors | Uncached seconds | Cache median ms | Two concurrent seconds | Peak RSS KiB |",
           "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for threads in (1,2):
        try:
            x=json.loads((root/f"turbo-{threads}.json").read_text());rows=x["rows"]
            if x["cpu_threads"]!=threads or x["model_metadata"]["cpu_threads"]!=threads or x["model_metadata"]["files"]["model.safetensors"]!=MODELS["florence"][2]:raise ValueError("MODEL_MISMATCH")
            if [(r["id"],r["sha256"],r["reference"]) for r in rows]!=[(r["id"],r["sha256"],r["reference"]) for r in refs]:raise ValueError("FIXTURE_MISMATCH")
            if x["clinical_release_allowed"] is not False or x["B04_eligible"] is not False:raise ValueError("INVALID_SAFETY_STATUS")
            for row in rows:
                row["metrics"]=evaluate(row["reference"],row["predictions"],localization_supported=True)
                row["spatial_numeric"]=spatial_numeric_errors(row["reference"],row["predictions"])
            m=aggregate(rows);errors=sum(r["spatial_numeric"]["error_count"] for r in rows)
            x.update(overall=m,spatial_numeric_errors=errors);results[str(threads)]=x
            cache=x["cached_completed_median_seconds"]
            cache_ms=f"{1000*cache:.2f}" if cache is not None else "N/A"
            lines.append(f"| {threads} | {m['exact_rows']}/{m['reference_rows']} | {m['grounded_exact_rows']} | {errors} | {x['uncached_seconds']:.3f} | {cache_ms} | {x['concurrent_two_documents_seconds']:.3f} | {x['peak_rss_kib']} |")
        except (OSError,ValueError,KeyError,TypeError) as exc:
            results[str(threads)]={"incomplete":True,"reason":type(exc).__name__}
            lines.append(f"| {threads} | INCOMPLETE | — | — | — | — | — | — |")
    complete=all("rows" in x for x in results.values());parity=False
    if complete:
        a,b=results["1"],results["2"]
        parity=(a["model_metadata"]["files"]==b["model_metadata"]["files"] and a["model_metadata"]["versions"]==b["model_metadata"]["versions"] and
                [(r["status"],r["predictions"],r["tokens"]) for r in a["rows"]]==[(r["status"],r["predictions"],r["tokens"]) for r in b["rows"]])
        lines.append("Exact output and model/runtime parity: "+("PASS" if parity else "FAIL; do not adopt faster configuration"))
    lines.append("B04 acceptance BLOCKED: independent handwriting validation outstanding.")
    summary="\n".join(lines)+"\n";print(summary);(root/"summary.md").write_text(summary)
    (root/"comparison.json").write_text(json.dumps({"complete":complete,"parity":parity,"results":results,"B04_eligible":False,"clinical_release_allowed":False},indent=2,allow_nan=False))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
    if not complete or not parity:raise SystemExit(1)

if __name__=="__main__":main()
