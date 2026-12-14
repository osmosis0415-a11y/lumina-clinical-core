"""Source-bound specialty review checklists; not a diagnosis or drafting engine.
Department must be explicitly selected. All extracted text is unverified.
"""
import re
from dsa.access_control import require
from dsa.dual_extraction import build_transcript
from dsa.form_layout import analyze_forms

# Explicit labels with a value on the SAME recognized line. A label alone
# is a heading, not evidence that a field is filled.
COMMON={
    "complaints":r"(?:CHIEF COMPLAINTS?|PRESENTING COMPLAINTS?)",
    "history":r"(?:HISTORY OF PRESENTING ILLNESS|PAST HISTORY|MEDICAL HISTORY|SURGICAL HISTORY)",
    "vitals":r"(?:BP|PULSE|PR|RR|TEMP(?:ERATURE)?|SPO2)",
    "examination":r"(?:GENERAL PHYSICAL EXAMINATION|SYSTEMIC EXAMINATION|CVS|CNS|RS)",
    "diagnosis_documented":r"(?:PROVISIONAL DIAGNOSIS|FINAL DIAGNOSIS|DIAGNOSIS)",
    "investigations":r"(?:INVESTIGATIONS?|CBC|RFT|LFT|ABG|CRP|HB|CREATININE)",
    "medication_documentation":r"(?:MEDICATIONS?|TREATMENT|DRUG|DOSE)",
    "progress":r"(?:PROGRESS NOTES?|HOSPITAL COURSE)",
    "plan":r"(?:PLAN OF CARE|PLAN)",
    "follow_up":r"(?:FOLLOW[- ]?UP|ADVICE)",
}
OBG={
    "menstrual_history":r"(?:LMP|MENARCHE|MENSTRUAL HISTORY)",
    "pregnancy_dating":r"(?:EDD|POG|GESTATIONAL AGE)",
    "obstetric_history":r"(?:OBSTETRIC HISTORY|OBSTETRIC SCORE|GRAVIDA|PARITY)",
    "fetal_assessment":r"(?:FHR|CTG|FETAL HEART RATE)",
    "obstetric_examination":r"(?:PER ABDOMEN|PER SPECULUM|PER VAGINAL EXAMINATION|PELVIC ASSESSMENT)",
    "operative_indication":r"INDICATIONS?",
    "operative_procedure":r"(?:OPERATION DONE|PROCEDURE)",
    "operative_findings":r"(?:FINDINGS|OPERATIVE FINDINGS)",
    "postoperative_course":r"(?:POD|POSTOPERATIVE COURSE|POSTOPERATIVE DAY)",
    "delivery_documentation":r"(?:MODE OF DELIVERY|DELIVERY DETAILS|BIRTH DETAILS)",
}
PROFILES={"general_medicine":{**COMMON},"obg":{**COMMON,**OBG}}
REVIEW_ONLY=("NOT DOCUMENTED","NOT AVAILABLE","UNKNOWN","NOT RECORDED","N/A","NA","-","—")
# These are optional documentation review categories, not a clinical
# requirement that every patient has a finding in each category.
def review_specialty(principal,record,registry,sources,*,department,facts=(),retired=()):
    require(principal,"verify_fact",record,registry)
    if not isinstance(department,str) or department not in PROFILES:raise ValueError("UNSUPPORTED_REVIEW_DEPARTMENT")
    facts,retired=tuple(facts),tuple(retired)
    tr=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    form=analyze_forms(principal,record,registry,sources,facts=facts,retired=retired)
    if form["transcript_digest"]!=tr["digest"]:raise ValueError("TRANSCRIPT_CHANGED")
    groups={k:[] for k in PROFILES[department]}
    patterns={k:re.compile(r"^("+v+r")\s*[:=]\s*(\S.*)$",re.I) for k,v in PROFILES[department].items()}
    excluded=[];unassigned=[];missing_statements=[]
    pages={(p["source_sha256"],p["page"]):p for p in form["pages"]}
    mismatch=[]
    incompatible="MEDICINE_CASE_SHEET" if department=="obg" else "OBG_ASSESSMENT"
    for p in form["pages"]:
        if p["form_hint"]==incompatible:mismatch.append({"source_sha256":p["source_sha256"],"page":p["page"],"form_hint":p["form_hint"]})
    for row in tr["rows"]:
        rid=row["id"];p=pages[row["source_sha256"],row["page"]]
        if tr["quarantine_reasons"] or row["flags"] or "[unreadable]" in row["text"].casefold() or p["form_hint"]==incompatible:
            excluded.append(rid);continue
        matches=[(k,m) for k,pattern in patterns.items() if (m:=pattern.fullmatch(row["text"].strip()))]
        if len(matches)!=1:
            unassigned.append(rid);continue
        k,m=matches[0]
        item={"row_id":rid,"source_sha256":row["source_sha256"],"page":row["page"],"label_as_written":m.group(1),
              "literal_text":row["text"],"value_as_written":m.group(2),"status":"REVIEW_REQUIRED"}
        if m.group(2).strip().upper() in REVIEW_ONLY:
            missing_statements.append({"category":k,**item});continue
        groups[k].append(item)
    require(principal,"verify_fact",record,registry)
    return {"department":department,"transcript_digest":tr["digest"],"groups":groups,
            "categories_without_candidates":[k for k,v in groups.items() if not v],
            "explicit_missing_statements":missing_statements,"excluded_rows":excluded,"unassigned_rows":unassigned,
            "department_mismatch_pages":mismatch,"procedure_discrepancies":form["discrepancies"],
            "quarantine_reasons":tr["quarantine_reasons"],
            "status":"QUARANTINED" if tr["quarantine_reasons"] else "REVIEW_REQUIRED",
            "clinical_completeness_verified":False,"promotion_allowed":False,"final_export_allowed":False}
