"""Experimental hospital-form layout hints, not automatic clinical extraction.
Only trusted prepared sources and existing evidence; no image transfer or new
model invocation. Never modifies original transcription, anchors or facts.
"""
import re
from dsa.dual_extraction import build_transcript
from dsa.access_control import require
from dsa.source_review import _display_box

HEADERS={
    "ADMISSION_RECORD":r"ADMISSION RECORD(?:\s*\[IP\]|\s*\(IP\))?",
    "OBG_ASSESSMENT":r"OBG INITIAL ASSESSMENT SHEET",
    "MEDICINE_CASE_SHEET":r"(?:DEPARTMENT OF )?GENERAL MEDICINE CASE SHEET",
    "OPERATION_REPORT":r"OPERATION REPORT",
    "PROGRESS_RECORD":r"PATIENT PROGRESS RECORD",
}
SECTIONS={
    "admission":r"ADMISSION (?:DATE|RECORD)",
    "complaints":r"CHIEF COMPLAINTS?",
    "present_illness":r"HISTORY OF PRESENTING ILLNESS",
    "pregnancy_history":r"HISTORY OF PRESENT PREGNANCY",
    "obstetric_history":r"OBSTETRICS? HISTORY",
    "menstrual_history":r"MENSTRUAL HISTORY",
    "past_history":r"(?:PAST HISTORY|MEDICAL\s*/\s*SURGICAL HISTORY)",
    "treatment_history":r"TREATMENT HISTORY",
    "personal_history":r"PERSONAL HISTORY",
    "family_history":r"FAMILY HISTORY",
    "examination":r"(?:GENERAL PHYSICAL EXAMINATION|SYSTEMIC EXAMINATION|PER ABDOMEN|PER SPECULUM|PER VAGINAL EXAMINATION|PELVIC ASSESSMENT)",
    "diagnosis":r"(?:PROVISIONAL|FINAL) DIAGNOSIS",
    "indication":r"INDICATIONS?",
    "procedure":r"(?:OPERATION DONE|PROCEDURE|DESCRIPTION OF OPERATION)",
    "findings":r"FINDINGS",
    "investigations":r"(?:INVESTIGATIONS? CHART|OUTSIDE INVESTIGATIONS?)",
    "progress":r"PROGRESS NOTES",
    "plan":r"PLAN OF CARE",
    "discharge":r"DISCHARGE STATUS",
}
# Narrow explicit phrases only. Do not infer procedure occurrence from the
# operation title, intent, consent, abbreviations, or absence of mention.
PROCEDURE=re.compile(r"(?<![A-Za-z])(?:BILATERAL|B\s*/\s*L)\s+TUBECTOMY\s+(NOT DONE|DONE)(?![A-Za-z])",re.I)
IDENTITY_HEADER=re.compile(r"^(?:PATIENT NAME|NAME OF THE PATIENT|UHID(?: NO\.?)?|HOSPITAL NO\.?|IP NO\.?)(?:\s*[:=]|$)",re.I)

def _normalized(text):
    return " ".join(text.upper().split()).rstrip(":").strip()

def _union(boxes):
    return [min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]

def _column(box,divider):
    # Crossing a visible column boundary is ambiguous, not a reason to cut text.
    if divider is None:return "UNASSIGNED"
    if box[2]<=divider:return "LEFT"
    if box[0]>=divider:return "RIGHT"
    return "CROSSES_BOUNDARY"

