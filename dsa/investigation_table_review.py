"""Conservative laboratory-table geometry proposals, never verified observations.

Requires separate localized OCR rows for headings, date labels, test labels and
cells. No pixel segmentation, model calls, or mutation of clinical facts.
"""
import re
from datetime import date
from dsa.access_control import require
from dsa.dual_extraction import build_transcript
from dsa.source_review import _display_box

PANELS = {
    "CBC": r"(?:COMPLETE )?HAEMOGRAM|(?:COMPLETE )?HEMOGRAM|CBC",
    "RFT": r"RFT|RENAL FUNCTION TESTS?",
    "LFT": r"LFT|LIVER FUNCTION TESTS?",
    "COAGULATION": r"COAGULATION PROFILE",
    "ABG": r"ABG(?: ANALYSIS\s*-\s*VALUE REPORT\s*-\s*RECORD)?",
    "URINE": r"URINE ROUTINE",
    "CARDIAC": r"BASIC CARDIAC PROFILE|CARDIAC PROFILE",
    "THYROID": r"THYROID PROFILE",
}
# Panel-specific aliases avoid conflating ABG and serum observations.
LABELS = {
    "CBC": {"HB":"hemoglobin","RBC":"rbc","PCV":"pcv","MCV":"mcv",
            "MCH":"mch","MCHC":"mchc","RDW":"rdw","TLC":"wbc","WBC":"wbc",
            "PLATELETS":"platelets","PLT":"platelets","ESR":"esr",
            "NEUTROPHILS":"neutrophils","LYMPHOCYTES":"lymphocytes"},
    "RFT": {"BL. UREA":"urea","BLOOD UREA":"urea","S. CR":"creatinine",
            "SERUM CREATININE":"creatinine","S. NA":"sodium","SERUM SODIUM":"sodium",
            "S. K":"potassium","SERUM POTASSIUM":"potassium","S. CL":"chloride"},
    "LFT": {"T.BIL":"total_bilirubin","D.BIL":"direct_bilirubin","SGOT":"ast",
            "SGPT":"alt","ALP":"alp","T.PROTEIN":"total_protein","ALBUMIN":"albumin",
            "GLOBULIN":"globulin","A/G RATIO":"ag_ratio","GGT":"ggt"},
    "COAGULATION": {"PT":"pt","APTT":"aptt","INR":"inr","BT":"bt","CT":"ct"},
    "ABG": {"PH":"ph","PCO2":"pco2","PO2":"po2","SO2":"so2","HCO3":"hco3",
            "BE (ETF)":"base_excess","NA+":"sodium","K+":"potassium","CA2+":"ionized_calcium",
            "CL-":"chloride","HB":"hemoglobin","HCT":"hematocrit","AG":"anion_gap",
            "LAC":"lactate","FIO2":"fio2","P/F RATIO":"pf_ratio","VT":"tidal_volume",
            "MV":"minute_ventilation","RR":"respiratory_rate","TIME":"sample_time"},
    "URINE": {"PROTEIN":"protein","SUGAR":"sugar","RBC":"rbc","WBC":"wbc",
              "KETONES":"ketones","ACR":"acr"},
    "CARDIAC": {"CALCIUM":"calcium","PO4":"phosphate","MG":"magnesium",
                "IRON":"iron","FERRITIN":"ferritin","TRANS FERRIN":"transferrin"},
    "THYROID": {"T3":"t3","T4":"t4","TSH":"tsh"},
}
DATE = re.compile(r"(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?")
CELL = re.compile(r"(?:[+-]?\d+(?:\.\d+)?%?|[1-4]\+|[+-]VE|NEGATIVE|POSITIVE)")
TIME = re.compile(r"(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[AP]M)?")

def _norm(s):
    return " ".join(s.upper().split()).rstrip(":").strip()

def _valid_date(s):
    m = DATE.fullmatch(s)
    if not m:
        return False
    day, month, year = m.groups()
    try:
        # Missing or abbreviated year is never expanded in output.
        date(int(year) if year and len(year)==4 else 2000+int(year or 0),
             int(month), int(day))
        return True
    except ValueError:
        return False

def _same_band(a,b):
    overlap = min(a[3],b[3])-max(a[1],b[1])
    return overlap > 0 and overlap >= .5*min(a[3]-a[1],b[3]-b[1])

def _in_col(cell, header):
    # Deliberately narrow: overlapping neighboring headers abstain.
    center = (cell[0]+cell[2])/2
    return header[0] <= center <= header[2]

