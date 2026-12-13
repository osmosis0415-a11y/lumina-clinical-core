"""Report actual measured outputs only. No clinical release or automatic gate approval."""
import json
import sys
from pathlib import Path
from dsa.trocr_comparison import same_fixtures, score
from dsa.local_ocr_benchmark import LINES, fixture
import hashlib

def load_worker(root, engine):
    try:
        data=json.loads((root/(engine+".json")).read_text())
        expected=[(hashlib.sha256(fixture(ref,100+i,degraded)).hexdigest(),ref,degraded)
                  for degraded in (False,True) for i,ref in enumerate(LINES)]
        if data["engine"]!=engine or [(r["sha256"],r["reference"],r["degraded"]) for r in data["rows"]]!=expected:
            raise ValueError("FIXTURE_MISMATCH")
        data["overall"]=score(data["rows"])
        return {"status":"MEASURED",**data}
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return {"status":"NOT_RUN","reason":type(exc).__name__}

def main():
    root=Path(sys.argv[1])
    root.mkdir(parents=True,exist_ok=True)
    results={e:load_worker(root,e) for e in ("tesseract","trocr")}
    both=all(r["status"]=="MEASURED" for r in results.values())
    matched=both and same_fixtures(results["tesseract"],results["trocr"])
    blockers=["INDEPENDENT_LABELED_HANDWRITING_NOT_EVALUATED","FULL_PAGE_CLINICAL_EXTRACTION_NOT_VALIDATED"]
    if not matched: blockers.append("MATCHED_REAL_INFERENCE_NOT_ESTABLISHED")
    if matched and results["trocr"]["overall"]["numeric_error_lines"]: blockers.append("TROCR_NUMERIC_ERRORS")
    report={"measurement":"SYNTHETIC_LINE_RECOGNITION_ONLY","matched_comparison":matched,
            "results":results,"B04_eligible":False,"blockers":blockers,
            "clinical_release_allowed":False}
    (root/"comparison.json").write_text(json.dumps(report,indent=2))
    lines=["# B04 actual local recognition benchmark","","Synthetic block-letter lines only; not clinical validation.","",
           "| Engine | Status | Exact | CER | WER | Numeric error lines | Seconds | Worker peak RSS KiB | Child peak RSS KiB |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for e,r in results.items():
        if r["status"]!="MEASURED":
            lines.append(f"| {e} | NOT_RUN | — | — | — | — | — | — | — |")
        else:
            m=r["overall"]
            lines.append(f"| {e} | MEASURED | {m['exact']}/{m['lines']} | {m['cer']:.2%} | {m['wer']:.2%} | {m['numeric_error_lines']} | {m['recognition_seconds']:.3f} | {r['peak_worker_rss_kib']} | {r['peak_child_rss_kib']} |")
    lines += ["","B04 acceptance: BLOCKED.",*["- "+b for b in blockers],
              "","RSS values are separate process peaks, not aggregate concurrent memory."]
    text="\n".join(lines)+"\n"
    (root/"summary.md").write_text(text)
    print(text)
    import os
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as fp:fp.write(text)
    if not matched: raise SystemExit(1)

if __name__=="__main__":main()