def analyze_forms(principal,record,registry,sources,*,facts=(),retired=()):
    transcript=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    source_by_hash={s.sha256:s for s,_ in sources}
    pages=[];observations=[]
    for item in transcript["manifest"]:
        sha=item["source_sha256"];source=source_by_hash[sha]
        for page in item["pages"]:
            number=page["page"];original=source.pages[number-1]
            raw=[r for r in transcript["rows"] if r["source_sha256"]==sha and r["page"]==number]
            located=[(r,_union([_display_box(a["bbox"],original.orientation) for a in r["anchors"]])) for r in raw]
            usable=[(r,b) for r,b in located if not r["flags"] and "[unreadable]" not in r["text"].casefold()]
            kinds={}
            for r,b in usable:
                if b[1]>.35:continue
                for kind,pattern in HEADERS.items():
                    if re.fullmatch(pattern,_normalized(r["text"])):
                        kinds.setdefault(kind,[]).append(r["id"])
            labels=[]
            for r,b in usable:
                for section,pattern in SECTIONS.items():
                    if re.fullmatch(pattern,_normalized(r["text"])):
                        labels.append({"section":section,"row_id":r["id"],"box":b})
                        break
            progress=[h for h in labels if h["section"]=="progress"]
            plan=[h for h in labels if h["section"]=="plan"]
            divider=None
            if len(progress)==len(plan)==1:
                a,c=progress[0]["box"],plan[0]["box"]
                if abs((a[1]+a[3])-(c[1]+c[3]))<=.08 and a[2]<c[0]:
                    # This is a tentative geometric separator, not a detected printed rule.
                    divider=(a[2]+c[0])/2
            locations=[]
            for r,b in located:
                col=_column(b,divider)
                own=[h for h in labels if h["row_id"]==r["id"]]
                preceding=[h for h in labels if h["box"][3]<=b[1]
                    and h["box"][0]<b[2] and h["box"][2]>b[0]
                    and (divider is None or _column(h["box"],divider)==col)]
                hint=None;header=None
                if own:hint=own[0]["section"];header=r["id"]
                elif preceding and col!="CROSSES_BOUNDARY" and not r["flags"]:
                    ordered=sorted(preceding,key=lambda h:h["box"][3],reverse=True)
                    if len(ordered)==1 or ordered[0]["box"][3]-ordered[1]["box"][3]>.015:
                        hint=ordered[0]["section"];header=ordered[0]["row_id"]
                locations.append({"row_id":r["id"],"display_box":b,"column_hint":col,"section_hint":hint,
                    "heading_row_id":header,"status":"REVIEW_REQUIRED"})
                if not r["flags"]:
                    for m in PROCEDURE.finditer(r["text"]):
                        observations.append({"row_id":r["id"],"source_sha256":sha,"page":number,
                            "statement_as_written":m.group(0),"status_hint":"NOT_DONE" if m.group(1).upper()=="NOT DONE" else "DONE"})
            # Multiple header candidates, or absent headings, cannot choose a form.
            kind=next(iter(kinds)) if len(kinds)==1 else "UNKNOWN_OR_AMBIGUOUS"
            if page["state"]!="TRANSCRIBED_UNVERIFIED":kind="UNAVAILABLE_OR_QUARANTINED"
            pages.append({"source_sha256":sha,"page":number,"source_state":page["state"],
                "form_hint":kind,"header_candidates":kinds,"headings":labels,"row_locations":locations,
                "tentative_column_divider":divider,"quality_warnings":list(original.warnings),
                "identity_label_rows":[r["id"] for r,b in usable if IDENTITY_HEADER.search(r["text"].strip())],
                "identity_confirmed":False,"status":"REVIEW_REQUIRED"})
    discrepancies=[]
    if {x["status_hint"] for x in observations}=={"DONE","NOT_DONE"}:
        discrepancies.append({"kind":"POTENTIAL_PROCEDURE_STATUS_DISCREPANCY",
            "observations":observations,"resolution":"CLINICIAN_RECONCILIATION_REQUIRED"})
    require(principal,"ai_request",record,registry)
    return {"transcript_digest":transcript["digest"],"pages":pages,"procedure_statement_hints":observations,
        "discrepancies":discrepancies,"quarantine_reasons":transcript["quarantine_reasons"],
        "status":"QUARANTINED" if transcript["quarantine_reasons"] else "REVIEW_REQUIRED",
        "promotion_allowed":False,"final_export_allowed":False}
