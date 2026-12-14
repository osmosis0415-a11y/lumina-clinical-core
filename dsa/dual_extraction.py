"""B04.13–16: synthetic-only proposal pipeline. No clinical fact creation.
The server supplies original prepared Sources and gateway evidence, not client
annotations. This layer never dispatches a model or authorizes export.
"""
import copy
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from dsa.access_control import require
from contracts.ai_gateway_v1 import Scope
from dsa.multimodal_extraction import validate_source
from dsa.source_review import review_source,known_from_facts,_identity_key,_identity
from dsa.florence_clinical import explicit_identity

MAX_PAGES=50
MAX_ROWS=1500
MAX_TEXT=1_000_000
LAB=re.compile(r"^(HB|HGB|HEMOGLOBIN|WBC|TLC|PLATELETS?|CRP|K|POTASSIUM|NA|SODIUM|CREATININE|UREA|GLUCOSE|BILIRUBIN|AST|ALT|ESR)(?:\s*[:=]\s*|\s+)(.+)$",re.I)
LAB_FIELD={"HB":"hemoglobin","HGB":"hemoglobin","HEMOGLOBIN":"hemoglobin","WBC":"wbc","TLC":"wbc","PLATELET":"platelets","PLATELETS":"platelets","K":"potassium","POTASSIUM":"potassium","NA":"sodium","SODIUM":"sodium"}
VALUE=re.compile(r"([+-]?[0-9]+(?:\.[0-9]+)?)\s+([A-Za-z%µμ][A-Za-z0-9%µμ/^. -]{0,63})")
DATE=re.compile(r"^DATE\s*[: ]\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})$",re.I)
NARRATIVE=(
    ("identity",r"^(?:UHID|MRN|IP\s*(?:NO|NUMBER)|PATIENT NAME)\b"),
    ("date",r"^DATE\b"),
    ("admission",r"^(?:ADMISSION|ADMITTED|ADMISSION DATE)\b"),
    ("discharge",r"^(?:DISCHARGE|DISCHARGED|DISCHARGE DATE)\b"),
    ("complaint",r"^(?:CHIEF COMPLAINTS?|PRESENTING COMPLAINTS?|COMPLAINTS?)\b"),
    ("diagnosis",r"^(?:DIAGNOSIS|FINAL DIAGNOSIS|PROVISIONAL DIAGNOSIS)\b"),
    ("medication",r"^(?:MEDICATION|DRUG|DOSE|TREATMENT|RX)\b"),
    ("imaging",r"^(?:IMAGING|XRAY|X-RAY|CT|MRI|USG|ULTRASOUND)\b"),
    ("procedure",r"^(?:PROCEDURE|OPERATION|SURGERY)\b"),
    ("follow_up",r"^(?:FOLLOW[- ]?UP|ADVICE)\b"),
    ("course",r"^(?:PROGRESS|COURSE|BP|PULSE|TEMP|FEVER|NO FEVER|EXAMINATION)\b"),
)
REQUIRED=("identity","admission","complaint","diagnosis","course","medication","discharge","follow_up")

def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)

