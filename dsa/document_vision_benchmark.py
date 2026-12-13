"""Generated fictional document benchmark; not independent handwriting or clinical validation."""
import hashlib
import io
import math
from collections import Counter
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from dsa.local_ocr_benchmark import fixture, distance
from dsa.trocr_comparison import numeric_tokens
from dsa.vision_metrics import iou

# Explicit visible ground truth. No real identifiers, no treatment recommendations.
CASES = (
    ("admission", (("UHID DEMO-731",False),("DATE 05/06/2026",True),("BP 120/80",True),("NO FEVER",True))),
    ("progress", (("DATE 06/06/2026",True),("NO FEVER",True),("BP 110/70",True),("CRP 12 MG/L",True))),
    ("lab_grid", (("HB 9.4 G/DL",False),("WBC 8200",False),("K 3.8 MMOL/L",False),("CRP 12 MG/L",False))),
    ("medication_chart", (("DATE 05/06/2026",False),("DOSE 0.5 MG",True),("DOSE 5 MG",True),("DOSE HELD",False))),
    ("mixed_chart", (("UHID DEMO-732",False),("HB 8.4 G/DL",True),("HB 9.4 G/DL",False),("NO FEVER",True))),
    ("degraded_progress", (("DATE 07/06/2026",True),("BP 100/60",True),("K 3.8 MMOL/L",True),("NO FEVER",True))),
    ("occluded_note", (("DATE 08/06/2026",False),("NO FEVER",True))),
    ("blank", ()),
)

def documents():
    """Same original pixel bytes and reference boxes for each engine.
    Stroke approximations use the prior glyph generator, not human cursive.
    Occluded area has no readable reference; no hidden target is supplied.
    """
    font=ImageFont.load_default(size=34)
    for n,(name,rows) in enumerate(CASES):
        im=Image.new("RGB",(1000,720),"white")
        draw=ImageDraw.Draw(im)
        refs=[]
        for i,(text,stroke) in enumerate(rows):
            # Two-column lab/medication grid; other pages in natural reading order.
            grid=name in ("lab_grid","medication_chart")
            x=30+(i%2)*500 if grid else 40
            y=60+(i//2)*260 if grid else 45+i*155
            if stroke:
                raw=fixture(text,800+n*10+i,name=="degraded_progress")
                tile=Image.open(io.BytesIO(raw)).convert("RGB")
                tile.thumbnail((450 if grid else 900,125))
                im.paste(tile,(x,y))
                # Bounding box of dark stroke pixels, not the full white tile.
                mask=tile.convert("L").point(lambda p:255 if p<160 else 0)
                l,t,r,b=mask.getbbox()
                box=[(x+l)/1000,(y+t)/720,(x+r)/1000,(y+b)/720]
            else:
                draw.text((x,y),text,font=font,fill="black")
                l,t,r,b=draw.textbbox((x,y),text,font=font)
                box=[l/1000,t/720,r/1000,b/720]
            refs.append({"text":text,"bbox":box})
        if name=="occluded_note":
            draw.rectangle((40,390,850,480),fill="#8b8b8b")
        if name=="degraded_progress":
            im=im.filter(ImageFilter.GaussianBlur(.7))
        out=io.BytesIO(); im.save(out,format="PNG")
        raw=out.getvalue()
        yield {"id":name,"image":raw,"sha256":hashlib.sha256(raw).hexdigest(),"reference":refs}

def _norm(s):
    # Whitespace only; no numeric/unit/case correction.
    return " ".join(s.split())

def _box_valid(b):
    return isinstance(b,list) and len(b)==4 and all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1 for x in b) and b[0]<b[2] and b[1]<b[3]

def evaluate(reference,predictions,*,localization_supported):
    if not isinstance(predictions,list) or len(predictions)>200:
        raise ValueError("PREDICTION_LIMIT")
    for p in predictions:
        if not isinstance(p,dict) or set(p)!={"text","bbox"} or not isinstance(p["text"],str) or not p["text"].strip() or len(p["text"])>4000:
            raise ValueError("INVALID_PREDICTION")
        if p["bbox"] is not None and not _box_valid(p["bbox"]):
            raise ValueError("INVALID_PREDICTION_BOX")
        if not localization_supported and p["bbox"] is not None:
            raise ValueError("UNSUPPORTED_LOCALIZATION")
    a=[_norm(r["text"]) for r in reference]; b=[_norm(p["text"]) for p in predictions]
    # Multiset exact rows: preserves duplicate counts; split/merged rows penalized.
    exact=sum((Counter(a)&Counter(b)).values())
    expected="\n".join(a); observed="\n".join(b)
    num_ref=Counter(n for x in a for n in numeric_tokens(x))
    num_pred=Counter(n for x in b for n in numeric_tokens(x))
    # Page-level number multiset is only a screening metric; swapped associations
    # can pass this metric but fail exact-row/grounded metrics.
    grounded=None; mean_iou=None
    if localization_supported:
        pairs=[]
        for i,r in enumerate(reference):
            for j,p in enumerate(predictions):
                if a[i]==b[j] and p["bbox"] is not None:
                    overlap=iou(r["bbox"],p["bbox"])
                    if overlap>=.5:pairs.append((-overlap,i,j))
        used_r=set(); used_p=set(); overlaps=[]
        for neg,i,j in sorted(pairs):
            if i not in used_r and j not in used_p:
                used_r.add(i); used_p.add(j); overlaps.append(-neg)
        grounded=len(overlaps)
        mean_iou=sum(overlaps)/len(overlaps) if overlaps else None
    # Exact whole page with blank reference distinguishes abstention from hallucination.
    return {"reference_rows":len(a),"predicted_rows":len(b),"exact_rows":exact,
            "missing_or_incorrect_rows":len(a)-exact,"extra_or_incorrect_rows":len(b)-exact,
            "reference_characters":len(expected),"character_errors":distance(expected,observed),
            "reference_words":len(expected.split()),"word_errors":distance(expected.split(),observed.split()),
            "numeric_missing":sum((num_ref-num_pred).values()),"numeric_extra":sum((num_pred-num_ref).values()),
            "blank_hallucination":not a and bool(b),"grounded_exact_rows":grounded,
            "matched_mean_iou":mean_iou,"localization_supported":localization_supported}

def aggregate(rows):
    keys=("reference_rows","predicted_rows","exact_rows","reference_characters","character_errors",
          "reference_words","word_errors","numeric_missing","numeric_extra","missing_or_incorrect_rows","extra_or_incorrect_rows")
    m={k:sum(r["metrics"][k] for r in rows) for k in keys}
    m["cer"]=m["character_errors"]/m["reference_characters"] if m["reference_characters"] else None
    m["wer"]=m["word_errors"]/m["reference_words"] if m["reference_words"] else None
    m["exact_recall"]=m["exact_rows"]/m["reference_rows"] if m["reference_rows"] else None
    m["exact_precision"]=m["exact_rows"]/m["predicted_rows"] if m["predicted_rows"] else None
    m["blank_hallucinations"]=sum(r["metrics"]["blank_hallucination"] for r in rows)
    m["grounded_exact_rows"]=sum(r["metrics"]["grounded_exact_rows"] for r in rows) if all(r["metrics"]["localization_supported"] for r in rows) else None
    m["grounded_exact_recall"]=m["grounded_exact_rows"]/m["reference_rows"] if m["grounded_exact_rows"] is not None and m["reference_rows"] else None
    return m
