"""Actual inference on generated longitudinal fixtures; never human handwriting validation."""
import argparse
import hashlib
import io
import json
import resource
import tempfile
import time
from datetime import date,timedelta
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from dsa.local_ocr_benchmark import fixture
from dsa.document_vision_models import OfflineModel
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION,FlorenceTransport
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.source_ingestion import ingest_source
from dsa.persistent_records import PersistentEncounterStore
from dsa.vision_metrics import iou

DURATIONS=(7,14,30)

def pages(days):
    if type(days) is not int or days not in DURATIONS:raise ValueError("INVALID_DURATION")
    font=ImageFont.load_default(size=32)
    for n in range(days):
        day=date(2026,6,1)+timedelta(days=n)
        hb=f"{8+n%5}.{(4+n)%10}"
        potassium=f"{3+n%2}.{(8+n)%10}"
        rows=[
            (f"UHID DEMO-{days:02d}",False,"patient.uhid",f"DEMO-{days:02d}",None),
            (f"DATE {day:%d/%m/%Y}",True,"progress.note",f"DATE {day:%d/%m/%Y}",None),
            (f"HB {hb} G/DL",True,"lab.hemoglobin",{"value":float(hb),"unit":"g/dL"},f"{hb} g/dL"),
            (f"K {potassium} MMOL/L",True,"lab.potassium",{"value":float(potassium),"unit":"mmol/L"},f"{potassium} mmol/L"),
            ("NO FEVER" if n%4 else "FEVER",True,"progress.note","NO FEVER" if n%4 else "FEVER",None),
            ("DOSE HELD" if n%3==0 else "DOSE 0.5 MG",False,"progress.note","DOSE HELD" if n%3==0 else "DOSE 0.5 MG",None)]
        im=Image.new("RGB",(1000,900),"white");draw=ImageDraw.Draw(im)
        ref=[];labels=[]
        for j,(txt,stroke,field,value,readback) in enumerate(rows):
            x,y=40,30+j*140
            if stroke:
                tile=Image.open(io.BytesIO(fixture(txt,days*1000+n*10+j,n%5==4))).convert("RGB")
                tile.thumbnail((900,125));im.paste(tile,(x,y))
                l,t,r,b=tile.convert("L").point(lambda p:255 if p<160 else 0).getbbox()
                box=[(x+l)/1000,(y+t)/900,(x+r)/1000,(y+b)/900]
            else:
                draw.text((x,y),txt,font=font,fill="black")
                l,t,r,b=draw.textbbox((x,y),txt,font=font)
                box=[l/1000,t/900,r/1000,b/900]
            ref.append({"text":txt,"bbox":box})
            labels.append({"field":field,"value":value,"readback":readback})
        buf=io.BytesIO();im.save(buf,format="PNG");raw=buf.getvalue()
        yield {"day":n+1,"date":day.isoformat(),"image":raw,"sha256":hashlib.sha256(raw).hexdigest(),"reference":ref,"labels":labels}

def write(path,data):
    tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(data,indent=2,allow_nan=False));tmp.replace(path)

