"""Clinical semantics, PHI detection, and strict field-level evidence grounding (Correction #1).

Replaces permissive token-overlap acceptance for critical clinical facts with
individual field-level checks for entities, medications (name, dose, unit, route,
frequency, date), and laboratory measurements (exact numeric token, unit, date).
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Tuple

from dsa.multimodal.schema import AbbreviationResolution, AssertionStatus

CLINICAL_ABBREVIATIONS: Dict[str, Tuple[bool, List[str]]] = {
    "c/o": (False, ["complains of"]),
    "h/o": (False, ["history of"]),
    "k/c/o": (False, ["known case of"]),
    "f/h/o": (False, ["family history of"]),
    "s/p": (False, ["status post"]),
    "r/o": (False, ["rule out"]),
    "ddx": (False, ["differential diagnosis"]),
    "d/d": (False, ["differential diagnosis"]),
    "o/e": (False, ["on examination"]),
    "nad": (False, ["no abnormality detected"]),
    "nkda": (False, ["no known drug allergies"]),
    "sob": (False, ["shortness of breath"]),
    "doe": (False, ["dyspnea on exertion"]),
    "htn": (False, ["hypertension"]),
    "t2dm": (False, ["type 2 diabetes mellitus"]),
    "dm": (True, ["diabetes mellitus", "dermatomyositis", "diastolic murmur"]),
    "cad": (False, ["coronary artery disease"]),
    "ckd": (False, ["chronic kidney disease"]),
    "aki": (False, ["acute kidney injury"]),
    "copd": (False, ["chronic obstructive pulmonary disease"]),
    "uti": (False, ["urinary tract infection"]),
    "lrti": (False, ["lower respiratory tract infection"]),
    "urti": (False, ["upper respiratory tract infection"]),
    "cbc": (False, ["complete blood count"]),
    "lft": (False, ["liver function test"]),
    "rft": (False, ["renal function test"]),
    "abg": (False, ["arterial blood gas"]),
    "ecg": (False, ["electrocardiogram"]),
    "cxr": (False, ["chest X-ray"]),
    "usg": (False, ["ultrasonography"]),
    "ct": (True, ["computed tomography", "chest tube", "clotting time"]),
    "ms": (True, ["morphine sulfate", "multiple sclerosis", "mitral stenosis", "magnesium sulfate"]),
    "od": (True, ["once daily", "right eye (oculus dexter)", "overdose"]),
    "os": (True, ["left eye (oculus sinister)", "overall survival"]),
    "ou": (False, ["both eyes (oculus uterque)"]),
    "bd": (False, ["twice daily (bis in die)"]),
    "bid": (False, ["twice daily"]),
    "tds": (False, ["three times daily (ter die sumendum)"]),
    "tid": (False, ["three times daily"]),
    "qid": (False, ["four times daily"]),
    "hs": (True, ["at bedtime (hora somni)", "half-strength", "hidradenitis suppurativa"]),
    "sos": (False, ["if needed (si opus sit)"]),
    "prn": (False, ["as needed (pro re nata)"]),
    "stat": (False, ["immediately"]),
    "po": (False, ["by mouth (per os)"]),
    "iv": (False, ["intravenous"]),
    "im": (False, ["intramuscular"]),
    "sc": (True, ["subcutaneous", "sickle cell"]),
    "sl": (False, ["sublingual"]),
    "pr": (True, ["per rectum", "pulse rate"]),
    "bp": (False, ["blood pressure"]),
    "hr": (False, ["heart rate"]),
    "rr": (False, ["respiratory rate"]),
    "spo2": (False, ["peripheral oxygen saturation"]),
    "u": (True, ["units (ISMP error-prone abbreviation — verify verbatim)", "urinary"]),
    "qd": (True, ["every day (ISMP error-prone — easily confused with QID)"]),
    "qod": (True, ["every other day (ISMP error-prone — easily confused with QD/QID)"]),
    "kcl": (False, ["potassium chloride"]),
    "npo": (False, ["nil per os (nothing by mouth)"]),
    "pod": (False, ["post-operative day"]),
}

NEGATION_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("no_h/o", re.compile(r"\bno\s+h/o\b", re.IGNORECASE)),
    ("no_c/o", re.compile(r"\bno\s+c/o\b", re.IGNORECASE)),
    ("denies", re.compile(r"\bdenies\b|\bdenied\b", re.IGNORECASE)),
    ("negative_for", re.compile(r"\bnegative\s+for\b|\bneg\s+for\b", re.IGNORECASE)),
    ("ruled_out", re.compile(r"\bruled\s+out\b", re.IGNORECASE)),
    ("absent", re.compile(r"\babsent\b|\bwithout\b|\bfree\s+of\b", re.IGNORECASE)),
    ("nad", re.compile(r"\bnad\b|\bno\s+abnormality\s+detected\b", re.IGNORECASE)),
    ("nkda", re.compile(r"\bnkda\b|\bno\s+known\s+drug\s+allerg", re.IGNORECASE)),
    ("nil", re.compile(r"\bnil\b", re.IGNORECASE)),
    ("no", re.compile(r"\bno\s+(?!known\s+history\s+excluding)[a-z]", re.IGNORECASE)),
    ("minus_marker", re.compile(r"\(\s*-\s*\)|\bve\s*-\b")),
]

UNCERTAINTY_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("query_mark", re.compile(r"(?:^|\s)\?\s*[a-zA-Z]")),
    ("rule_out", re.compile(r"\br/o\b|\brule\s+out\b|\bcannot\s+rule\s+out\b|\bto\s+exclude\b", re.IGNORECASE)),
    ("ddx", re.compile(r"\bddx\b|\bd/d\b|\bdifferential\b", re.IGNORECASE)),
    ("possible", re.compile(r"\bpossible\b|\bprobable\b|\bsuspected\b|\bsuspicious\s+for\b|\bquery\b|\blikely\b|\bversus\b|\bvs\.?\b", re.IGNORECASE)),
    ("equivocal", re.compile(r"\bequivocal\b|\bindeterminate\b|\buncertain\b", re.IGNORECASE)),
]

HISTORICAL_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("f/h/o", re.compile(r"\bf/h/o\b|\bfamily\s+history\s+of\b", re.IGNORECASE)),
    ("k/c/o", re.compile(r"\bk/c/o\b|\bknown\s+case\s+of\b", re.IGNORECASE)),
    ("h/o", re.compile(r"\bh/o\b|\bhistory\s+of\b|\bpast\s+history\b", re.IGNORECASE)),
    ("s/p", re.compile(r"\bs/p\b|\bstatus\s+post\b|\bpost[-\s]?op\b", re.IGNORECASE)),
]

CONDITIONAL_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("sos_prn", re.compile(r"\bsos\b|\bprn\b|\bif\s+needed\b|\bif\s+fever\b|\bif\s+pain\b|\bas\s+required\b", re.IGNORECASE)),
]

PHI_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone_number", re.compile(r"(?:\+?\d{1,3}[-\s]?)?(?:\(\d{3}\)|\d{3})[-\s]?\d{3}[-\s]?\d{4}\b")),
    ("gov_id_12digit", re.compile(r"\b\d{4}[-\s]\d{4}[-\s]\d{4}\b")),
    ("ssn_pattern", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("named_patient_field", re.compile(r"\bpatient\s*name\s*[:\-]\s*(?!synthetic|redacted|anonymous|test|de-?identified|\[)[A-Z][a-z]+\s+[A-Z][a-z]+", re.IGNORECASE)),
]

IDENTITY_ID_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("uhid", re.compile(r"\b(?:UHID|MRN|IP\s*NO|DE-IDENTIFIED\s*ID)\s*[:\-]\s*([A-Za-z0-9\-_]+)", re.IGNORECASE)),
    ("encounter", re.compile(r"\b(?:ENC|ENCOUNTER(?:\s*ID)?)\s*[:\-]\s*([A-Za-z0-9\-_]+)", re.IGNORECASE)),
]

_NUMERIC_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9.])")

_ROUTE_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "PO": ("po", "oral", "p/o", "by mouth"),
    "IV": ("iv", "i/v", "intravenous"),
    "IM": ("im", "i/m", "intramuscular"),
    "SC": ("sc", "s/c", "subcut", "subcutaneous"),
    "SL": ("sl", "sublingual"),
    "Topical": ("topical", "l/a", "local"),
    "Inhalation": ("inh", "inhalation"),
    "Nebulization": ("neb", "nebulization"),
    "PR": ("pr",),
    "NG": ("ng",),
}


@dataclass(frozen=True)
class AssertionAnalysis:
    status: AssertionStatus
    negation_cue: Optional[str] = None
    uncertainty_cue: Optional[str] = None


def detect_abbreviations(text: str) -> List[AbbreviationResolution]:
    results: List[AbbreviationResolution] = []
    seen: set[str] = set()
    for tok in re.findall(r"[A-Za-z0-9]+(?:/[A-Za-z0-9]+)*", text):
        key = tok.lower()
        if key in seen or key not in CLINICAL_ABBREVIATIONS:
            continue
        if key == "u" and tok != "U":
            continue
        seen.add(key)
        ambiguous, candidates = CLINICAL_ABBREVIATIONS[key]
        results.append(AbbreviationResolution(token=tok, ambiguous=ambiguous, candidates=list(candidates)))
    return results


def _extract_relevant_clause(text: str, target_term: Optional[str] = None) -> str:
    if not target_term:
        return text.strip()
    clauses = [c.strip() for c in re.split(r"[;|\n]+", text) if c.strip()]
    if len(clauses) <= 1:
        return text.strip()
    t_low = target_term.strip().lower()
    for clause in clauses:
        if t_low in clause.lower():
            return clause
    t_toks = set(re.findall(r"[a-z0-9]+", t_low))
    if t_toks:
        best = max(clauses, key=lambda c: len(t_toks & set(re.findall(r"[a-z0-9]+", c.lower()))))
        if t_toks & set(re.findall(r"[a-z0-9]+", best.lower())):
            return best
    return text.strip()


def analyze_assertion(text: str, target_term: Optional[str] = None) -> AssertionAnalysis:
    cleaned = _extract_relevant_clause(text, target_term)
    if not cleaned:
        return AssertionAnalysis(status=AssertionStatus.PRESENT)
    for name, pat in NEGATION_PATTERNS:
        if name == "ruled_out":
            m = pat.search(cleaned)
            if m:
                return AssertionAnalysis(status=AssertionStatus.ABSENT, negation_cue=m.group(0).strip())
    for _, pat in UNCERTAINTY_PATTERNS:
        m = pat.search(cleaned)
        if m:
            return AssertionAnalysis(status=AssertionStatus.UNCERTAIN, uncertainty_cue=m.group(0).strip())
    for _, pat in NEGATION_PATTERNS:
        m = pat.search(cleaned)
        if m:
            return AssertionAnalysis(status=AssertionStatus.ABSENT, negation_cue=m.group(0).strip())
    for name, pat in HISTORICAL_PATTERNS:
        if pat.search(cleaned):
            return AssertionAnalysis(
                status=AssertionStatus.FAMILY_HISTORY if name == "f/h/o" else AssertionStatus.HISTORICAL
            )
    for _, pat in CONDITIONAL_PATTERNS:
        if pat.search(cleaned):
            return AssertionAnalysis(status=AssertionStatus.CONDITIONAL)
    return AssertionAnalysis(status=AssertionStatus.PRESENT)


def scan_for_phi(text: str) -> List[str]:
    return sorted({f"POTENTIAL_PHI:{label}" for label, pat in PHI_PATTERNS if pat.search(text)})


def extract_identity_hints(text: str) -> Dict[str, str]:
    """Extract unverified identity markers from OCR text for wrong-patient quarantine checks."""
    hints: Dict[str, str] = {}
    for label, pat in IDENTITY_ID_PATTERNS:
        m = pat.search(text)
        if m:
            hints[label] = m.group(1).strip()
    return hints


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _word_tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())


def verify_exact_numeric_tokens(claim_text: str, evidence_text: str) -> List[str]:
    """Return list of numeric tokens present in claim_text that do NOT appear verbatim in evidence_text."""
    claim_nums = _NUMERIC_RE.findall(claim_text)
    if not claim_nums:
        return []
    ev_nums = set(_NUMERIC_RE.findall(evidence_text))
    return [n for n in claim_nums if n not in ev_nums]


def verify_entity_grounded(
    *,
    verbatim_text: str,
    raw_text_span: str,
    evidence_corpus: str,
    date_as_written: Optional[str] = None,
) -> Tuple[bool, List[str]]:
    """Field-level grounding check for clinical entities (replaces permissive 50% overlap)."""
    unsupported: List[str] = []
    if not verbatim_text.strip():
        return False, ["empty_verbatim_text"]

    norm_corpus = _normalize_ws(evidence_corpus)
    norm_span = _normalize_ws(raw_text_span)
    norm_verb = _normalize_ws(verbatim_text)

    # Raw text span must match source OCR tokens (100% of alphanumeric tokens present, and exact numeric tokens)
    corpus_tokens = set(_word_tokens(norm_corpus))
    verb_tokens = _word_tokens(norm_verb)
    if not verb_tokens:
        return False, ["no_substantive_tokens"]

    missing_tokens = [t for t in verb_tokens if t not in corpus_tokens]
    if missing_tokens:
        unsupported.append(f"verbatim_tokens_not_in_source:{','.join(missing_tokens)}")

    missing_nums = verify_exact_numeric_tokens(verbatim_text, evidence_corpus)
    if missing_nums:
        unsupported.append(f"numeric_mismatch:{','.join(missing_nums)}")

    # Verify raw_text_span itself is grounded (not fabricated context)
    if norm_span and norm_span not in norm_corpus:
        span_tokens = _word_tokens(norm_span)
        missing_span = [t for t in span_tokens if t not in corpus_tokens]
        if missing_span:
            unsupported.append(f"raw_span_ungrounded:{','.join(missing_span[:5])}")

    if date_as_written is not None and _normalize_ws(date_as_written) not in norm_corpus:
        unsupported.append(f"date_as_written_ungrounded:{date_as_written}")

    return len(unsupported) == 0, unsupported


def verify_medication_fields_grounded(
    *,
    drug_name_verbatim: str,
    dose_value: Optional[str],
    dose_unit: Optional[str],
    route: Optional[str],
    frequency: Optional[str],
    event_date_as_written: Optional[str],
    evidence_text: str,
) -> Tuple[bool, List[str]]:
    """Verify every individual medication field against source OCR evidence (Correction #1)."""
    unsupported: List[str] = []
    norm_ev = _normalize_ws(evidence_text)
    ev_tokens = set(_word_tokens(norm_ev))

    # 1. Drug name: every substantive token (>=2 chars) of drug_name_verbatim must exist in evidence
    drug_tokens = [t for t in _word_tokens(drug_name_verbatim) if len(t) >= 2]
    if not drug_tokens or any(t not in ev_tokens for t in drug_tokens):
        unsupported.append("drug_name_verbatim")

    # 2. Dose value: exact numeric string must appear in evidence
    if dose_value is not None and str(dose_value).strip():
        dv = str(dose_value).strip()
        if dv not in set(_NUMERIC_RE.findall(evidence_text)):
            unsupported.append(f"dose_value:{dv}")

    # 3. Dose unit: exact unit token must appear in evidence (case-insensitive word/symbol boundary)
    if dose_unit is not None and str(dose_unit).strip():
        du = str(dose_unit).strip()
        if not re.search(rf"(?<![A-Za-z]){re.escape(du)}(?![A-Za-z])", evidence_text, re.IGNORECASE):
            unsupported.append(f"dose_unit:{du}")

    # 4. Route: route or one of its verbatim clinical synonyms must appear in evidence
    if route is not None and str(route).strip():
        r_str = str(route).strip()
        candidates = _ROUTE_SYNONYMS.get(r_str, (r_str.lower(),))
        if not any(re.search(rf"(?<![A-Za-z/]){re.escape(c)}(?![A-Za-z/])", evidence_text, re.IGNORECASE) for c in candidates):
            unsupported.append(f"route:{r_str}")

    # 5. Frequency: exact frequency token must appear in evidence
    if frequency is not None and str(frequency).strip():
        fr = str(frequency).strip()
        if not re.search(rf"(?<![A-Za-z0-9\-]){re.escape(fr)}(?![A-Za-z0-9\-])", evidence_text, re.IGNORECASE):
            unsupported.append(f"frequency:{fr}")

    # 6. Date: exact date_as_written must appear in evidence
    if event_date_as_written is not None and str(event_date_as_written).strip():
        dt = str(event_date_as_written).strip()
        if _normalize_ws(dt) not in norm_ev:
            unsupported.append(f"event_date_as_written:{dt}")

    return len(unsupported) == 0, unsupported


def verify_lab_cell_grounded(
    *,
    text: str,
    numeric_verbatim: Optional[str],
    unit: Optional[str],
    date_as_written: Optional[str],
    evidence_text: str,
) -> Tuple[bool, List[str]]:
    """Verify individual lab cell value, exact numeric representation, unit, and date (Correction #4)."""
    unsupported: List[str] = []
    norm_ev = _normalize_ws(evidence_text)

    if text.strip():
        norm_cell = _normalize_ws(text)
        ev_tokens = set(_word_tokens(norm_ev))
        cell_tokens = _word_tokens(norm_cell)
        if any(t not in ev_tokens for t in cell_tokens):
            unsupported.append(f"cell_text:{text.strip()}")

    if numeric_verbatim is not None and str(numeric_verbatim).strip():
        nv = str(numeric_verbatim).strip()
        if nv not in set(_NUMERIC_RE.findall(evidence_text)):
            unsupported.append(f"numeric_verbatim:{nv}")

    if unit is not None and str(unit).strip():
        u = str(unit).strip()
        if u.lower() not in norm_ev:
            unsupported.append(f"unit:{u}")

    if date_as_written is not None and str(date_as_written).strip():
        dt = str(date_as_written).strip()
        if _normalize_ws(dt) not in norm_ev:
            unsupported.append(f"date_as_written:{dt}")

    return len(unsupported) == 0, unsupported