def _panel_kind(text):
    matches=[key for key,pattern in PANELS.items() if re.fullmatch(pattern,text)]
    return matches[0] if len(matches)==1 else None

def _page_hints(rows):
    """Internal geometry helper. rows: trusted, localized, unflagged OCR tokens."""
    headings = [(r,_panel_kind(_norm(r["text"]))) for r in rows]
    headings = [(r,k) for r,k in headings if k]
    headings.sort(key=lambda x:x[0]["box"][1])
    cells=[]; notes=[]; used=set()
    if any(_same_band(a[0]["box"],b[0]["box"]) for a,b in zip(headings,headings[1:])):
        return [], ["OVERLAPPING_PANEL_HEADINGS"]
    for i,(heading,kind) in enumerate(headings):
        lower=heading["box"][3]
        upper=headings[i+1][0]["box"][1] if i+1<len(headings) else 1
        group=[r for r in rows if r["box"][1]>=lower and r["box"][3]<=upper]
        date_labels=[r for r in group if _norm(r["text"])=="DATE"]
        if len(date_labels)!=1:
            notes.append("DATE_HEADER_MISSING_OR_AMBIGUOUS:"+heading["id"]);continue
        label=date_labels[0]
        columns=[r for r in group if _valid_date(r["text"].strip()) and
                 _same_band(r["box"],label["box"]) and r["box"][0]>label["box"][2]]
        columns.sort(key=lambda r:r["box"][0])
        if not columns or any(a["box"][2]>=b["box"][0] for a,b in zip(columns,columns[1:])):
            notes.append("DATE_COLUMNS_MISSING_OR_AMBIGUOUS:"+heading["id"]);continue
        tests=[r for r in group if _norm(r["text"]) in LABELS[kind] and
               r["box"][2]<columns[0]["box"][0] and r["box"][1]>=label["box"][3]]
        pending=[]
        for row in group:
            raw=row["text"].strip()
            if not CELL.fullmatch(raw.upper()) and not (kind=="ABG" and TIME.fullmatch(raw.upper())):
                continue
            if row["box"][1]<label["box"][3]:continue
            rr=[t for t in tests if t["box"][2]<row["box"][0] and _same_band(t["box"],row["box"])]
            cc=[c for c in columns if _in_col(row["box"],c["box"])]
            if len(rr)!=1 or len(cc)!=1:continue
            test,col=rr[0],cc[0]
            test_key=LABELS[kind][_norm(test["text"])]
            if (test_key=="sample_time") != bool(TIME.fullmatch(raw.upper())):continue
            pending.append({"panel":kind,"panel_row_id":heading["id"],"test":test_key,
                 "test_row_id":test["id"],"date_row_id":col["id"],"date_as_written":col["text"],
                 "cell_row_id":row["id"],"value_as_written":row["text"],"status":"REVIEW_REQUIRED"})
        # Repeated competing values are surfaced rather than selected.
        for p in pending:
            p["cell_conflict"]=sum((q["test_row_id"],q["date_row_id"])==
                (p["test_row_id"],p["date_row_id"]) for q in pending)>1
            cells.append(p);used.add(p["cell_row_id"])
    return cells,notes

def analyze_investigation_tables(principal,record,registry,sources,*,facts=(),retired=()):
    transcript=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    pages=[]
    if not transcript["quarantine_reasons"]:
        for source,_ in sources:
            for page in source.pages:
                rows=[]
                for r in transcript["rows"]:
                    if r["source_sha256"]!=source.sha256 or r["page"]!=page.number:continue
                    if r["flags"] or "[unreadable]" in r["text"].casefold() or len(r["anchors"])!=1:continue
                    rows.append({"id":r["id"],"text":r["text"],
                        "box":_display_box(r["anchors"][0]["bbox"],page.orientation)})
                hints,notes=_page_hints(rows)
                pages.append({"source_sha256":source.sha256,"page":page.number,"cells":hints,
                              "notes":notes,"status":"REVIEW_REQUIRED"})
    require(principal,"ai_request",record,registry)
    return {"transcript_digest":transcript["digest"],"pages":pages,
            "quarantine_reasons":transcript["quarantine_reasons"],
            "status":"QUARANTINED" if transcript["quarantine_reasons"] else "REVIEW_REQUIRED",
            "identity_confirmed":False,"promotion_allowed":False,"final_export_allowed":False}
