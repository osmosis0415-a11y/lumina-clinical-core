"""Oracle-transport engineering fixture, NOT OCR or independent clinical validation."""
import json
import tempfile
import time
import unittest
from collections import defaultdict
from datetime import date,timedelta
from io import BytesIO
from pathlib import Path
from PIL import Image,ImageDraw
from synthetic_cases import CASES,INST
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.ai_gateway import AIGateway,GatewayConfig,Limits,Route,UsageStore
from dsa.source_ingestion import ingest_source
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.persistent_records import PersistentEncounterStore
from dsa.vision_metrics import evaluate

def fixture_pages(case,days):
    """Every day has a rendered note; actual reference fields are labeled before extraction."""
    start=date.fromisoformat(case["expected"]["admission"])
    by_day=defaultdict(list)
    for f in case["facts"]:
        by_day[f.clinical_date or start.isoformat()].append(f)
    pages=[]
    for day in range(days):
        iso=(start+timedelta(days=day)).isoformat()
        facts=by_day[iso]
        im=Image.new("RGB",(1200,1600),"white")
        draw=ImageDraw.Draw(im)
        draw.text((20,20),"FICTIONAL ENGINEERING FIXTURE | "+iso,fill="black")
        records=[]
        # Empty days still have a visible, reviewable progress note.
        from dsa.evidence_ledger import Fact
        if not facts:
            facts=[Fact("day-"+str(day),case["encounter"],"progress.daily_review",
                       "Daily fictional chart reviewed","synthetic",1,"row",iso)]
        for i,f in enumerate(facts):
            top=60+i*45
            if top+40>=1600: raise ValueError("fixture page overflow")
            text=f.value if isinstance(f.value,str) else json.dumps(f.value,sort_keys=True,ensure_ascii=True)
            if f.assertion!="present": text="["+f.assertion+"] "+text
            line=f.field+" : "+text
            if draw.textlength(line)>1160: raise ValueError("fixture text overflow")
            draw.text((20,top),line,fill="black")
            if f.clinical_date is not None:
                draw.text((20,top+16),"Date as written: "+f.clinical_date,fill="black")
            box=[20/1200,top/1600,1180/1200,(top+35)/1600]
            records.append((f,dict(field=f.field,transcription=text,date_as_written=f.clinical_date,bbox=box)))
        pages.append((im,records))
    return pages

