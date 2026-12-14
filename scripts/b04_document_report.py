"""Compare completed synthetic page worker outputs; never grant clinical approval."""
import json
import os
import sys
from pathlib import Path

def main():
    from dsa.document_vision_benchmark import documents,evaluate,aggregate
    from dsa.document_vision_models import MODELS
    root=Path(sys.argv[1])
    root.mkdir(parents=True,exist_ok=True)
    expected=list(documents())
    results={}
    for engine in MODELS:
        try:
            r=json.loads((root/(engine+".json")).read_text())
            if r["engine"]!=engine or r["model"]!=MODELS[engine][0] or r["revision"]!=MODELS[engine][1] or r["model_files_sha256"]["model.safetensors"]!=MODELS[engine][2]:
                raise ValueError("MODEL_MISMATCH")
            if [(x["id"],x["sha256"],x["reference"]) for x in r["rows"]]!=[(x["id"],x["sha256"],x["reference"]) for x in expected]:
                raise ValueError("FIXTURE_MISMATCH")
            for row in r["rows"]:
                if row["status"] not in ("MEASURED","TRUNCATED","INVALID_OUTPUT"):
                    raise ValueError("INVALID_ROW_STATUS")
                row["metrics"]=evaluate(row["reference"],row["predictions"],localization_supported=engine=="florence")
            r["overall"]=aggregate(r["rows"])
            r["incomplete_pages"]=sum(x["status"]!="MEASURED" for x in r["rows"])
            r["status"]="MEASURED"
            results[engine]=r
        except (OSError,ValueError,KeyError,TypeError) as exc:
            exit_path=root/(engine+"-exit-code.txt")
            exit_code=exit_path.read_text().strip() if exit_path.is_file() else None
            reason="TIMEOUT" if exit_code=="124" else "WORKER_FAILED" if exit_code not in (None,"0") else type(exc).__name__
            results[engine]={"status":"NOT_RUN","reason":reason,"worker_exit_code":exit_code}
    matched=all(r["status"]=="MEASURED" for r in results.values())
    blockers=["INDEPENDENT_LABELED_HANDWRITING_NOT_EVALUATED","CLINICAL_FIELD_EXTRACTION_NOT_VALIDATED"]
    if not matched:blockers.append("MATCHED_INFERENCE_INCOMPLETE")
    measured=[r for r in results.values() if r["status"]=="MEASURED"]
    if any(r["incomplete_pages"] for r in measured):blockers.append("INVALID_OR_TRUNCATED_PAGES")
    if any(r["overall"]["numeric_missing"] or r["overall"]["numeric_extra"] for r in measured):blockers.append("NUMERIC_TOKEN_MISMATCHES")
    if any(r["overall"]["blank_hallucinations"] for r in measured):blockers.append("BLANK_PAGE_HALLUCINATION")
    report={"measurement":"GENERATED_FULL_PAGE_TRANSCRIPTION_ONLY","matched_comparison":matched,"results":results,
            "B04_eligible":False,"blockers":blockers,"clinical_release_allowed":False}
    (root/"comparison.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    lines=["# B04 generated full-page benchmark","","Eight generated pages, not real handwriting or clinical validation.","",
      "| Engine | Status | Exact rows | CER | WER | Missing/extra numeric tokens | Grounded exact recall | Incomplete pages | Inference seconds | Peak RSS KiB |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for e,r in results.items():
        if r["status"]!="MEASURED":
            lines.append(f"| {e} | NOT_RUN ({r['reason']}) | — | — | — | — | — | — | — | — |")
        else:
            m=r["overall"];g=m["grounded_exact_recall"]
            g="NOT_SUPPORTED" if g is None else f"{g:.2%}"
            lines.append(f"| {e} | MEASURED | {m['exact_rows']}/{m['reference_rows']} | {m['cer']:.2%} | {m['wer']:.2%} | {m['numeric_missing']}/{m['numeric_extra']} | {g} | {r['incomplete_pages']} | {r['recognition_seconds']:.3f} | {r['peak_worker_rss_kib']} |")
    lines+=["","B04 acceptance: BLOCKED.",*["- "+b for b in blockers]]
    text="\n".join(lines)+"\n"
    (root/"summary.md").write_text(text);print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as fp:fp.write(text)
    if not matched:raise SystemExit(1)
if __name__=="__main__":main()
