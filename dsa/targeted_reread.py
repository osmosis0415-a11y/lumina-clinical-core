"""Synthetic development experiment: second-read alternatives only.
Not a gateway provider, evidence producer, or production clinical workflow.
Same-model agreement is not independent verification.
"""
import io
import math
import re
from PIL import Image
from dsa.florence_clinical import prepare_pixels,supported_region
from dsa.numeric_integrity import AMBIGUOUS
from dsa.vision_metrics import iou

def priority(text):
    if not isinstance(text,str) or not text.strip() or len(text)>4000:return None
    if AMBIGUOUS.search(text) or any(c.isdecimal() and not c.isascii() for c in text):return 0
    # Suspicious OCR glyphs adjacent to digits, or between decimal digits.
    if re.search(r"(?<![A-Za-z])[+-]?[0-9]+[.,][OoIl](?![A-Za-z])|(?<![A-Za-z])[OoIl][.,][0-9]+(?![A-Za-z])|(?<![A-Za-z])[0-9]+[OoIl][0-9]+(?![A-Za-z])",text):return 0
    if re.search(r"\bDATE\b|\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{2,4}",text,re.I):return 1
    if re.search(r"\d",text):return 2
    return None

def valid_box(box):
    return isinstance(box,list) and len(box)==4 and all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1 for x in box) and box[0]<box[2] and box[1]<box[3]

def crop_region(raw,box):
    if not valid_box(box):raise ValueError("INVALID_BOX")
    if not isinstance(raw,bytes) or not raw or len(raw)>48*1024**2:raise ValueError("INVALID_IMAGE")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="PNG" or im.width*im.height>24_000_000 or getattr(im,"n_frames",1)!=1:raise ValueError("INVALID_IMAGE")
        w,h=im.size;l,t,r,b=box
        # Modest padding to preserve character edges; bound to original page.
        dx=max(4,math.ceil((r-l)*w*.08));dy=max(4,math.ceil((b-t)*h*.15))
        rect=(max(0,math.floor(l*w)-dx),max(0,math.floor(t*h)-dy),min(w,math.ceil(r*w)+dx),min(h,math.ceil(b*h)+dy))
        crop=im.convert("L").crop(rect)
        if crop.width<3 or crop.height<3:raise ValueError("CROP_TOO_SMALL")
        out=io.BytesIO();crop.save(out,format="PNG")
        return out.getvalue(),[rect[0]/w,rect[1]/h,rect[2]/w,rect[3]/h]

def map_box(local,region):
    if not valid_box(local) or not valid_box(region):raise ValueError("INVALID_BOX")
    l,t,r,b=region;u,v,x,y=local
    return [l+u*(r-l),t+v*(b-t),l+x*(r-l),t+y*(b-t)]

def reread(raw,baseline,recognize,*,max_regions=3,total_tokens=288):
    """Only a predeclared synthetic experiment, with original rows unchanged.
    At most three regions, no ground truth input, no text-conditioned recognition.
    A crop must return one ink-supported row in the original region. A failed
    crop is reported, never retried or replaced with a guessed value.
    """
    if type(max_regions) is not int or not 0<=max_regions<=3 or type(total_tokens) is not int or not 0<=total_tokens<=288:raise ValueError("REREAD_LIMIT")
    if not isinstance(baseline,list) or len(baseline)>200:raise ValueError("INVALID_BASELINE")
    candidates=[]
    for i,row in enumerate(baseline):
        if not isinstance(row,dict) or set(row)!={"text","bbox"} or not isinstance(row["text"],str) or not valid_box(row["bbox"]):raise ValueError("INVALID_BASELINE_ROW")
        rank=priority(row["text"])
        if rank is not None:candidates.append((rank,i))
    result=[];spent=0
    for _,i in sorted(candidates)[:max_regions]:
        if spent>=total_tokens:break
        original=baseline[i];item={"index":i,"baseline":dict(original),"alternative":None,"state":"ABSTAINED","tokens":0}
        result.append(item)
        cropped,region=crop_region(raw,original["bbox"]);pixels,image=prepare_pixels(cropped)
        if pixels is None:continue
        cap=min(96,total_tokens-spent)
        rows,_,truncated,tokens=recognize(pixels,cap)
        if type(tokens) is not int or not 0<=tokens<=cap:raise ValueError("INVALID_TOKEN_COUNT")
        spent+=tokens;item["tokens"]=tokens
        if truncated or not isinstance(rows,list) or len(rows)!=1:continue
        row=rows[0]
        if not isinstance(row,dict) or set(row)!={"text","bbox"} or not isinstance(row["text"],str) or not row["text"].strip() or len(row["text"])>4000 or "[unreadable]" in row["text"].casefold() or not supported_region(image,row["bbox"]):continue
        box=map_box(row["bbox"],region)
        if iou(box,original["bbox"])<.5:continue
        # A second read must not be attributed to a different overlapping row.
        if any(j!=i and other["bbox"]!=original["bbox"] and iou(box,other["bbox"])>=.5
               for j,other in enumerate(baseline)):continue
        item["alternative"]={"text":row["text"],"bbox":box}
        item["state"]="AGREEMENT_UNVERIFIED" if row["text"]==original["text"] else "DISAGREEMENT_REVIEW_REQUIRED"
    return {"regions":result,"tokens":spent,"original_unchanged":True,"promotion_allowed":False,"final_export_allowed":False}