class VisionFlowTests(unittest.TestCase):
    def simulate(self,key,days):
        case=CASES[key]()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            reg=SessionRegistry()
            record=EncounterRecord(case["encounter"],INST,{"res","doc"})
            res=reg.start("res",INST,{"resident"})
            doc=reg.start("doc",INST,{"treating_clinician"})
            db=path/"records.sqlite"
            store=PersistentEncounterStore(db,record,reg)
            usage=UsageStore(str(path/"usage.sqlite"))
            route=Route("basic-default","mock","mock-v1",1,1,20,4000,media=("image","pdf"),approved=True)
            big=Limits(1000,1000000,1000000)
            cfg=GatewayConfig(routes={"basic-default":route},
                institution_limits={(INST,p):big for p in ("day","month")},
                user_limits={(INST,"res",p):big for p in ("day","month")})
            pages=fixture_pages(case,days)
            timings=defaultdict(float)
            total=0; claims=0; bytes_in=0; derivative_bytes=0
            # 7-page chunks keep review cost bounded. One camera image for a single-page chunk.
            for offset in range(0,days,7):
                chunk=pages[offset:offset+7]
                out=BytesIO()
                if len(chunk)==1:
                    chunk[0][0].save(out,format="PNG")
                    media="image/png"
                else:
                    chunk[0][0].save(out,format="PDF",save_all=True,append_images=[im for im,_ in chunk[1:]])
                    media="application/pdf"
                raw=out.getvalue(); bytes_in+=len(raw)
                t=time.perf_counter()
                source=ingest_source(res,record,reg,raw,media)
                timings["ingest"]+=time.perf_counter()-t
                derivative_bytes+=sum(len(p.derivative) for p in source.pages)
                references=[]; facts=[]
                for i,(_,rows) in enumerate(chunk,1):
                    for f,row in rows:
                        references.append(dict(row,page=i)); facts.append(f)
                def transport(req):
                    # Deliberate oracle: echoes frozen fixture labels, never reads pixels.
                    return {"tokens":100,"pages":[dict(page=p["page"],sha256=p["sha256"],state="COMPLETED",
                        candidates=[dict({k:v for k,v in x.items() if k!="page"},region="fixture row",uncertainty="READABLE")
                                    for x in references if x["page"]==p["page"]]) for p in req["pages"]]}
                gw=AIGateway(usage,cfg,reg,MultimodalAdapter(transport),availability=lambda r:True)
                t=time.perf_counter()
                result=gw.extract(res,record,job_id="j"+str(offset),idempotency_key="k"+str(offset),
                    source_sha256=source.sha256,pages=len(chunk),max_tokens=500,
                    media="image" if len(chunk)==1 else "pdf",source=source)
                timings["mock_extract"]+=time.perf_counter()-t
                self.assertEqual(result["state"],"COMPLETED")
                evidence=result["result"]["evidence"]
                predictions=[{**{k:c[k] for k in ("field","transcription","date_as_written")},
                              "page":a[0]["page"],"bbox":a[0]["bbox"]}
                             for c,a in zip(evidence["extraction"]["candidates"],evidence["anchors"])]
                score=evaluate(references,predictions)
                self.assertEqual((score["cer"],score["wer"],score["f1"]),(0,0,1))
                total+=score["exact_fields"]
                t=time.perf_counter()
                for i,f in enumerate(facts):
                    report=store.review_prepared_source(res,source,evidence)
                    self.assertEqual(report["document_status"],"REVIEW_REQUIRED",report["document_reasons"])
                    store.promote_reviewed_source(res,source,evidence,i,expected_head=store.head(res),
                        expected_review_digest=report["review_digest"],confirmed_pages=list(range(1,len(chunk)+1)),
                        attest_read_source=True,fact_id=f.id,field=f.field,value=f.value,
                        clinical_date=f.clinical_date,assertion=f.assertion)
                timings["review_promote"]+=time.perf_counter()-t
                store=PersistentEncounterStore(db,record,reg)
            self.assertEqual(len(store.facts(res)),total)
            self.assertTrue(all(f.source.startswith("sha256:") and f.anchors for f in store.facts(res)))
            t=time.perf_counter()
            v=store.draft(res,department=case["expected"]["department"])
            timings["draft"]+=time.perf_counter()-t
            claims=len(v["document"]["claims"])
            self.assertFalse(v["verification"]["final_export_allowed"])
            self.assertEqual(v["verification"]["critical_count"],0,v["verification"]["issues"])
            self.assertEqual(set(store.discharge_readiness(res)["missing_essential"]),case["expected"]["missing_essential"])
            with self.assertRaises(ValueError):
                store.approve(doc,v["version"],v["verification"]["major_issue_keys"],True)
            # Resolve only the predesignated transcription errors from the B03 fixture.
            wrong=[f.id for f in case["facts"] if
                (key=="A" and f.field=="lab.potassium" and f.value["value"]==5.8)
                or (key=="C" and f.field=="lab.potassium" and f.value["value"]==6.1)
                or (key=="C" and f.field=="medication.meropenem" and f.value.get("dose")=="500")
                or (key=="B" and f.field=="procedure.lscs" and f.clinical_date=="2026-04-03")]
            for fid in wrong: store.retract_fact(res,fid,"Synthetic source adjudication")
            v2=store.draft(res,department=case["expected"]["department"])
            self.assertEqual(store.discharge_readiness(res)["conflicts"],[])
            if key=="B":
                with self.assertRaises(ValueError):
                    store.approve(doc,v2["version"],v2["verification"]["major_issue_keys"],True)
            else:
                a=store.approve(doc,v2["version"],v2["verification"]["major_issue_keys"],True)
                self.assertFalse(a["final_export_allowed"])
            self.assertEqual(len(PersistentEncounterStore(db,record,reg).approvals(res)),0 if key=="B" else 1)
            print("B04 oracle fixture",key,"days",days,"exact_rows",total,"claims",claims,
                  "source_bytes",bytes_in,"derivative_bytes",derivative_bytes,
                  "sqlite_bytes",db.stat().st_size,"seconds",json.dumps({k:round(v,4) for k,v in timings.items()},sort_keys=True))

    def test_7_day(self): self.simulate("A",7)
    def test_14_day(self): self.simulate("B",14)
    def test_30_day(self): self.simulate("C",30)
