"""Manual synthetic-only benchmark. Requires locally provisioned pinned weights.
No real patient input. Scripted fixture reviewer choices are NOT human validation.
"""
import argparse
import json
import resource
import tempfile
import time
from pathlib import Path
from dsa.document_vision_models import OfflineModel
from dsa.document_vision_benchmark import documents,evaluate,aggregate
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION,FlorenceTransport
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.source_ingestion import ingest_source
from dsa.persistent_records import PersistentEncounterStore
from dsa.vision_metrics import iou

def run(directory,report):
    report=Path(report);report.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter()
    model=OfflineModel("florence",directory)
    setup=time.perf_counter()-start
    baseline=[];optimized=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);reg=SessionRegistry()
        user=reg.start("synthetic-reviewer","demo",{"resident"})
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limits=Limits(100,100000,1)
        config=GatewayConfig(routes={"local":route},
            institution_limits={("demo",p):limits for p in ("day","month")},
            user_limits={("demo",user.user_id,p):limits for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(root/"usage.sqlite")),config,reg,
            MultimodalAdapter(FlorenceTransport(model.recognize_counted)),availability=lambda r:True)
        for i,doc in enumerate(documents()):
            ref=doc["reference"];start=time.perf_counter()
            raw=None;status="MEASURED"
            try:
                pred,raw,truncated=model.recognize(doc["image"])
                if truncated:status="TRUNCATED"
                metrics=evaluate(ref,pred,localization_supported=True)
            except (ValueError,KeyError,TypeError):
                pred=[];status="INVALID_OUTPUT";metrics=evaluate(ref,pred,localization_supported=True)
            baseline.append({"id":doc["id"],"sha256":doc["sha256"],"reference":ref,
                             "predictions":pred,"raw":raw,"status":status,"metrics":metrics,
                             "seconds":time.perf_counter()-start})
            record=EncounterRecord("fixture-"+str(i),"demo",{user.user_id})
            db=root/("records-"+str(i)+".sqlite")
            store=PersistentEncounterStore(db,record,reg)
            start=time.perf_counter()
            source=ingest_source(user,record,reg,doc["image"],"image/png")
            assert source.sha256==doc["sha256"]
            out=gateway.extract(user,record,job_id="job-"+str(i),idempotency_key="key-"+str(i),
                source_sha256=source.sha256,pages=1,max_tokens=512,source=source,route="local")
            elapsed=time.perf_counter()-start
            assert store.facts(user)==[]
            assert out["state"] in ("COMPLETED","ABSTAINED","UNKNOWN"),out["state"]
            pred=[];promoted=0;notes=[];rejected=0
            evidence=out["result"]["evidence"] if out.get("result") else None
            if evidence is not None:
                for c,g in zip(evidence["extraction"]["candidates"],evidence["anchors"]):
                    pred.append({"text":c["transcription"],"bbox":g[0]["bbox"]})
                # Fixture oracle emulates manual review only AFTER actual recognition.
                # Only exactly matching text and spatial evidence may be promoted.
                used=set()
                for j,p in enumerate(pred):
                    review=store.review_prepared_source(user,source,evidence)
                    entry=review["candidates"][j]
                    notes.append({"index":j,"notes":entry["notes"],"flags":entry["flags"]})
                    match=next((k for k,r in enumerate(ref) if k not in used and p["text"]==r["text"]
                                and iou(p["bbox"],r["bbox"])>=.5),None)
                    if match is None or entry["flags"] or review["document_status"]=="QUARANTINED":
                        rejected+=1;continue
                    field="progress.note";value=p["text"]
                    if p["text"]=="HB 9.4 G/DL":
                        field="lab.hemoglobin";value={"value":9.4,"unit":"g/dL"}
                    args=dict(expected_head=store.head(user),expected_review_digest=review["review_digest"],
                        confirmed_pages=[1],attest_read_source=True,fact_id="f"+str(j),field=field,
                        value=value,clinical_date=None,assertion="present")
                    try:
                        store.promote_reviewed_source(user,source,evidence,j,**args)
                    except ValueError as exc:
                        assert "OCR_VALUE_AND_SOURCE_VERIFICATION_REQUIRED" in str(exc)
                    else:raise AssertionError("missing OCR attestation accepted")
                    store.promote_reviewed_source(user,source,evidence,j,attest_ocr_values=True,
                        ocr_numeric_readback="9.4 g/dL" if field=="lab.hemoglobin" else p["text"],**args)
                    used.add(match);promoted+=1
            restarted=PersistentEncounterStore(db,record,reg)
            facts=restarted.facts(user)
            assert len(facts)==promoted
            assert all(f.source=="sha256:"+source.sha256 and f.anchors for f in facts)
            draft=restarted.draft(user,department="general_medicine")
            assert draft["verification"]["final_export_allowed"] is False
            optimized.append({"id":doc["id"],"sha256":source.sha256,"derivative_sha256":source.pages[0].derivative_sha256,
                "reference":ref,"predictions":pred,"status":out["state"],"seconds":elapsed,
                "generated_tokens":out["result"]["tokens"] if out.get("result") else None,
                "metrics":evaluate(ref,pred,localization_supported=True),"review_notes":notes,
                "scripted_promoted":promoted,"scripted_rejected":rejected,"restart_verified":True,
                "draft_export_allowed":False})
            # Atomic partial checkpoint after every complete pair.
            path=report/"partial.json";temp=path.with_suffix(".tmp")
            temp.write_text(json.dumps({"baseline":baseline,"optimized":optimized},indent=2,allow_nan=False))
            temp.replace(path)
    result={"measurement":"SYNTHETIC_SCRIPTED_REVIEW_ONLY","model":MODEL_ID,"revision":MODEL_REVISION,
        "model_files_sha256":model.files,"versions":model.versions,"setup_seconds":setup,
        "peak_worker_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "baseline":{"rows":baseline,"overall":aggregate(baseline),"seconds":sum(r["seconds"] for r in baseline)},
        "optimized":{"rows":optimized,"overall":aggregate(optimized),"seconds":sum(r["seconds"] for r in optimized)},
        "scripted_promoted":sum(r["scripted_promoted"] for r in optimized),
        "scripted_rejected":sum(r["scripted_rejected"] for r in optimized),
        "B04_eligible":False,"clinical_release_allowed":False}
    (report/"gateway-comparison.json").write_text(json.dumps(result,indent=2,allow_nan=False))
    lines=["# Florence synthetic gateway comparison",
           "Same original PNGs, baseline raw inference followed by optimized gateway (ingest included).",
           "Shared model process; timing is not a controlled cold-start comparison.",
           "| Route | Exact rows | Grounded rows | CER | Numeric missing/extra | Blank hallucinations | Seconds |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for name in ("baseline","optimized"):
        m=result[name]["overall"]
        lines.append(f"| {name} | {m['exact_rows']}/{m['reference_rows']} | {m['grounded_exact_rows']} | {m['cer']:.2%} | {m['numeric_missing']}/{m['numeric_extra']} | {m['blank_hallucinations']} | {result[name]['seconds']:.3f} |")
    lines.extend([f"Scripted promotions: {result['scripted_promoted']}; rejected: {result['scripted_rejected']}.",
        "Persistent restart and blocked final export checked per page.",
        "B04 acceptance BLOCKED; independent handwriting and clinical validation absent."])
    summary="\n".join(lines)+"\n";(report/"summary.md").write_text(summary);print(summary)
    import os
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as fp:fp.write(summary)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("model_dir");p.add_argument("report_dir")
    args=p.parse_args();run(args.model_dir,args.report_dir)
