"""Engineering-only evaluation of labeled synthetic extraction fixtures.

Reference and prediction rows: field, transcription, date_as_written, page, bbox.
Boxes use the same original-source coordinate space. Stable matching is greedy
by descending IoU within field/page, with a fixed threshold and deterministic
tie order; this is not an optimal assignment or independent clinical accuracy.
"""
import math
from collections import defaultdict
from hashlib import sha256
import json

def edit_distance(a,b):
    if len(a)<len(b): a,b=b,a
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        cur=[i]
        for j,y in enumerate(b,1):
            cur.append(min(cur[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
        prev=cur
    return prev[-1]

def iou(a,b):
    left,top,right,bottom=max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])
    inter=max(0,right-left)*max(0,bottom-top)
    area=lambda x:(x[2]-x[0])*(x[3]-x[1])
    return inter/(area(a)+area(b)-inter)

def _validate(rows):
    if not isinstance(rows,list) or len(rows)>500:
        raise ValueError("Invalid benchmark rows")
    for r in rows:
        if not isinstance(r,dict) or set(r)!={"field","transcription","date_as_written","page","bbox"}:
            raise ValueError("Invalid benchmark row")
        if any(not isinstance(r[k],str) or not r[k].strip() or len(r[k])>4000 for k in ("field","transcription")):
            raise ValueError("Invalid benchmark text")
        d=r["date_as_written"]
        if d is not None and (not isinstance(d,str) or len(d)>4000):
            raise ValueError("Invalid benchmark date")
        box=r["bbox"]
        if type(r["page"]) is not int or not 1<=r["page"]<=10000 or not isinstance(box,list) or len(box)!=4 or any(
            type(x) not in (int,float) or not 0<=x<=1 for x in box) or not box[0]<box[2] or not box[1]<box[3]:
            raise ValueError("Invalid benchmark geometry")

def evaluate(reference,predictions,*,threshold=0.5):
    _validate(reference); _validate(predictions)
    if not reference or type(threshold) not in (int,float) or not 0<threshold<=1:
        raise ValueError("Nonempty reference and valid IoU threshold required")
    groups=defaultdict(list)
    for j,p in enumerate(predictions): groups[(p["field"],p["page"])].append(j)
    pairs=[]
    for i,r in enumerate(reference):
        for j in groups[(r["field"],r["page"])]:
            overlap=iou(r["bbox"],predictions[j]["bbox"])
            if overlap>=threshold: pairs.append((-overlap,i,j))
    matched={}; used=set()
    for neg,i,j in sorted(pairs):
        if i not in matched and j not in used:
            matched[i]=(j,-neg); used.add(j)
    # Bound quadratic edit-distance work for malformed or excessive benchmark inputs.
    work=sum(len(reference[i]["transcription"])*len(predictions[j]["transcription"])
             for i,(j,_) in matched.items())
    if work>20_000_000:
        raise ValueError("Benchmark edit-distance budget exceeded")
    chars=words=char_errors=word_errors=correct=dates=0
    for i,r in enumerate(reference):
        p=predictions[matched[i][0]] if i in matched else None
        text=r["transcription"]; actual=p["transcription"] if p else ""
        chars+=len(text); words+=len(text.split())
        char_errors+=edit_distance(text,actual)
        word_errors+=edit_distance(text.split(),actual.split())
        dates+=int(p is not None and p["date_as_written"]==r["date_as_written"])
        correct+=int(p is not None and actual==text and p["date_as_written"]==r["date_as_written"])
    for j,p in enumerate(predictions):
        if j not in used:
            char_errors+=len(p["transcription"]); word_errors+=len(p["transcription"].split())
    precision=correct/len(predictions) if predictions else 0
    recall=correct/len(reference)
    digest=lambda rows:sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    return {"reference_sha256":digest(reference),"prediction_sha256":digest(predictions),
            "measurement":"SYNTHETIC_ENGINEERING_ONLY","reference_rows":len(reference),
            "prediction_rows":len(predictions),"matched":len(matched),"exact_fields":correct,
            "missing":len(reference)-len(matched),"unexpected":len(predictions)-len(used),
            "date_exact":dates,"character_errors":char_errors,"reference_characters":chars,
            "word_errors":word_errors,"reference_words":words,"cer":char_errors/chars,
            "wer":word_errors/words,"precision":precision,"recall":recall,
            "f1":2*precision*recall/(precision+recall) if precision+recall else 0,
            "mean_matched_iou":sum(v[1] for v in matched.values())/len(matched) if matched else None,
            "iou_threshold":threshold,"real_handwriting_accuracy":None,"clinical_release_allowed":False}
