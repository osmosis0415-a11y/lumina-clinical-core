import json,os,sys
from pathlib import Path
from dsa.discharge_e2e import case_pages
from dsa.document_vision_models import MODELS
from dsa.vision_metrics import iou
from dsa.document_vision_benchmark import evaluate,aggregate

def main():
    root=Path(sys.argv[1]);x=json.loads((root/"reread.json").read_text());rows=x["rows"]
    refs=list(case_pages(7))
    assert x["complete"] is True and x["model_files_sha256"]["model.safetensors"]==MODELS["florence"][2] and x["revision"]==MODELS["florence"][1]
    assert [(r["id"],r["sha256"],r["reference"]) for r in rows]==[(r["id"],r["sha256"],r["reference"]) for r in refs]
    assert all(x[k] is False for k in ("B04_eligible","clinical_release_allowed","automatic_replacement"))
    attempts=[]
    for r in rows:
        r["metrics"]=evaluate(r["reference"],r["predictions"],localization_supported=True)
        second=r["second_read"];assert second["original_unchanged"] is True and second["promotion_allowed"] is False and second["final_export_allowed"] is False
        assert len(second["regions"])<=3 and sum(i["tokens"] for i in second["regions"])==second["tokens"]<=288
        seen=set()
        for i in second["regions"]:
            j=i["index"];assert type(j) is int and 0<=j<len(r["predictions"]) and j not in seen;seen.add(j)
            assert i["baseline"]==r["predictions"][j] and 0<=i["tokens"]<=96
            score,idx,ref=max([(iou(i["baseline"]["bbox"],a["bbox"]),n,a) for n,a in enumerate(r["reference"])],key=lambda z:z[0],default=(0,None,None))
            alt=i["alternative"]
            if alt is not None:assert iou(alt["bbox"],i["baseline"]["bbox"])>=.5
            assert i["reference_index"]==(idx if score>=.5 else None)
            assert i["baseline_exact"]==bool(score>=.5 and i["baseline"]["text"]==ref["text"])
            assert i["alternative_exact"]==bool(score>=.5 and alt and alt["text"]==ref["text"] and iou(alt["bbox"],ref["bbox"])>=.5)
            attempts.append(i)
    m=aggregate(rows);corrected=sum(not i["baseline_exact"] and i["alternative_exact"] for i in attempts)
    regressed=sum(i["baseline_exact"] and i["alternative"] is not None and not i["alternative_exact"] for i in attempts)
    summary=f"""# Targeted reread development experiment
- Baseline exact rows: {m['exact_rows']}/{m['reference_rows']}
- Attempted regions: {len(attempts)}
- Alternatives available: {sum(i['alternative'] is not None for i in attempts)}
- Incorrect baseline to exact alternative: {corrected}
- Exact baseline to incorrect alternative: {regressed}
- First pass seconds: {x['baseline_seconds']:.3f}
- Extra reread seconds: {x['reread_seconds']:.3f}
- Automatic replacement: forbidden
- B04 acceptance: BLOCKED; not independent handwriting validation
"""
    print(summary);(root/"summary.md").write_text(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
if __name__=="__main__":main()
