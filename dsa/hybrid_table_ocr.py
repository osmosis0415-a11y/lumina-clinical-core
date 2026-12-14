"""Research-only hybrid table OCR on confirmed, axis-aligned synthetic grids.
No gateway dispatch, clinical evidence creation, automatic correction or export.
"""
import io
import hashlib
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from dsa.lab_table_review import _edges,_intersects,_contains
from dsa.florence_clinical import prepare_pixels,supported_region
from dsa.targeted_reread import map_box,valid_box

MAX_CELLS=24
MAX_TOKENS=768

def _png(im):
    buf=io.BytesIO();im.save(buf,format="PNG");return buf.getvalue()

def fixtures():
    # Entirely invented values; no source photographs or patient identifiers.
    # Fixed geometry is provided to both arms; not automatic table detection.
    for ident,table in (
        ("cbc",[["Test","Range","3/6","4/6"],["Hb","g/dL","10.3","11.2"],["TLC","10^3/uL","8.6",""],["Platelets","10^3/uL","175","192"]]),
        ("abg",[["Test","Unit","5/6","5/6"],["Time","","06:20","18:40"],["pH","","7.31","7.38"],["K","mmol/L","3.6","4.2"]])):
        w,h=1000,480;im=Image.new("RGB",(w,h),"white");d=ImageDraw.Draw(im)
        xp=[40,270,470,710,960];yp=[40,140,240,340,440]
        font=ImageFont.load_default(size=30);small=ImageFont.load_default(size=26)
        for x in xp:d.line((x,yp[0],x,yp[-1]),fill="black",width=2)
        for y in yp:d.line((xp[0],y,xp[-1],y),fill="black",width=2)
        ref=[]
        for i,row in enumerate(table):
            for j,value in enumerate(row):
                if not value:continue
                if j<2:
                    d.text((xp[j]+16,yp[i]+28),value,fill="black",font=font)
                else:
                    # Offset and rotate individual glyphs to simulate writing;
                    # still generated print, not authentic human handwriting.
                    tile=Image.new("RGBA",(210,76),(255,255,255,0))
                    td=ImageDraw.Draw(tile);td.text((10,8+(i+j)%5),value,fill=(21,35,70,255),font=small)
                    tile=tile.rotate((i*3+j)%9-4,resample=Image.Resampling.BICUBIC)
                    im.paste(tile,(xp[j]+10,yp[i]+12),tile)
                ref.append({"row":i,"column":j,"text":value})
        raw=_png(im)
        yield {"id":ident,"image":raw,"sha256":hashlib.sha256(raw).hexdigest(),
               "x_edges":[x/w for x in xp],"y_edges":[y/h for y in yp],"reference":ref}

def printed_ocr(raw):
    # Explicit executable, stdin not interpreted as shell. Private temp file.
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"cell.png";path.write_bytes(raw)
        p=subprocess.run(["tesseract",str(path),"stdout","-l","eng","--psm","7"],
                         capture_output=True,timeout=8,check=True)
        if len(p.stdout)>4096:raise ValueError("PRINTED_OUTPUT_LIMIT")
        lines=[s.strip() for s in p.stdout.decode("utf-8",errors="strict").splitlines() if s.strip()]
        return lines[0] if len(lines)==1 else None

def cells(xs,ys):
    xs=_edges(xs,19);ys=_edges(ys,66)
    if (len(xs)-1)*(len(ys)-1)>MAX_CELLS:raise ValueError("CELL_BUDGET")
    return {(i,j):[xs[j],ys[i],xs[j+1],ys[i+1]] for i in range(len(ys)-1) for j in range(len(xs)-1)}

def full_page_assign(rows,grid):
    if not isinstance(rows,list) or len(rows)>200:raise ValueError("ROW_LIMIT")
    items={k:[] for k in grid};unassigned=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"text","bbox"} or not valid_box(row["bbox"]) or not isinstance(row["text"],str) or len(row["text"])>4000:
            raise ValueError("INVALID_OCR_ROW")
        matches=[k for k,b in grid.items() if _contains(b,row["bbox"])]
        if len(matches)!=1:unassigned.append(row);continue
        items[matches[0]].append(row["text"])
    return {"cells":[{"row":i,"column":j,"text":v[0] if len(v)==1 else None,
                      "state":"UNVERIFIED" if len(v)==1 else "AMBIGUOUS" if v else "NO_RECOGNIZED_TEXT"}
                     for (i,j),v in items.items()],"unassigned":unassigned}

