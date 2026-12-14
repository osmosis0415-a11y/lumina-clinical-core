"""Actual synthetic-only development experiment, not held-out validation."""
import argparse
import time
import resource
from pathlib import Path
from dsa.discharge_e2e import case_pages
from dsa.document_vision_models import OfflineModel
from dsa.florence_clinical import FlorenceTransport,MODEL_ID,MODEL_REVISION
from dsa.source_ingestion import ingest_source
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.longitudinal_vision import write
from dsa.targeted_reread import reread
from dsa.vision_metrics import iou
from dsa.document_vision_benchmark import evaluate,aggregate

def run(directory,report):
    report=Path(report);report.mkdir(parents=True,exist_ok=True)
    t=time.perf_counter();model=OfflineModel("florence",directory,cpu_threads=2)
    setup=time.perf_counter()-t;transport=FlorenceTransport(model.recognize_counted)
    reg=SessionRegistry();user=reg.start("dev-reviewer","demo",{"resident"})
    record=EncounterRecord("dev-case","demo",{user.user_id})
    rows=[]
    # Previously observed development case, explicitly not independent held-out data.
    for doc in case_pages(7):
        source=ingest_source(user,record,reg,doc["image"],"image/png")
        assert source.sha256==doc["sha256"]
        p=source.pages[0]
        t=time.perf_counter()
        out=transport({"model":MODEL_ID,"max_tokens":512,"pages":[{"page":1,"sha256":p.derivative_sha256,
            "bytes":p.derivative,"width":p.width,"height":p.height}]})
        baseline_seconds=time.perf_counter()-t
        pred=[{"text":c["transcription"],"bbox":c["bbox"]} for c in out["pages"][0]["candidates"]]
        t=time.perf_counter();second=reread(p.derivative,pred,model.recognize_counted);reread_seconds=time.perf_counter()-t
        for item in second["regions"]:
            # Reference text is only consulted here, after both recognitions.
            matches=[(iou(item["baseline"]["bbox"],r["bbox"]),i,r) for i,r in enumerate(doc["reference"])]
            score,i,ref=max(matches,key=lambda x:x[0],default=(0,None,None))
            item["reference_index"]=i if score>=.5 else None
            item["baseline_exact"]=bool(score>=.5 and item["baseline"]["text"]==ref["text"])
            alt=item["alternative"]
            item["alternative_exact"]=bool(score>=.5 and alt and alt["text"]==ref["text"] and iou(alt["bbox"],ref["bbox"])>=.5)
        rows.append({"id":doc["id"],"sha256":doc["sha256"],"reference":doc["reference"],"predictions":pred,
            "metrics":evaluate(doc["reference"],pred,localization_supported=True),"baseline_seconds":baseline_seconds,
            "baseline_tokens":out["tokens"],"reread_seconds":reread_seconds,"second_read":second})
        write(report/"partial.json",{"complete":False,"rows":rows})
    attempts=[i for r in rows for i in r["second_read"]["regions"]]
    result={"complete":True,"fixture_kind":"PREVIOUSLY_OBSERVED_SYNTHETIC_DEVELOPMENT","model":MODEL_ID,
        "revision":MODEL_REVISION,"model_files_sha256":model.files,"versions":model.versions,"setup_seconds":setup,
        "rows":rows,"overall_baseline":aggregate(rows),"regions_attempted":len(attempts),
        "alternative_available":sum(i["alternative"] is not None for i in attempts),
        "incorrect_to_exact":sum(not i["baseline_exact"] and i["alternative_exact"] for i in attempts),
        "exact_to_incorrect_alternative":sum(i["baseline_exact"] and i["alternative"] is not None and not i["alternative_exact"] for i in attempts),
        "both_wrong_or_abstained":sum(not i["baseline_exact"] and not i["alternative_exact"] for i in attempts),
        "baseline_seconds":sum(r["baseline_seconds"] for r in rows),"reread_seconds":sum(r["reread_seconds"] for r in rows),
        "reread_tokens":sum(r["second_read"]["tokens"] for r in rows),"peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "automatic_replacement":False,"clinical_release_allowed":False,"B04_eligible":False}
    write(report/"reread.json",result)
    print({k:v for k,v in result.items() if k not in ("rows","model_files_sha256","versions")})
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report")
    a=p.parse_args();run(a.directory,a.report)
