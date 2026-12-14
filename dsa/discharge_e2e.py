"""B04.17 actual local-model case benchmark, not independent clinical validation.
All labels are fixture-oracle data used AFTER inference, not a model input.
No real patient data, automatic promotion, approval, or document export.
"""
import argparse
import hashlib
import io
import resource
import tempfile
import time
from datetime import date,timedelta
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from dsa.longitudinal_vision import pages,DURATIONS,write
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
from dsa.turbo_engine import TurboAdapter
from dsa.turbo_coordinator import TurboCoordinator
from dsa.dual_extraction import extract_case
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.persistent_records import PersistentEncounterStore
from dsa.source_ingestion import ingest_source
from dsa.vision_metrics import iou

def boundary(days,discharge=False):
    day=date(2026,6,1)+timedelta(days=days-1 if discharge else 0)
    # Invented clinical documentation only, not advice or actual patient data.
    lines=[("UHID DEMO-%02d"%days,"patient.uhid","DEMO-%02d"%days),
        (f"DATE {day:%d/%m/%Y}","progress.date_note",f"DATE {day:%d/%m/%Y}")]
    if discharge:
        lines.extend([(f"DISCHARGE DATE {day:%d/%m/%Y}","encounter.discharge_date",day.isoformat()),
            ("DISCHARGE CONDITION DOCUMENTED STABLE","discharge_condition.note","DOCUMENTED STABLE"),
            ("ADVICE NOT DOCUMENTED","progress.advice_note","ADVICE NOT DOCUMENTED"),
            ("FOLLOW UP NOT DOCUMENTED","progress.followup_note","FOLLOW UP NOT DOCUMENTED")])
    else:
        lines.extend([(f"ADMISSION DATE {day:%d/%m/%Y}","encounter.admission_date",day.isoformat()),
            ("CHIEF COMPLAINT FEVER","complaint.primary","FEVER"),
            ("DIAGNOSIS DOCUMENTED FEVER","diagnosis.documented","DOCUMENTED FEVER"),
            ("MEDICATION LIST NOT DOCUMENTED","progress.medication_note","MEDICATION LIST NOT DOCUMENTED")])
    im=Image.new("RGB",(1000,900),"white");d=ImageDraw.Draw(im);font=ImageFont.load_default(size=30)
    refs=[];labels=[]
    for i,(text,field,value) in enumerate(lines):
        pos=(40,30+i*140);d.text(pos,text,font=font,fill="black")
        l,t,r,b=d.textbbox(pos,text,font=font)
        refs.append({"text":text,"bbox":[l/1000,t/900,r/1000,b/900]})
        labels.append({"field":field,"value":value,"readback":None})
    buf=io.BytesIO();im.save(buf,format="PNG");raw=buf.getvalue()
    return {"id":"discharge" if discharge else "admission","date":day.isoformat(),"image":raw,
        "sha256":hashlib.sha256(raw).hexdigest(),"reference":refs,"labels":labels}

def case_pages(days):
    if type(days) is not int or days not in DURATIONS:raise ValueError("INVALID_DURATION")
    yield boundary(days)
    for doc in pages(days):
        yield {**doc,"id":"day-"+str(doc["day"])}
    yield boundary(days,True)