def run(directory,report,days):
    report=Path(report);report.mkdir(parents=True,exist_ok=True)
    started=time.perf_counter();model=OfflineModel("florence",directory)
    setup=time.perf_counter()-started
    rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);reg=SessionRegistry()
        user=reg.start("synthetic-reviewer","demo",{"resident"})
        record=EncounterRecord("case-"+str(days),"demo",{user.user_id})
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limits=Limits(100,100000,1)
        config=GatewayConfig(routes={"local":route},institution_limits={("demo",p):limits for p in ("day","month")},
            user_limits={("demo",user.user_id,p):limits for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(root/"usage.sqlite")),config,reg,
            MultimodalAdapter(FlorenceTransport(model.recognize_counted)),availability=lambda r:True)
        db=root/"record.sqlite";store=PersistentEncounterStore(db,record,reg)
        promoted_total=0
        for doc in pages(days):
            start=time.perf_counter();n=doc["day"]
            source=ingest_source(user,record,reg,doc["image"],"image/png")
            assert source.sha256==doc["sha256"]
            out=gateway.extract(user,record,job_id=f"job-{n}",idempotency_key=f"key-{n}",source_sha256=source.sha256,
                pages=1,max_tokens=512,source=source,route="local")
            elapsed=time.perf_counter()-start
            assert len(store.facts(user))==promoted_total
            pred=[];promoted=0;rejected=0;flags=[]
            evidence=out["result"]["evidence"] if out.get("result") else None
            assert out["state"] in ("COMPLETED","ABSTAINED","UNKNOWN")
            if evidence is not None:
                pred=[{"text":c["transcription"],"bbox":g[0]["bbox"]} for c,g in zip(evidence["extraction"]["candidates"],evidence["anchors"])]
                used=set()
                for j,p in enumerate(pred):
                    review=store.review_prepared_source(user,source,evidence);entry=review["candidates"][j]
                    flags.append({"index":j,"notes":entry["notes"],"flags":entry["flags"]})
                    k=next((i for i,r in enumerate(doc["reference"]) if i not in used and p["text"]==r["text"] and iou(p["bbox"],r["bbox"])>=.5),None)
                    if k is None or entry["flags"] or review["document_status"]=="QUARANTINED":
                        rejected+=1;continue
                    # Date must independently match a visible grounded date row before dated promotion.
                    date_ref=doc["reference"][1]
                    verified_date=doc["date"] if any(q["text"]==date_ref["text"] and iou(q["bbox"],date_ref["bbox"])>=.5 for q in pred) else None
                    label=doc["labels"][k]
                    store.promote_reviewed_source(user,source,evidence,j,expected_head=store.head(user),expected_review_digest=review["review_digest"],
                        confirmed_pages=[1],attest_read_source=True,attest_ocr_values=True,fact_id=f"d{n}-r{j}",field=label["field"],
                        value=label["value"],clinical_date=verified_date,assertion="present",ocr_numeric_readback=label["readback"])
                    used.add(k);promoted+=1
            promoted_total+=promoted
            # Restart the persistent encounter after each day's processing.
            store=PersistentEncounterStore(db,record,reg)
            assert len(store.facts(user))==promoted_total
            rows.append({"day":n,"date":doc["date"],"sha256":source.sha256,"reference":doc["reference"],"predictions":pred,
                "status":out["state"],"seconds":elapsed,"metrics":evaluate(doc["reference"],pred,localization_supported=True),
                "spatial_numeric":spatial_numeric_errors(doc["reference"],pred),"scripted_promoted":promoted,"scripted_rejected":rejected,"review":flags})
            write(report/f"partial-{days}.json",{"days":days,"rows":rows,"complete":False})
        facts=store.facts(user);timeline=store.timeline(user);draft=store.draft(user,department="general_medicine")
        assert len(facts)==promoted_total and all(f.anchors and f.encounter==record.encounter for f in facts)
        assert draft["verification"]["final_export_allowed"] is False
        result={"days":days,"complete":True,"fixture_kind":"GENERATED_STROKES_NOT_HUMAN_HANDWRITING",
            "model":MODEL_ID,"revision":MODEL_REVISION,"model_files_sha256":model.files,"versions":model.versions,
            "setup_seconds":setup,"seconds":sum(r["seconds"] for r in rows),"peak_worker_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "rows":rows,"overall":aggregate(rows),"spatial_numeric_error_count":sum(r["spatial_numeric"]["error_count"] for r in rows),
            "reference_numeric_rows":sum(r["spatial_numeric"]["reference_numeric_rows"] for r in rows),
            "scripted_promoted":promoted_total,"scripted_rejected":sum(r["scripted_rejected"] for r in rows),
            "timeline_dated_groups":len(timeline["dated"]),"undated_events":len(timeline["undated"]),"restart_verified":True,
            "draft_export_allowed":False,"B04_eligible":False}
        write(report/f"longitudinal-{days}.json",result)
        print(json.dumps({k:v for k,v in result.items() if k not in ("rows","model_files_sha256")},indent=2))
        return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("model_dir");p.add_argument("report_dir");p.add_argument("days",type=int,choices=DURATIONS)
    a=p.parse_args();run(a.model_dir,a.report_dir,a.days)
