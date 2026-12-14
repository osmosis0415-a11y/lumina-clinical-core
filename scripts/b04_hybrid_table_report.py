import json,os,sys,math
from pathlib import Path
from dsa.hybrid_table_ocr import fixtures,cells,score
from dsa.document_vision_models import MODELS

def main():
    root=Path(sys.argv[1]);result=json.loads((root/"hybrid-table.json").read_text())
    refs=list(fixtures());rows=result["rows"]
    assert result["complete"] is True and result["B04_eligible"] is False and result["clinical_release_allowed"] is False
    assert result["model_revision"]==MODELS["florence"][1] and result["model_files_sha256"]["model.safetensors"]==MODELS["florence"][2]
    assert [(r["id"],r["sha256"],r["reference"]) for r in rows]==[(d["id"],d["sha256"],d["reference"]) for d in refs]
    lines=["# Synthetic hybrid table benchmark","| Table | Method | Exact cells | Exact numeric/date | Blank hallucinations | Seconds |","|---|---|---:|---:|---:|---:|"]
    for r,d in zip(rows,refs):
        expected=set(cells(d["x_edges"],d["y_edges"]))
        assert r["hybrid"]["promotion_allowed"] is False and r["hybrid"]["final_export_allowed"] is False
        assert sum(c["tokens"] for c in r["hybrid"]["cells"])==r["hybrid"]["tokens"]<=768
        for mode in ("full_page","hybrid"):
            values=r[mode]["cells"]
            assert {(v["row"],v["column"]) for v in values}==expected
            m=score(d["reference"],values);assert m==r[mode+"_metrics"]
            t=r[mode+"_seconds"];assert math.isfinite(t) and t>=0
            lines.append(f"| {r['id']} | {mode} | {m['exact_cells']}/{m['reference_cells']} | {m['exact_numeric_or_date_cells']}/{m['numeric_or_date_cells']} | {m['blank_hallucinations']} | {t:.3f} |")
    lines.append("Generated tables only. No automatic adoption or B04 acceptance.")
    summary="\n".join(lines)+"\n";print(summary);(root/"summary.md").write_text(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
if __name__=="__main__":main()
