"""Experimental review hints for already recognized text, not handwriting OCR.
No expansion replaces the source, establishes an assertion, or creates a fact.
All dictionary meanings are illustrative candidate interpretations requiring
local clinician confirmation; unknown shorthand remains untouched.
"""
import re
from dsa.access_control import require
from dsa.dual_extraction import build_transcript

VERSION="shorthand-review-v1"
# Case-sensitive aliases deliberately avoid common English words, e.g. 'no'.
# Even a single listed meaning is not a verified interpretation.
ALIASES={
    "c/o":("HISTORY",("complains of",)),
    "h/o":("HISTORY",("history of",)),
    "k/c/o":("HISTORY",("known case of",)),
    "N/K/C/O":("NEGATION_SCOPE",("not a known case of",)),
    "NAD":("AMBIGUOUS",("no abnormality detected","no acute distress")),
    "O/E":("EXAMINATION",("on examination",)),
    "P/A":("EXAMINATION",("per abdomen",)),
    "P/V":("AMBIGUOUS",("per vaginam","per vaginal examination")),
    "S/P":("TEMPORAL",("status post",)),
    "POD":("TEMPORAL",("postoperative day",)),
    "LSCS":("PROCEDURE",("lower segment caesarean section",)),
    "LMP":("OBG",("last menstrual period",)),
    "EDD":("OBG",("expected date of delivery",)),
    "POG":("OBG",("period of gestation",)),
    "FHR":("OBG",("fetal heart rate",)),
    "CTG":("OBG",("cardiotocography",)),
    "PPH":("OBG",("postpartum haemorrhage",)),
    "B/L":("LATERALITY",("bilateral",)),
    "L":("AMBIGUOUS",("left","litre")),
    "R":("LATERALITY",("right",)),
    "PR":("AMBIGUOUS",("pulse rate","per rectum")),
    "RR":("AMBIGUOUS",("respiratory rate","relative risk")),
    "BP":("EXAMINATION",("blood pressure",)),
    "CBC":("INVESTIGATION",("complete blood count",)),
    "TLC":("AMBIGUOUS",("total leukocyte count","total lung capacity")),
    "RFT":("INVESTIGATION",("renal function tests",)),
    "LFT":("INVESTIGATION",("liver function tests",)),
    "ABG":("INVESTIGATION",("arterial blood gas",)),
    "OD":("HIGH_RISK_MEDICATION",("once daily","right eye")),
    "BD":("MEDICATION",("twice daily",)),
    "TDS":("MEDICATION",("three times daily",)),
    "HS":("HIGH_RISK_MEDICATION",("at bedtime","half strength")),
    "SOS":("MEDICATION",("as needed",)),
    "U":("HIGH_RISK_MEDICATION",("unit",)),
    "IU":("HIGH_RISK_MEDICATION",("international unit",)),
    "SC":("HIGH_RISK_MEDICATION",("subcutaneous",)),
}
# Match exact spans with word boundaries; prefer longest alias at same position.
PATTERN=re.compile(r"(?<![\w/])(?:"+"|".join(re.escape(k) for k in sorted(ALIASES,key=lambda k:(-len(k),k)))+r")(?![\w/])")
SYMBOLS=re.compile(r"[⊕⊖±↑↓✓✔✗✘]|(?<!\w)[+-](?!\w)|(?<![\d.])\d+\s*-\s*\d+\s*-\s*\d+(?![\d.])|(?<!\w)[Gg]\d+[Pp]\d+(?:[Ll]\d+)?(?:[Aa]\d+)?(?!\w)")
NEGATION=re.compile(r"\b(?:no|not|negative|denies|absent|held|withheld|stopped)\b",re.I)
MAX_HINTS=10000

def _hints(text):
    if not isinstance(text,str) or len(text)>4000:raise ValueError("TEXT_LIMIT")
    out=[]
    for m in PATTERN.finditer(text):
        category,meanings=ALIASES[m.group()]
        out.append({"start":m.start(),"end":m.end(),"literal":m.group(),"category":category,
            "candidate_meanings":list(meanings),"status":"REVIEW_REQUIRED"})
    for m in SYMBOLS.finditer(text):
        token=m.group()
        category="OBSTETRIC_SCORE_REVIEW" if token[0] in "Gg" else "DOSE_OR_SEQUENCE_REVIEW" if token[0].isdigit() else "SYMBOL_REVIEW"
        out.append({"start":m.start(),"end":m.end(),"literal":token,"category":category,
                    "candidate_meanings":[],"status":"REVIEW_REQUIRED"})
    for m in NEGATION.finditer(text):
        out.append({"start":m.start(),"end":m.end(),"literal":m.group(),"category":"NEGATION_SCOPE",
                    "candidate_meanings":[],"status":"REVIEW_REQUIRED"})
    return sorted(out,key=lambda h:(h["start"],h["end"],h["category"]))

def review_shorthand(principal,record,registry,sources,*,facts=(),retired=()):
    require(principal,"verify_fact",record,registry)
    tr=build_transcript(principal,record,registry,sources,facts=facts,retired=retired)
    result=[];excluded=[];count=0
    for row in tr["rows"]:
        if tr["quarantine_reasons"] or row["flags"] or "[unreadable]" in row["text"].casefold():
            excluded.append(row["id"]);continue
        hints=_hints(row["text"]);count+=len(hints)
        if count>MAX_HINTS:raise ValueError("HINT_LIMIT")
        if hints:result.append({"row_id":row["id"],"source_sha256":row["source_sha256"],"page":row["page"],
                                "literal_text":row["text"],"hints":hints})
    require(principal,"verify_fact",record,registry)
    return {"version":VERSION,"transcript_digest":tr["digest"],"rows":result,"excluded_rows":excluded,
            "quarantine_reasons":tr["quarantine_reasons"],"status":"QUARANTINED" if tr["quarantine_reasons"] else "REVIEW_REQUIRED",
            "automatic_expansion":False,"assertions_verified":False,"promotion_allowed":False,"final_export_allowed":False}
