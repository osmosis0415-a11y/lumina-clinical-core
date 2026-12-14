"""Synthetic-only actual warm CPU benchmark. Run one CPU configuration per process."""
import argparse
import json
import resource
import statistics
import tempfile
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dsa.document_vision_benchmark import documents,evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
from dsa.turbo_engine import TurboAdapter
from dsa.turbo_coordinator import TurboCoordinator
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.source_ingestion import ingest_source

def run(directory,report,threads):
    report=Path(report);report.mkdir(parents=True,exist_ok=True)
    t=time.perf_counter()
    adapter=TurboAdapter.from_local_model(directory,cpu_threads=threads,cache_entries=16,ttl_seconds=300)
    setup=time.perf_counter()-t
    rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        reg=SessionRegistry();users=[reg.start("resident-a","demo",{"resident"}),reg.start("resident-b","demo",{"resident"})]
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limit=Limits(100,100000,1)
        config=GatewayConfig(routes={"local":route},institution_limits={("demo",p):limit for p in ("day","month")},
            user_limits={("demo",user.user_id,p):limit for user in users for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(Path(tmp)/"usage.sqlite")),config,reg,adapter,availability=lambda r:True)
        coordinator=TurboCoordinator(gateway,max_active=2,per_resident=1)
        tasks=[]
        for n,doc in enumerate(documents()):
            user=users[n%2]
            record=EncounterRecord("fixture-"+str(n),"demo",{user.user_id})
            source=ingest_source(user,record,reg,doc["image"],"image/png")
            assert source.sha256==doc["sha256"]
            tasks.append((n,doc,record,source,user))
        def invoke(task,suffix):
            n,doc,record,source,user=task;t=time.perf_counter()
            key=f"job-{n}-{suffix}"
            response=coordinator.execute(user,record,source,job_id=key,idempotency_key=key,max_tokens=512,route="local")
            out=response["result"];progress=response["progress"]
            assert progress["state"] in ("COMPLETED","ABSTAINED") and progress["processed_pages"]==1
            assert progress["promotion_allowed"] is False and progress["final_export_allowed"] is False
            assert coordinator.poll(user,record,key)==progress
            assert out is not None
            seconds=time.perf_counter()-t
            assert out["state"] in ("COMPLETED","ABSTAINED")
            result=out["result"];assert result["export_allowed"] is False
            pred=[]
            if result["evidence"]:
                e=result["evidence"]
                for c,g in zip(e["extraction"]["candidates"],e["anchors"]):
                    assert c["status"]=="UNVERIFIED" and g[0]["source_sha256"]==source.sha256
                    pred.append({"text":c["transcription"],"bbox":g[0]["bbox"]})
            return {"id":doc["id"],"sha256":source.sha256,"reference":doc["reference"],"predictions":pred,
                "status":out["state"],"seconds":seconds,"tokens":result["tokens"],"progress":progress,
                "metrics":evaluate(doc["reference"],pred,localization_supported=True),
                "spatial_numeric":spatial_numeric_errors(doc["reference"],pred)}
        for task in tasks:
            first=invoke(task,"fresh");again=invoke(task,"cached")
            assert first["predictions"]==again["predictions"] and first["tokens"]==again["tokens"]
            first["repeat_seconds"]=again["seconds"];rows.append(first)
            path=report/f"partial-{threads}.json";temp=path.with_suffix(".tmp")
            temp.write_text(json.dumps(rows,indent=2,allow_nan=False));temp.replace(path)
        cache=adapter.stats();assert cache["hits"]==sum(x["status"]=="COMPLETED" for x in rows)
        adapter.clear()
        t=time.perf_counter()
        with ThreadPoolExecutor(max_workers=2) as pool:
            paired=list(pool.map(lambda task:invoke(task,"parallel"),tasks[:2]))
        concurrent_seconds=time.perf_counter()-t
        assert all(a["predictions"]==b["predictions"] for a,b in zip(rows,paired))
        assert len({task[4].user_id for task in tasks[:2]})==2
    result={"cpu_threads":threads,"setup_seconds":setup,"model_metadata":adapter.model_metadata,
        "rows":rows,"overall":aggregate(rows),"spatial_numeric_errors":sum(r["spatial_numeric"]["error_count"] for r in rows),
        "uncached_seconds":sum(r["seconds"] for r in rows),"cached_completed_median_seconds":statistics.median(
            r["repeat_seconds"] for r in rows if r["status"]=="COMPLETED") if cache["hits"] else None,
        "cache":cache,"concurrent_two_documents_seconds":concurrent_seconds,"concurrent_residents":2,"peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "clinical_release_allowed":False,"B04_eligible":False}
    (report/f"turbo-{threads}.json").write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in result.items() if k not in ("rows","model_metadata")},indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report");p.add_argument("threads",type=int,choices=(1,2,4))
    a=p.parse_args();run(a.directory,a.report,a.threads)
