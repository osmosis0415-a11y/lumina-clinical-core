import json,os,sys,math
from pathlib import Path
from dsa.complex_form_benchmark import forms
from dsa.document_vision_models import MODELS
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.hybrid_table_ocr import cells,score,full_page_assign
from dsa.dual_extraction import _digest

def main():
    root=Path(sys.argv[1]);x=json.loads((root/"complex-form.json").read_text());rows=x["rows"]
    refs=list(forms())
    assert x["complete"] is True and x["B04_eligible"] is False and x["clinical_release_allowed"] is False
    assert x["model_metadata"]["files"]["model.safetensors"]==MODELS["florence"][2] and x["model_revision"]==MODELS["florence"][1]
    assert [(r["id"],r["sha256"],r["reference"]) for r in rows]==[(d["id"],d["sha256"],d["reference"]) for d in refs]
    lines=["# Complex-form synthetic benchmark","| Page | Type | Exact / reference | Seconds |","|---|---|---:|---:|"]
    for r,d in zip(rows,refs):
        assert r["kind"]==d["kind"]
        t=r["seconds"];assert math.isfinite(t) and t>=0
        if r["kind"]=="form":
            m=evaluate(d["reference"],r["predictions"],localization_supported=True)
            assert m==r["metrics"];a,b=m["exact_rows"],m["reference_rows"]
        else:
            pred=full_page_assign(r["predictions"],cells(d["x_edges"],d["y_edges"]))
            assert pred==r["cell_predictions"]
            m=score(d["reference"],pred["cells"]);assert m==r["cell_metrics"]
            a,b=m["exact_cells"],m["reference_cells"]
        lines.append(f"| {r['id']} | {r['kind']} | {a}/{b} | {t:.3f} |")
    assert x["form_metrics"]==aggregate([r for r in rows if r["kind"]=="form"])
    review=x["review"];assert all(review[k] is False for k in ("clinical_completeness_verified","promotion_allowed","final_export_allowed"))
    assert review["review_digest"]==_digest({k:v for k,v in review.items() if k!="review_digest"})
    if review["status"]=="QUARANTINED":
        assert not review["tables"] and review["dual_proposals"] is None
    else:
        assert review["status"]=="REVIEW_REQUIRED"
        assert all(review[k]["transcript_digest"]==review["transcript"]["digest"] for k in ("form_review","shorthand_review","specialty_review"))
    lines.extend([f"Review state: {review['status']}; tasks: {len(review['review_tasks'])}.","Generated forms only; final export blocked; B04 remains blocked."])
    summary="\n".join(lines)+"\n";print(summary);(root/"summary.md").write_text(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
if __name__=="__main__":main()
