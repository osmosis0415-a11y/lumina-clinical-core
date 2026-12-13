"""Synthetic-only hybrid recognition. No automatic classification, fallback, or clinical promotion.

Local previews are deliberately NOT evidence-v2. A native text layer can differ
from the visible page; line OCR can misread values. The source must be reviewed.
Vision jobs remain subject to the existing AIGateway and model approval.
"""
import csv
import io
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsa.access_control import require
from contracts.ai_gateway_v1 import Scope
from dsa.multimodal_extraction import validate_source
from dsa.source_ingestion import evidence_anchor

KINDS={"NATIVE_PDF","PRINTED","HANDWRITTEN","MIXED","UNKNOWN"}
SEVERE={"LOW_RESOLUTION","DARK_IMAGE","LOW_CONTRAST","LOW_EDGE_DETAIL"}
MAX_OUTPUT=1024*1024
MAX_LINES=500

def _bind(principal,record,registry,source):
    require(principal,"ai_request",record,registry)
    validate_source(source,Scope(record.institution,record.encounter),source.sha256,len(source.pages),
                    "pdf" if source.media_type=="application/pdf" else "image")

def plan_recognition(principal,record,registry,source,page_kinds):
    """Explicit server/reviewer labels, not a classifier or provider approval."""
    _bind(principal,record,registry,source)
    if not isinstance(page_kinds,dict) or any(type(k) is not int for k in page_kinds) or set(page_kinds)!=set(range(1,len(source.pages)+1)):
        raise ValueError("ALL_PAGE_TYPES_REQUIRED")
    pages=[]
    for p in source.pages:
        kind=page_kinds[p.number]
        if not isinstance(kind,str) or kind not in KINDS: raise ValueError("INVALID_PAGE_TYPE")
        if kind=="NATIVE_PDF" and source.media_type!="application/pdf": raise ValueError("PDF_TEXT_REQUIRES_PDF")
        route={"NATIVE_PDF":"PDF_TEXT_PREVIEW","PRINTED":"PRINTED_OCR_PREVIEW",
               "HANDWRITTEN":"MULTIMODAL_REVIEW","MIXED":"MULTIMODAL_REVIEW","UNKNOWN":"MANUAL_CLASSIFICATION"}[kind]
        if route=="MULTIMODAL_REVIEW": state="MODEL_UNAPPROVED"
        elif route=="MANUAL_CLASSIFICATION": state="REVIEW_REQUIRED"
        elif set(p.warnings)&SEVERE: state="QUALITY_REVIEW_REQUIRED"
        else: state="LOCAL_PREVIEW_AVAILABLE"
        pages.append({"page":p.number,"derivative_sha256":p.derivative_sha256,"kind":kind,
                      "route":route,"state":state,"warnings":list(p.warnings)})
    return {"source_sha256":source.sha256,"pages":pages,"automatic_dispatch":False,
            "automatic_fallback":False,"final_export_allowed":False}

def _capture(args, path, *, stdin=None):
    # Disk output capped via child file-size limit on Linux, no shell. No stderr or clinical text in errors.
    import resource
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE,(MAX_OUTPUT,MAX_OUTPUT))
    try:
        with path.open("wb") as out:
            subprocess.run(args,input=stdin,stdout=out,stderr=subprocess.DEVNULL,check=True,timeout=20,
                           env={**os.environ,"LC_ALL":"C","OMP_THREAD_LIMIT":"1"},preexec_fn=limit)
        if path.stat().st_size>=MAX_OUTPUT: raise ValueError("PREVIEW_OUTPUT_LIMIT")
        return path.read_text(encoding="utf-8")
    except (OSError,subprocess.SubprocessError,UnicodeError) as exc:
        raise ValueError("LOCAL_PREVIEW_UNAVAILABLE") from None

def _printed_lines(tsv,p):
    reader=csv.DictReader(io.StringIO(tsv),delimiter="\t",quoting=csv.QUOTE_NONE)
    required={"level","page_num","block_num","par_num","line_num","word_num","left","top","width","height","conf","text"}
    if set(reader.fieldnames or ())!=required: raise ValueError("INVALID_OCR_TSV")
    lines={}
    for row in reader:
        if row.get("level")!="5": continue
        text=row["text"]
        if not isinstance(text,str) or not text.strip(): continue
        if len(text)>4000 or row["page_num"]!="1": raise ValueError("INVALID_OCR_WORD")
        try:
            x,y,w,h=(int(row[k]) for k in ("left","top","width","height"))
            conf=float(row["conf"])
            key=tuple(int(row[k]) for k in ("block_num","par_num","line_num"))
        except (TypeError,ValueError): raise ValueError("INVALID_OCR_GEOMETRY") from None
        if not (0<=x<x+w<=p.width and 0<=y<y+h<=p.height and 0<=conf<=100):
            raise ValueError("INVALID_OCR_GEOMETRY")
        group=lines.setdefault(key,[])
        group.append((text,x,y,x+w,y+h,conf))
        if len(lines)>MAX_LINES: raise ValueError("OCR_LINE_LIMIT")
    result=[]
    for group in lines.values():
        text=" ".join(x[0] for x in group)
        if len(text)>4000: raise ValueError("OCR_LINE_LIMIT")
        result.append({"transcription":text,"bbox":[min(x[1] for x in group)/p.width,
                       min(x[2] for x in group)/p.height,max(x[3] for x in group)/p.width,
                       max(x[4] for x in group)/p.height],"min_word_confidence":min(x[5] for x in group),
                       "status":"UNVERIFIED"})
    return result

def preview_local_page(principal,record,registry,source,*,page,kind,attest_quality_review=False):
    _bind(principal,record,registry,source)
    if type(page) is not int or not 1<=page<=len(source.pages): raise ValueError("INVALID_PAGE")
    if kind not in ("NATIVE_PDF","PRINTED"): raise ValueError("LOCAL_ROUTE_NOT_PERMITTED")
    p=source.pages[page-1]
    if set(p.warnings)&SEVERE and attest_quality_review is not True: raise ValueError("QUALITY_REVIEW_REQUIRED")
    result={"page":page,"source_sha256":source.sha256,"derivative_sha256":p.derivative_sha256,
            "status":"UNVERIFIED","promotion_allowed":False,"final_export_allowed":False}
    with TemporaryDirectory(prefix="lumina-preview-") as tmp:
        out=Path(tmp)/"preview.txt"
        if kind=="NATIVE_PDF":
            if source.media_type!="application/pdf": raise ValueError("PDF_TEXT_REQUIRES_PDF")
            path=Path(tmp)/"source.pdf"
            path.write_bytes(source.original)
            text=_capture(["pdftotext","-f",str(page),"-l",str(page),"-cropbox","-layout",str(path),"-"],out).strip()
            # Native layer is only a preview: no inferred page box or invisible-text trust.
            return dict(result,route="PDF_TEXT_PREVIEW",text=text,lines=[],reason="VISIBLE_SOURCE_COMPARISON_REQUIRED" if text else "NO_NATIVE_TEXT")
        tsv=_capture(["tesseract","stdin","stdout","-l","eng","--oem","1","--psm","6","tsv"],out,stdin=p.derivative)
        lines=_printed_lines(tsv,p)
        for line in lines:
            line["anchor"]=evidence_anchor(principal,record,registry,source,page=page,
                                           derivative_sha256=p.derivative_sha256,bbox=line["bbox"])
        return dict(result,route="PRINTED_OCR_PREVIEW",lines=lines,reason="SOURCE_REVIEW_REQUIRED" if lines else "NO_RECOGNIZED_TEXT")
