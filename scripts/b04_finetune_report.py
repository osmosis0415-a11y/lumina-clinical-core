import hashlib,json,math,os,sys
from pathlib import Path
from dsa.florence_finetune import TRAIN,EVAL,make_pages
from dsa.document_vision_models import MODELS
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors

def main():
    root=Path(sys.argv[1]);x=json.loads((root/"finetune.json").read_text())
    assert x["complete"] is True and all(x[k] is False for k in ("clinical_release_allowed","B04_eligible","activation_allowed"))
    assert x["base_revision"]==MODELS["florence"][1] and x["base_weight_sha256"]==MODELS["florence"][2]
    for key,specs in (("train",TRAIN),("evaluation",EVAL)):
        assert x[key]==[{"id":p["id"],"sha256":p["sha256"]} for p in make_pages(specs)]
    delta=root/"research-delta.safetensors"
    assert hashlib.sha256(delta.read_bytes()).hexdigest()==x["delta_sha256"]
    from safetensors.torch import load_file
    import torch
    values=load_file(str(delta))
    t=x["training"]
    assert set(values)==set(t["parameter_names"])
    assert 0<sum(v.numel() for v in values.values())==t["trainable_parameters"]<=5000000
    assert all(torch.isfinite(v).all().item() for v in values.values()) and any(torch.count_nonzero(v).item() for v in values.values())
    assert t["steps"]==4 and len(t["losses"])==4 and all(math.isfinite(v) for v in t["losses"])
    lines=["# Controlled synthetic fine-tuning","| Model | Exact grounded lines | Spatial numerical errors |","|---|---:|---:|"]
    for name in ("baseline","candidate"):
        m=x[name];rows=m["rows"]
        for row,page in zip(rows,make_pages(EVAL)):
            assert row["id"]==page["id"] and row["sha256"]==page["sha256"] and row["reference"]==page["reference"]
            assert row["metrics"]==evaluate(page["reference"],row["predictions"],localization_supported=True)
            assert row["numeric"]==spatial_numeric_errors(page["reference"],row["predictions"])
        assert len(rows)==len(EVAL)
        assert m["overall"]==aggregate(rows)
        assert m["spatial_numeric_errors"]==sum(r["numeric"]["error_count"] for r in rows)
        a=m["overall"];lines.append(f"| {name} | {a['grounded_exact_rows']}/{a['reference_rows']} | {m['spatial_numeric_errors']} |")
    lines.append(f"Actual changed parameter set: {t['trainable_parameters']}; steps: {t['steps']}; training seconds: {t['seconds']:.3f}.")
    lines.append("Generated pages only. Experimental delta not activated. No independent validation or clinical acceptance.")
    summary="\n".join(lines)+"\n";print(summary);(root/"summary.md").write_text(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(summary)
if __name__=="__main__":main()