def _digest(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()

def build_transcript(principal,record,registry,sources,*,facts=(),retired=()):
    """Ordered list of (Source, evidence or None) covering the submitted case.
    Missing source results are explicitly recorded, never replaced with text.
    """
    require(principal,"ai_request",record,registry)
    if not isinstance(sources,(list,tuple)) or not 1<=len(sources)<=MAX_PAGES:raise ValueError("CASE_SOURCE_LIMIT")
    facts,retired=tuple(facts),tuple(retired)
    manifest=[];rows=[];seen=set();pages=0;text_bytes=0;identities=known_from_facts(facts);reasons=[]
    for source,evidence in sources:
        validate_source(source,Scope(record.institution,record.encounter),source.sha256,len(source.pages),
            "pdf" if source.media_type=="application/pdf" else "image")
        if source.sha256 in seen:raise ValueError("DUPLICATE_SOURCE")
        seen.add(source.sha256);pages+=len(source.pages)
        if pages>MAX_PAGES:raise ValueError("CASE_PAGE_LIMIT")
        entry={"source_sha256":source.sha256,"pages":[{"page":p.number,"derivative_sha256":p.derivative_sha256,"state":"MISSING_RESULT"} for p in source.pages]}
        manifest.append(entry)
        if evidence is None:continue
        report=review_source(record,source,evidence,facts,retired)
        if report["document_status"]=="QUARANTINED":reasons.extend(report["document_reasons"])
        for p in entry["pages"]:p["state"]="QUARANTINED" if report["document_status"]=="QUARANTINED" else "TRANSCRIBED_UNVERIFIED"
        for c in report["candidates"]:
            candidate=c["candidate"];raw=candidate["transcription"]
            text_bytes+=len(raw.encode())
            if len(rows)>=MAX_ROWS or text_bytes>MAX_TEXT:raise ValueError("TRANSCRIPT_LIMIT")
            flags=list(c["flags"])
            if report["document_status"]=="QUARANTINED":flags.append("QUARANTINED_DOCUMENT")
            identity=explicit_identity(raw)
            if identity is None:
                key=_identity_key(candidate["field"])
                if key and raw.strip() and "[unreadable]" not in raw.casefold():identity=(key,raw)
            if identity:identities.setdefault(identity[0],set()).add(_identity(identity[1]))
            rows.append({"id":source.sha256+":"+str(c["index"]),"source_sha256":source.sha256,"page":c["page"],
                "index":c["index"],"text":raw,"date_as_written":candidate["date_as_written"],
                "field_hint":candidate["field"],"anchors":copy.deepcopy(evidence["anchors"][c["index"]]),
                "notes":list(c["notes"]),"flags":flags,"status":"UNVERIFIED"})
    if any(len(v)>1 for v in identities.values()):reasons.append("CROSS_SOURCE_IDENTITY_CONFLICT")
    result={"version":1,"institution":record.institution,"encounter":record.encounter,"manifest":manifest,
        "rows":rows,"quarantine_reasons":sorted(set(reasons)),"promotion_allowed":False,"final_export_allowed":False}
    result["digest"]=_digest(result)
    return result

def _date(text):
    m=DATE.fullmatch(text.strip())
    if not m:return None
    raw=m.group(1)
    try:
        if "/" in raw:
            d,mo,y=map(int,raw.split("/"));date(y,mo,d)
        else:date.fromisoformat(raw)
    except ValueError:return None
    return raw  # preserve exactly as written, no inferred conversion

def _eligible(row):
    return not row["flags"] and "[unreadable]" not in row["text"].casefold()

def _lab(row):
    return LAB.fullmatch(row["text"].strip()) if _eligible(row) else None

def _narrative(rows):
    out=[]
    for row in rows:
        if not _eligible(row) or _lab(row):continue
        group=next((name for name,pattern in NARRATIVE if re.search(pattern,row["text"].strip(),re.I)),"unclassified")
        out.append({"row_id":row["id"],"group":group})
    return out

def _labs(rows):
    # Page date candidates are explicit labels only, not admission date or upload time.
    dates={}
    for row in rows:
        if _eligible(row):
            d=_date(row["text"])
            if d:dates.setdefault((row["source_sha256"],row["page"]),set()).add(d)
    out=[]
    for row in rows:
        m=_lab(row)
        if not m:continue
        key=m.group(1).upper();raw=m.group(2)
        same_page=dates.get((row["source_sha256"],row["page"]),set())
        # Page date is a review hint, not a verified observation date.
        hint=next(iter(same_page)) if len(same_page)==1 else None
        v=VALUE.fullmatch(raw)
        # Separate number/unit strings only when exact lexical format; never convert.
        out.append({"row_id":row["id"],"test_label_as_written":m.group(1),
            "test_group":LAB_FIELD.get(key,key.lower()),"value_as_written":raw,
            "number_as_written":v.group(1) if v else None,"unit_as_written":v.group(2) if v else None,
            "page_date_hint":hint,"date_status":"REVIEW_REQUIRED" if hint else "MISSING_OR_AMBIGUOUS",
            "numeric_status":"REVIEW_REQUIRED" if v else "UNPARSED_REVIEW_REQUIRED"})
    return out

def _worker_pair(transcript):
    # Independent deterministic proposal workers; no commercial AI or extra model calls.
    with ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(_narrative,transcript["rows"]);b=pool.submit(_labs,transcript["rows"])
        return {"narrative":a.result(),"labs":b.result()}

def validate_and_repair(transcript,proposals):
    """Only repair known container shape and order; never repair clinical text.
    Strictly compare all proposal fields to canonical source-derived rows.
    This is an internal trusted-worker contract, not a permissive external API.
    """
    if not isinstance(transcript,dict) or transcript.get("digest")!=_digest({k:v for k,v in transcript.items() if k!="digest"}):raise ValueError("TRANSCRIPT_DIGEST_MISMATCH")
    if not isinstance(proposals,dict) or set(proposals)!={"narrative","labs"}:raise ValueError("INVALID_PROPOSAL_ENVELOPE")
    expected={"narrative":_narrative(transcript["rows"]),"labs":_labs(transcript["rows"])}
    repaired=[];result={}
    for kind in ("narrative","labs"):
        raw=proposals[kind]
        if isinstance(raw,dict) and set(raw)=={"rows"}:
            raw=raw["rows"];repaired.append(kind+":unwrapped_rows")
        if not isinstance(raw,list) or len(raw)>MAX_ROWS:raise ValueError("INVALID_PROPOSAL_ROWS")
        target={x["row_id"]:x for x in expected[kind]};seen={}
        for row in raw:
            if not isinstance(row,dict) or not isinstance(row.get("row_id"),str):raise ValueError("INVALID_PROPOSAL_ROW")
            rid=row["row_id"]
            if rid in seen or rid not in target:raise ValueError("DUPLICATE_OR_UNKNOWN_REFERENCE")
            if _canonical(row)!=_canonical(target[rid]):raise ValueError("PROPOSAL_CONTENT_MISMATCH")
            seen[rid]=row
        if set(seen)!=set(target):raise ValueError("MISSING_PROPOSAL_ROWS")
        if [x["row_id"] for x in raw]!=list(target):repaired.append(kind+":restored_source_order")
        result[kind]=copy.deepcopy(expected[kind])
    return result,repaired

def completeness(transcript,proposals):
    counts={k:0 for k in REQUIRED}
    for row in proposals["narrative"]:
        if row["group"] in counts:counts[row["group"]]+=1
    missing=[k for k,v in counts.items() if not v]
    missing_pages=[{"source_sha256":s["source_sha256"],"page":p["page"]} for s in transcript["manifest"] for p in s["pages"] if p["state"]!="TRANSCRIBED_UNVERIFIED"]
    excluded=[r["id"] for r in transcript["rows"] if not _eligible(r)]
    unclassified=[r["row_id"] for r in proposals["narrative"] if r["group"]=="unclassified"]
    numeric=[r["row_id"] for r in proposals["labs"] if r["numeric_status"]=="UNPARSED_REVIEW_REQUIRED"]
    undated=[r["row_id"] for r in proposals["labs"] if r["page_date_hint"] is None]
    # All lab rows retain source ID; duplicate date/test entries are kept as a list.
    grid={}
    for row in proposals["labs"]:
        if row["page_date_hint"] is not None:
            grid.setdefault(row["page_date_hint"],{}).setdefault(row["test_group"],[]).append(row["row_id"])
    return {"candidate_counts":counts,"missing_candidate_sections":missing,"missing_or_quarantined_pages":missing_pages,
        "excluded_rows":excluded,"unclassified_rows":unclassified,"unparsed_numeric_rows":numeric,
        "undated_lab_rows":undated,"date_test_review_grid":grid,"quarantine_reasons":transcript["quarantine_reasons"],
        "status":"QUARANTINED" if transcript["quarantine_reasons"] else "REVIEW_REQUIRED",
        "clinical_completeness_verified":False,"promotion_allowed":False,"final_export_allowed":False}

def extract_case(principal,record,registry,sources,*,facts=(),retired=()):
    transcript=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    proposed,repairs=validate_and_repair(transcript,_worker_pair(transcript))
    report=completeness(transcript,proposed)
    require(principal,"ai_request",record,registry)
    return {"transcript":transcript,"proposals":proposed,"repairs":repairs,"review":report,
        "worker_type":"DETERMINISTIC_PARALLEL_PROPOSALS","promotion_allowed":False,"final_export_allowed":False}
