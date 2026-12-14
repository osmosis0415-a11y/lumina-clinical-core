"""Experimental lab table review; not a new OCR or verified fact intake.
The reviewer supplies confirmed grid boundaries on the displayed derivative.
No date/unit inference, cell imputation, value conversion, or automatic promotion.
"""
import math
import re
from dsa.access_control import require
from dsa.dual_extraction import build_transcript
from dsa.form_layout import _union
from dsa.source_review import _display_box

PANELS=frozenset({"CBC","RFT","LFT","COAGULATION","ABG","THYROID","CARDIAC","URINE","OTHER"})
NUMBER=re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
DATE=re.compile(r"[0-9]{1,2}/[0-9]{1,2}(?:/[0-9]{2}|/[0-9]{4})?")
TIME=re.compile(r"[0-9]{1,2}:[0-9]{2}(?:\s*(?:AM|PM))?",re.I)

def _coord(x):
    return type(x) in (int,float) and math.isfinite(x) and 0<=x<=1

def _edges(values,limit):
    if not isinstance(values,(tuple,list)) or not 2<=len(values)<=limit or not all(_coord(v) for v in values):
        raise ValueError("GRID_LIMIT")
    if any(b-a<.005 for a,b in zip(values,values[1:])):raise ValueError("GRID_ORDER_OR_SPACING")
    return tuple(values)

def _box(b):
    if not isinstance(b,(tuple,list)) or len(b)!=4 or not all(_coord(x) for x in b) or not (b[0]<b[2] and b[1]<b[3]):
        raise ValueError("INVALID_OCCLUSION")
    return tuple(b)

def _intersects(a,b):
    return max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3])

def _contains(a,b):
    return a[0]<=b[0] and a[1]<=b[1] and a[2]>=b[2] and a[3]>=b[3]

def _read_cell(items,occluded):
    ids=[r["id"] for r in items]
    if occluded:state="OCCLUDED_REVIEW"
    elif not items:state="NO_RECOGNIZED_TEXT"
    elif len(items)!=1:state="MULTIPLE_CANDIDATES_REVIEW"
    elif items[0]["flags"] or "[unreadable]" in items[0]["text"].casefold():state="UNREADABLE_OR_FLAGGED"
    else:state="UNVERIFIED_TEXT"
    return {"state":state,"row_ids":ids,
            "text_as_written":items[0]["text"] if state=="UNVERIFIED_TEXT" else None}

def review_table(principal,record,registry,sources,*,source_sha256,page,derivative_sha256,
                 panel,x_edges,y_edges,has_reference_range=True,has_time_row=False,
                 occlusions=(),attest_grid=False,facts=(),retired=()):
    require(principal,"verify_fact",record,registry)
    if attest_grid is not True:raise PermissionError("GRID_REVIEW_REQUIRED")
    if not isinstance(panel,str) or panel not in PANELS or type(page) is not int or page<1:
        raise ValueError("INVALID_TABLE")
    if type(has_reference_range) is not bool or type(has_time_row) is not bool:raise ValueError("INVALID_GRID_FLAGS")
    if not isinstance(occlusions,(tuple,list)) or len(occlusions)>16:raise ValueError("OCCLUSION_LIMIT")
    obscured=[_box(b) for b in occlusions]
    xs=_edges(x_edges,19);ys=_edges(y_edges,66)
    first=2 if has_reference_range else 1;start=2 if has_time_row else 1
    if len(xs)-1<=first or len(ys)-1<=start:raise ValueError("INSUFFICIENT_GRID")
    tr=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    source=next((s for s,_ in sources if s.sha256==source_sha256),None)
    if source is None or page>len(source.pages):raise ValueError("TABLE_SOURCE_NOT_FOUND")
    prepared=source.pages[page-1]
    if prepared.derivative_sha256!=derivative_sha256:raise ValueError("TABLE_DERIVATIVE_MISMATCH")
    state=next(s for s in tr["manifest"] if s["source_sha256"]==source_sha256)["pages"][page-1]["state"]
    if tr["quarantine_reasons"] or state!="TRANSCRIBED_UNVERIFIED":
        require(principal,"verify_fact",record,registry)
        return {"status":"QUARANTINED_OR_MISSING","source_state":state,"quarantine_reasons":tr["quarantine_reasons"],
                "transcript_digest":tr["digest"],"columns":[],"rows":[],"unassigned":[],"promotion_allowed":False,"final_export_allowed":False}
    cells={(i,j):[xs[j],ys[i],xs[j+1],ys[i+1]] for i in range(len(ys)-1) for j in range(len(xs)-1)}
    items={k:[] for k in cells};unassigned=[]
    grid=[xs[0],ys[0],xs[-1],ys[-1]]
    for row in tr["rows"]:
        if row["source_sha256"]!=source_sha256 or row["page"]!=page:continue
        box=_union([_display_box(a["bbox"],prepared.orientation) for a in row["anchors"]])
        if not _intersects(box,grid):continue
        matched=[k for k,v in cells.items() if _contains(v,box)]
        if len(matched)!=1:
            unassigned.append({"row_id":row["id"],"reason":"CROSSES_CELL_BOUNDARY","display_box":box})
            continue
        items[matched[0]].append(row)
    read={}
    for k,b in cells.items():
        read[k]=_read_cell(items[k],any(_intersects(b,o) for o in obscured))
    columns=[]
    for j in range(first,len(xs)-1):
        header=read[0,j];raw=header["text_as_written"]
        time=read[1,j] if has_time_row else None
        columns.append({"column":j,"date":header,"time":time,
            "date_status":"AS_WRITTEN_REVIEW" if raw and DATE.fullmatch(raw.strip()) else "MISSING_OR_UNPARSED_REVIEW",
            "time_status":("AS_WRITTEN_REVIEW" if time["text_as_written"] and TIME.fullmatch(time["text_as_written"].strip()) else "MISSING_OR_UNPARSED_REVIEW") if time else "NOT_PROVIDED"})
    rows=[]
    for i in range(start,len(ys)-1):
        label=read[i,0];reference=read[i,1] if has_reference_range else None
        values=[]
        for j in range(first,len(xs)-1):
            cell=read[i,j];raw=cell["text_as_written"]
            values.append({"column":j,**cell,"number_as_written":raw.strip() if raw and NUMBER.fullmatch(raw.strip()) else None,
                "unit_verified":False,"clinical_date_verified":False})
        rows.append({"row":i,"label":label,"reference_range":reference,"values":values})
    require(principal,"verify_fact",record,registry)
    return {"status":"REVIEW_REQUIRED","panel":panel,"source_sha256":source_sha256,"page":page,
        "derivative_sha256":derivative_sha256,"transcript_digest":tr["digest"],
        "grid":{"x_edges":list(xs),"y_edges":list(ys),"occlusions":[list(o) for o in obscured]},
        "columns":columns,"rows":rows,"unassigned":unassigned,
        "empty_cell_means":"NO_RECOGNIZED_TEXT_NOT_CONFIRMED_BLANK",
        "promotion_allowed":False,"final_export_allowed":False}
