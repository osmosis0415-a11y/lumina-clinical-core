"""Experimental synthetic-only Florence transport. No default route or clinical approval.

The transport consumes actual pixels with a pinned OfflineModel, not answers.
Pixel-support heuristics are not proof that text matches the source.
All rows are generic transcription, never inferred typed clinical facts.
"""
import io
from contextvars import ContextVar
import math
import re
from hashlib import sha256
from PIL import Image, ImageOps
from dsa.document_vision_models import OfflineModel, MODELS
from dsa.multimodal_extraction import MultimodalAdapter
from dsa.numeric_integrity import AMBIGUOUS

MODEL_ID="florence-2-base-local"
MODEL_REVISION=MODELS["florence"][1]
OCR_FIELD="progress.ocr_line"
MAX_PIXELS=2_000_000
MAX_BYTES=48*1024*1024
# Server-local progress only; never exposes page text or candidate content.
PAGE_PROGRESS=ContextVar("florence_page_progress",default=None)

def emit_progress(page,state):
    observer=PAGE_PROGRESS.get()
    if observer is not None:observer(page,state)

def clinical_flags(text):
    flags=["OCR_SOURCE_REREAD_REQUIRED"]
    if AMBIGUOUS.search(text):flags.append("AMBIGUOUS_NUMERIC_FORMAT")
    if re.search(r"\d",text): flags.append("NUMERIC_VALUE_REVIEW")
    if re.search(r"\d\s+\.\s*\d|\d\.\s+\d|\d\s*[.,]\s+\d",text):
        flags.append("AMBIGUOUS_DECIMAL")
    if re.search(r"\b(?:UHID|MRN|IP\s*(?:NO|NUMBER)|PATIENT\s+NAME)\b",text,re.I):
        flags.append("IDENTITY_REVIEW")
    if re.search(r"\b(?:NO|NOT|DENIES|HELD|STOPPED|ABSENT|NEGATIVE)\b",text,re.I):
        flags.append("NEGATION_REVIEW")
    if re.search(r"\b(?:MG|MCG|G|ML|MMOL|IU|MEQ|UNITS)\b|\b(?:G|MG|MMOL)/(?:DL|L)\b",text,re.I):
        flags.append("UNIT_DOSE_REVIEW")
    if re.search(r"\bDATE\b|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}",text,re.I):
        flags.append("DATE_REVIEW")
    return flags

def explicit_identity(text):
    # Narrow anchored labels only; never infer identity from a number or a name-like word.
    m=re.fullmatch(r"\s*(UHID|MRN|IP\s*(?:NO|NUMBER))(?:\s*[:#]\s*|\s+)([A-Za-z0-9][A-Za-z0-9._/-]{0,79})\s*",text,re.I)
    if not m: return None
    return ("patient.ip_number" if m.group(1).upper().startswith("IP") else "patient.uhid",m.group(2))

def _ink(im):
    # Conservative dark-pixel support; low contrast/faint writing may abstain.
    hist=im.histogram()
    count=im.width*im.height
    hi=max(i for i,n in enumerate(hist) if n)
    cutoff=min(210,hi-25)
    return sum(hist[:max(0,cutoff+1)])/count

def prepare_pixels(raw):
    if not isinstance(raw,bytes) or not raw or len(raw)>MAX_BYTES:raise ValueError("OCR_INPUT_LIMIT")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="PNG" or im.width*im.height>24_000_000 or getattr(im,"n_frames",1)!=1:
            raise ValueError("OCR_IMAGE_LIMIT")
        original=im.convert("L")
    if _ink(original)<0.0005:return None,original
    # Full-frame scaling preserves normalized geometry. No crop/deskew or generated pixels.
    scale=min(1,math.sqrt(MAX_PIXELS/(original.width*original.height)),1800/max(original.size))
    image=original.resize((max(1,int(original.width*scale)),max(1,int(original.height*scale))),Image.Resampling.LANCZOS) if scale<1 else original.copy()
    image=ImageOps.autocontrast(image,cutoff=0)
    out=io.BytesIO();image.save(out,format="PNG")
    data=out.getvalue()
    if len(data)>2*1024**2:raise ValueError("ENHANCED_IMAGE_LIMIT")
    return data,original

def supported_region(image,box):
    if not isinstance(box,list) or len(box)!=4 or any(type(v) not in (int,float) or not 0<=v<=1 for v in box):
        return False
    l,t,r,b=box
    if not l<r or not t<b:return False
    w,h=image.size
    region=image.crop((int(l*w),int(t*h),min(w,math.ceil(r*w)),min(h,math.ceil(b*h))))
    if region.width<3 or region.height<3:return False
    return _ink(region)>=.003

class FlorenceTransport:
    """Explicitly injected counted recognizer; no production enablement.
    Normal construction uses from_local_model; callable injection is for tests.
    """
    def __init__(self,recognize_counted):
        if not callable(recognize_counted):raise ValueError("COUNTED_RECOGNIZER_REQUIRED")
        self.recognize=recognize_counted

    @classmethod
    def from_local_model(cls,directory):
        return cls(OfflineModel("florence",directory).recognize_counted)

    def __call__(self,request):
        if request["model"]!=MODEL_ID:raise ValueError("FLORENCE_MODEL_MISMATCH")
        budget=request["max_tokens"]; spent=0; pages=[]
        for p in request["pages"]:
            if sha256(p["bytes"]).hexdigest()!=p["sha256"]:raise ValueError("DERIVATIVE_HASH_MISMATCH")
            out={"page":p["page"],"sha256":p["sha256"],"state":"ABSTAINED","candidates":[]}
            pages.append(out)
            emit_progress(p["page"],"PROCESSING")
            try:
                pixels,original=prepare_pixels(p["bytes"])
                if original.size!=(p["width"],p["height"]):raise ValueError("DERIVATIVE_SIZE_MISMATCH")
                if pixels is None or spent>=budget:continue
                cap=min(512,budget-spent)
                rows,raw,truncated,tokens=self.recognize(pixels,cap)
                if type(tokens) is not int or not 0<=tokens<=cap:raise ValueError("INVALID_TOKEN_COUNT")
                spent+=tokens
                if truncated or not isinstance(rows,list) or not rows or len(rows)>200:continue
                candidates=[]
                for row in rows:
                    if not isinstance(row,dict) or set(row)!={"text","bbox"}:break
                    text=row["text"]; box=row["bbox"]
                    if not isinstance(text,str) or not text.strip() or len(text)>4000 or not supported_region(original,box):break
                    # Preserve exact output including spaces/decimals; no auto correction.
                    if re.fullmatch(r"\[unreadable\][.!]?",text.strip(),re.I):break
                    unc="PARTIAL" if "[unreadable]" in text else "READABLE"
                    candidates.append({"field":OCR_FIELD,"transcription":text,"region":"Florence OCR region",
                        "date_as_written":None,"uncertainty":unc,"bbox":box})
                else:
                    out.update(state="COMPLETED",candidates=candidates)
            except Exception:
                out["state"]="FAILED"
                raise
            finally:
                emit_progress(p["page"],out["state"])
        return {"tokens":spent,"pages":pages}

def local_adapter(directory):
    """Caller must explicitly approve/configure synthetic route and limits in AIGateway."""
    return MultimodalAdapter(FlorenceTransport.from_local_model(directory))