def run(directory,report,days,*,second_pass=False):
    if type(second_pass) is not bool:raise ValueError('INVALID_SECOND_PASS')
    report=Path(report);report.mkdir(parents=True,exist_ok=True)
    t=time.perf_counter();adapter=TurboAdapter.from_local_model(directory,cpu_threads=2,cache_entries=0)
    setup=time.perf_counter()-t
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);reg=SessionRegistry()
        user=reg.start("fixture-reviewer","demo",{"resident"})
        record=EncounterRecord("e2e-"+str(days),"demo",{user.user_id})
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limits=Limits(100,100000,1)
        config=GatewayConfig(routes={"local":route},institution_limits={("demo",p):limits for p in ("day","month")},
            user_limits={("demo",user.user_id,p):limits for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(root/"usage.sqlite")),config,reg,adapter,availability=lambda r:True)
        coord=TurboCoordinator(gateway,max_records=64)
        db=root/"record.sqlite";store=PersistentEncounterStore(db,record,reg)
        docs=[];sources=[];rows=[]
        for n,doc in enumerate(case_pages(days)):
            t=time.perf_counter()
            source=ingest_source(user,record,reg,doc["image"],"image/png")
            assert source.sha256==doc["sha256"]
            response=coord.execute(user,record,source,job_id=f"job-{n}",idempotency_key=f"key-{n}",max_tokens=512)
            elapsed=time.perf_counter()-t
            out=response["result"];evidence=out["result"]["evidence"] if out else None
            pred=[{"text":c["transcription"],"bbox":g[0]["bbox"]} for c,g in zip(evidence["extraction"]["candidates"],evidence["anchors"])] if evidence else []
            sources.append((source,evidence));docs.append(doc)
            rows.append({"id":doc["id"],"sha256":source.sha256,"reference":doc["reference"],"predictions":pred,
                "status":response["progress"]["state"],"seconds":elapsed,
                "metrics":evaluate(doc["reference"],pred,localization_supported=True),
                "spatial_numeric":spatial_numeric_errors(doc["reference"],pred)})
            write(report/f"partial-e2e-{days}.json",{"rows":rows,"complete":False})
        reread_summary=None
        if second_pass:
            # Explicit benchmark-only budget, outside the clinical gateway; no evidence produced.
            from dsa.reread_evaluation import evaluate_second_pass,summarize_second_pass
            t=time.perf_counter(); alternatives=[]
            for doc,row in zip(docs,rows):
                outcome=evaluate_second_pass(doc['image'],row['predictions'],adapter.transport.recognize,doc['reference'])
                alternatives.append(outcome)
                row['second_pass_experiment']=outcome
                write(report/f'partial-e2e-{days}.json',{'rows':rows,'complete':False})
            reread_summary=summarize_second_pass(alternatives)
            reread_summary['seconds']=time.perf_counter()-t
        assert not store.facts(user)
        t=time.perf_counter();extraction=extract_case(user,record,reg,sources);extraction_seconds=time.perf_counter()-t
        transcript=extraction["transcript"];review=extraction["review"]
        assert extraction["promotion_allowed"] is False and not store.facts(user)
        proposal_ids={p["row_id"] for group in extraction["proposals"].values() for p in group}
        assert all(r["status"]=="UNVERIFIED" for r in transcript["rows"])
        promoted=0;rejected=0;oracle_rejections=[]
        t=time.perf_counter()
        for n,((source,evidence),doc,row) in enumerate(zip(sources,docs,rows)):
            if not evidence:continue
            pred=row["predictions"];used=set()
            for j,p in enumerate(pred):
                # Oracle matches visible text and geometry, never corrects recognition.
                k=next((i for i,r in enumerate(doc["reference"]) if i not in used and p["text"]==r["text"] and iou(p["bbox"],r["bbox"])>=.5),None)
                current=store.review_prepared_source(user,source,evidence)
                if (k is None or source.sha256+":"+str(j) not in proposal_ids or
                    review["status"]=="QUARANTINED" or current["document_status"]=="QUARANTINED" or current["candidates"][j]["flags"]):
                    rejected+=1;oracle_rejections.append({"source_sha256":source.sha256,"candidate":j});continue
                label=doc["labels"][k];date_ref=doc["reference"][1]
                verified_date=doc["date"] if any(q["text"]==date_ref["text"] and iou(q["bbox"],date_ref["bbox"])>=.5 for q in pred) else None
                store.promote_reviewed_source(user,source,evidence,j,expected_head=store.head(user),expected_review_digest=current["review_digest"],
                    confirmed_pages=[1],attest_read_source=True,attest_ocr_values=True,fact_id=f"p{n}-r{j}",field=label["field"],
                    value=label["value"],clinical_date=verified_date,assertion="present",ocr_numeric_readback=label["readback"])
                used.add(k);promoted+=1
            store=PersistentEncounterStore(db,record,reg)
            assert len(store.facts(user))==promoted
        review_seconds=time.perf_counter()-t
        facts=store.facts(user);timeline=store.timeline(user)
        t=time.perf_counter();draft=store.draft(user,department="general_medicine",expected_head=store.head(user))
        draft_seconds=time.perf_counter()-t
        readiness=store.discharge_readiness(user);by_id={f.id:f for f in facts}
        claims=draft["document"]["claims"]
        assert all(f.anchors and f.source in {"sha256:"+s.sha256 for s,_ in sources} for f in facts)
        assert all(set(c["evidence_ids"])<=set(by_id) for c in claims)
        assert draft["verification"]["final_export_allowed"] is False and readiness["final_export_allowed"] is False
        # Resident cannot approve, even a synthetically correct document.
        try:store.approve(user,draft["version"],attest_reviewed_sources=True)
        except PermissionError:pass
        else:raise AssertionError("RESIDENT_APPROVAL_BYPASS")
        result={"days":days,"complete":True,"fixture_kind":"GENERATED_ONLY","model":MODEL_ID,"revision":MODEL_REVISION,
            "model_metadata":adapter.model_metadata,"setup_seconds":setup,"recognition_seconds":sum(r["seconds"] for r in rows),
            "extraction_seconds":extraction_seconds,"scripted_review_seconds":review_seconds,"draft_seconds":draft_seconds,
            "rows":rows,"overall":aggregate(rows),"spatial_numeric_errors":sum(r["spatial_numeric"]["error_count"] for r in rows),
            "transcript":transcript,"proposal_review":review,"proposals":extraction["proposals"],"scripted_promoted":promoted,
            "scripted_rejected":rejected,"oracle_rejections":oracle_rejections,"timeline_dated_groups":len(timeline["dated"]),
            "draft":draft,"readiness":readiness,"peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "B04_eligible":False,"clinical_release_allowed":False}
        if second_pass:
            result["second_pass_experiment"]=reread_summary
            print("Second-pass counterfactual (not clinical output):",reread_summary)
        write(report/f"e2e-{days}.json",result)
        print(f"{days} days: {len(rows)} pages; {promoted} promoted; {rejected} rejected; {draft['verification']['critical_count']} critical draft issues; export blocked")
        return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report");p.add_argument("days",type=int,choices=DURATIONS)
    p.add_argument("--second-pass",action="store_true",help="fictional counterfactual reread benchmark only")
    a=p.parse_args();run(a.directory,a.report,a.days,second_pass=a.second_pass)