def hybrid(raw,xs,ys,printed,handwritten,*,printed_columns=2,occlusions=()):
    grid=cells(xs,ys)
    if type(printed_columns) is not int or not 1<=printed_columns<len(xs)-1:raise ValueError("PRINTED_COLUMN_LIMIT")
    if not isinstance(raw,bytes) or len(raw)>2*1024**2:raise ValueError("IMAGE_LIMIT")
    if len(occlusions)>16 or any(not valid_box(b) for b in occlusions):raise ValueError("OCCLUSION_LIMIT")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="PNG" or im.width*im.height>2_000_000 or getattr(im,"n_frames",1)!=1:raise ValueError("IMAGE_LIMIT")
        image=im.convert("L")
    w,h=image.size;out=[];spent=0
    for (i,j),b in grid.items():
        engine="TESSERACT" if j<printed_columns else "FLORENCE"
        row={"row":i,"column":j,"engine":engine,"text":None,"state":"NO_RECOGNIZED_TEXT","tokens":0,"bbox":None}
        out.append(row)
        if any(_intersects(b,o) for o in occlusions):row["state"]="OCCLUDED";continue
        # Trim printed rules; never pad into neighbouring cells.
        l,t,r,bottom=b;rect=(int(l*w)+4,int(t*h)+4,int(r*w)-4,int(bottom*h)-4)
        if rect[2]-rect[0]<12 or rect[3]-rect[1]<12:row["state"]="TOO_SMALL";continue
        crop=image.crop(rect);pixels,original=prepare_pixels(_png(crop))
        if pixels is None:continue
        if engine=="TESSERACT":
            try:value=printed(pixels)
            except (OSError,subprocess.SubprocessError,ValueError):row["state"]="FAILED";continue
        else:
            if spent>=MAX_TOKENS:row["state"]="BUDGET_EXHAUSTED";continue
            cap=min(64,MAX_TOKENS-spent)
            readings,_,truncated,tokens=handwritten(pixels,cap)
            if type(tokens) is not int or not 0<=tokens<=cap:raise ValueError("INVALID_TOKEN_COUNT")
            spent+=tokens;row["tokens"]=tokens
            if truncated or not isinstance(readings,list) or len(readings)!=1:row["state"]="AMBIGUOUS";continue
            a=readings[0]
            if not isinstance(a,dict) or set(a)!={"text","bbox"} or not valid_box(a["bbox"]) or not supported_region(original,a["bbox"]):
                row["state"]="AMBIGUOUS";continue
            value=a["text"];row["bbox"]=map_box(a["bbox"],[rect[0]/w,rect[1]/h,rect[2]/w,rect[3]/h])
        if isinstance(value,str) and 0<len(value.strip())<=4000 and "[unreadable]" not in value.casefold():
            row.update(text=value.strip(),state="UNVERIFIED")
    return {"cells":out,"tokens":spent,"promotion_allowed":False,"final_export_allowed":False}

def score(reference,prediction):
    expected={(r["row"],r["column"]):r["text"] for r in reference}
    seen={}
    for r in prediction:
        k=(r["row"],r["column"])
        if k in seen:raise ValueError("DUPLICATE_CELL")
        seen[k]=r["text"]
    if not set(expected)<=set(seen):raise ValueError("INCOMPLETE_CELL_COVERAGE")
    exact=sum(seen[k]==v for k,v in expected.items())
    numeric={k:v for k,v in expected.items() if any(c.isdigit() for c in v) and k[1]>=2}
    return {"reference_cells":len(expected),"exact_cells":exact,
            "numeric_or_date_cells":len(numeric),"exact_numeric_or_date_cells":sum(seen[k]==v for k,v in numeric.items()),
            "missing_cells":sum(seen[k] is None for k in expected),"incorrect_filled_cells":sum(seen[k] is not None and seen[k]!=v for k,v in expected.items()),
            "blank_hallucinations":sum(v is not None for k,v in seen.items() if k not in expected)}

def run(directory,report):
    from dsa.document_vision_models import OfflineModel,MODELS
    from dsa.florence_clinical import FlorenceTransport,MODEL_ID
    from dsa.longitudinal_vision import write
    root=Path(report);root.mkdir(parents=True,exist_ok=True)
    model=OfflineModel("florence",directory,cpu_threads=2)
    transport=FlorenceTransport(model.recognize_counted);results=[]
    for doc in fixtures():
        raw=doc["image"];grid=cells(doc["x_edges"],doc["y_edges"])
        with Image.open(io.BytesIO(raw)) as im:w,h=im.size
        t=time.perf_counter()
        response=transport({"model":MODEL_ID,"max_tokens":512,"pages":[{"page":1,"sha256":doc["sha256"],"bytes":raw,"width":w,"height":h}]})
        baseline=full_page_assign([{"text":r["transcription"],"bbox":r["bbox"]} for r in response["pages"][0]["candidates"]],grid)
        elapsed=time.perf_counter()-t;t=time.perf_counter()
        mixed=hybrid(raw,doc["x_edges"],doc["y_edges"],printed_ocr,model.recognize_counted)
        results.append({"id":doc["id"],"sha256":doc["sha256"],"reference":doc["reference"],"full_page":baseline,"hybrid":mixed,
            "full_page_metrics":score(doc["reference"],baseline["cells"]),"hybrid_metrics":score(doc["reference"],mixed["cells"]),
            "full_page_seconds":elapsed,"hybrid_seconds":time.perf_counter()-t})
        write(root/"partial.json",{"complete":False,"rows":results})
    result={"complete":True,"rows":results,"model_revision":MODELS["florence"][1],"model_files_sha256":model.files,
            "versions":model.versions,"tesseract_version":subprocess.check_output(["tesseract","--version"],timeout=5).decode().splitlines()[0],
            "fixture_kind":"SYNTHETIC_GENERATED_TABLES","B04_eligible":False,"clinical_release_allowed":False}
    write(root/"hybrid-table.json",result)
    for r in results:print(r["id"],r["full_page_metrics"],r["hybrid_metrics"],r["full_page_seconds"],r["hybrid_seconds"])
    return result

if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report");a=p.parse_args();run(a.directory,a.report)
