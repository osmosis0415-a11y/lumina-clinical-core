"""Actual local inference on invented forms, not human handwriting validation."""
import argparse
import hashlib
import io
import tempfile
import time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.ai_gateway import AIGateway,GatewayConfig,Route,Limits,UsageStore
from dsa.turbo_engine import TurboAdapter
from dsa.turbo_coordinator import TurboCoordinator
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION
from dsa.document_vision_benchmark import evaluate,aggregate
from dsa.hybrid_table_ocr import fixtures as table_fixtures,full_page_assign,cells,score
from dsa.longitudinal_vision import write
from dsa.unified_review import review_case

def forms():
    # Invented examples. The text and geometry are references only, never model prompts.
    examples=[
        ("assessment",["OBG INITIAL ASSESSMENT SHEET","UHID FICTION-008","LMP: 3/6","FHR: 140","DIAGNOSIS: NOT DOCUMENTED","NAD"]),
        ("operation",["OPERATION REPORT","UHID FICTION-008","INDICATION: NOT DOCUMENTED","Bilateral tubectomy NOT done","FINDINGS: NOT DOCUMENTED"]),
        ("progress",["PATIENT PROGRESS RECORD","UHID FICTION-008","POD: 2","Bilateral tubectomy done","PROGRESS NOTES: No fever","PLAN OF CARE: NOT DOCUMENTED"]),
    ]
    for ident,lines in examples:
        w,h=1000,850;im=Image.new("RGB",(w,h),"white");d=ImageDraw.Draw(im)
        font=ImageFont.load_default(size=30);refs=[]
        for i,value in enumerate(lines):
            xy=(35,35+110*i);d.text(xy,value,font=font,fill="black")
            l,t,r,b=d.textbbox(xy,value,font=font)
            refs.append({"text":value,"bbox":[l/w,t/h,r/w,b/h]})
            d.line((25,100+110*i,975,100+110*i),fill="#bbbbbb",width=1)
        buf=io.BytesIO();im.save(buf,format="PNG");raw=buf.getvalue()
        yield {"id":ident,"image":raw,"sha256":hashlib.sha256(raw).hexdigest(),"reference":refs,"kind":"form"}
    for doc in table_fixtures():yield {**doc,"kind":"table"}

def run(directory,report):
    root=Path(report);root.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter();adapter=TurboAdapter.from_local_model(directory,cpu_threads=2,cache_entries=0)
    setup=time.perf_counter()-start
    with tempfile.TemporaryDirectory() as tmp:
        reg=SessionRegistry();user=reg.start("fixture-reviewer","demo",{"resident"})
        record=EncounterRecord("complex-form","demo",{user.user_id})
        route=Route("local","local",MODEL_ID,0,0,20,10240,revision=MODEL_REVISION,approved=True)
        limit=Limits(100,100000,1)
        cfg=GatewayConfig(routes={"local":route},institution_limits={("demo",p):limit for p in ("day","month")},
            user_limits={("demo",user.user_id,p):limit for p in ("day","month")})
        gateway=AIGateway(UsageStore(str(Path(tmp)/"usage.sqlite")),cfg,reg,adapter,availability=lambda r:True)
        coord=TurboCoordinator(gateway);rows=[];sources=[];grids=[]
        for i,doc in enumerate(forms()):
            source=ingest_source(user,record,reg,doc["image"],"image/png")
            assert source.sha256==doc["sha256"]
            t=time.perf_counter()
            response=coord.execute(user,record,source,job_id=f"job-{i}",idempotency_key=f"key-{i}",max_tokens=512)
            elapsed=time.perf_counter()-t;out=response["result"];e=out["result"]["evidence"] if out else None
            sources.append((source,e))
            pred=[{"text":c["transcription"],"bbox":g[0]["bbox"]} for c,g in zip(e["extraction"]["candidates"],e["anchors"])] if e else []
            row={"id":doc["id"],"kind":doc["kind"],"sha256":source.sha256,"reference":doc["reference"],
                "predictions":pred,"status":response["progress"]["state"],"seconds":elapsed}
            if doc["kind"]=="form":
                row["metrics"]=evaluate(doc["reference"],pred,localization_supported=True)
            else:
                grid=cells(doc["x_edges"],doc["y_edges"])
                row["cell_predictions"]=full_page_assign(pred,grid)
                row["cell_metrics"]=score(doc["reference"],row["cell_predictions"]["cells"])
                grids.append(dict(source_sha256=source.sha256,page=1,derivative_sha256=source.pages[0].derivative_sha256,
                    panel=doc["id"].upper(),x_edges=doc["x_edges"],y_edges=doc["y_edges"],
                    has_time_row=doc["id"]=="abg",attest_grid=True))
            rows.append(row);write(root/"partial.json",{"complete":False,"rows":rows})
        t=time.perf_counter()
        review=review_case(user,record,reg,sources,department="obg",tables=grids)
        review_seconds=time.perf_counter()-t
        assert review["promotion_allowed"] is False and review["final_export_allowed"] is False
        result={"complete":True,"fixture_kind":"GENERATED_FORMS_AND_TABLES","model_revision":MODEL_REVISION,
                "model_metadata":adapter.model_metadata,"rows":rows,
                "form_metrics":aggregate([r for r in rows if r["kind"]=="form"]),
                "review":review,"setup_seconds":setup,"recognition_seconds":sum(r["seconds"] for r in rows),
                "review_seconds":review_seconds,"B04_eligible":False,"clinical_release_allowed":False}
        write(root/"complex-form.json",result)
        print("Form metrics:",result["form_metrics"])
        print("Table metrics:",[r["cell_metrics"] for r in rows if r["kind"]=="table"])
        print("Review status:",review["status"],"review tasks:",len(review["review_tasks"]),"export blocked")
        return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report");a=p.parse_args();run(a.directory,a.report)
