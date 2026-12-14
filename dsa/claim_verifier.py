"""Independent, field-level check of a draft against verified evidence.

The verifier recomputes reconciliation from the original Facts; it never trusts
the drafter's intermediate structures. Severity:
- critical: unsupported or contradictory content; blocks approval.
- major: needs explicit clinician acknowledgement before approval.
- minor: informational.
Passing means "ready for clinician review", never "approved for release".
"""
import re
from functools import lru_cache

from dsa.evidence_ledger import usable_facts
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from dsa.medication import MED_PREFIX, LEGACY_ACTIONS, drug_key
from dsa.investigations import INVESTIGATION_NAMESPACES
from dsa.narrative import (document_hash, render_value, MAX_CLAIM_TEXT, PLACEHOLDERS, PROFILES,
                           SECTION_PREFIXES, KINDS)

_NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
_DATE = re.compile(r"(?<![\w])(\d{4}-\d{2}-\d{2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4})(?![\w])")
_NEG = re.compile(r"\b(no|not|absent|negative|denies|denied|nil|without|none|ruled out|excluded)\b", re.I)
_UNC = re.compile(r"(\?|\b(uncertain|possible|possibly|probable|probably|query|suspected|likely|unclear|cannot be excluded)\b)", re.I)
_WORD = re.compile(r"[a-z]+")
_DATE_NOTE = re.compile(r"\s*\[DATE CONFLICT: documented on ((?:\d{4}-\d{2}-\d{2})(?: and \d{4}-\d{2}-\d{2})+) - clinician review required\]")

CRITICAL = frozenset({
    "MALFORMED_DOCUMENT", "DOCUMENT_HASH_MISMATCH", "WRONG_ENCOUNTER", "EVIDENCE_CHANGED", "NO_EVIDENCE",
    "UNKNOWN_EVIDENCE", "UNSUPPORTED_NUMBER", "UNSUPPORTED_TERM", "DATE_MISMATCH", "NEGATION_DROPPED",
    "NEGATION_INTRODUCED", "UNCERTAINTY_DROPPED", "CONFLICT_NOT_SURFACED", "CONFLICT_CLAIM_INVALID",
    "MEDICATION_NAME_MISSING", "UNCITED_MEDICATION", "INPATIENT_ORDER_AS_DISCHARGE", "SECTION_EVIDENCE_MISMATCH",
    "INVALID_PLACEHOLDER", "CLAIM_TOO_LONG", "NOT_ENTAILED", "IDENTITY_CONFLICT", "DISCHARGE_BEFORE_ADMISSION",
    "LEDGER_DUPLICATE_FACT_ID", "LEDGER_CROSS_PATIENT", "LEDGER_CROSS_INSTITUTION",
})
MAJOR = frozenset({
    "OMITTED", "MISSING_ESSENTIAL", "SECTION_MISSING", "EVENT_DATE_CONFLICT", "OUTSIDE_ENCOUNTER_WINDOW",
    "MED_HIGH_ALERT", "MED_CONFLICTING_ORDERS", "MED_AMBIGUOUS_ABBREVIATION", "MED_MISSING_UNIT",
    "MED_DECIMAL_HAZARD", "MED_DISCHARGE_AFTER_DISCONTINUATION", "MED_CONFLICTING_DISCHARGE_ENTRIES",
    "MED_ADMINISTERED_WITHOUT_DOCUMENTED_ORDER", "MED_DISCHARGE_MISSING_DOSE", "MED_DISCHARGE_MISSING_FREQUENCY",
    "MED_STATUS_UNKNOWN", "INV_CONFLICTING_RESULTS", "INV_UNIT_MISMATCH", "INV_MISSING_UNIT",
    "ADMISSION_DATE_NOT_ISO", "DISCHARGE_DATE_NOT_ISO", "ICU_TRANSFER_UNPAIRED", "ICU_DISCHARGE_NOT_DOCUMENTED",
})
# Connective and reporting words that add no clinical content. Anything else in a
# claim must appear in the cited evidence (field labels, values or verbatim text).
NEUTRAL_WORDS = frozenset("""
a an the and or but of on in at to for by from with as per was were is are be been being has had have
this that these those which who whose it its their her his she he they them patient pt
noted documented recorded reported seen showed shows show found observed revealed
value values level levels result results reading readings measured ref
date dated day days time during while when after before then also
not no absent negative denies denied nil without none ruled out excluded confirmed
uncertain possible possibly probable probably query suspected likely unclear cannot
documentation event action status undocumented discharge prn stat location
unresolved conflict multiple clinician resolution required review
""".split())


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _fact_text(f):
    return " ".join((f.field.replace("_", " ").replace(".", " "), render_value(f.value), f.verbatim))


def _unsupported_terms(text, facts, extra=()):
    support = {_stem(w) for f in facts for w in _WORD.findall(_fact_text(f).casefold())}
    support |= {_stem(w) for w in extra}
    return sorted({w for w in _WORD.findall(text.casefold())
                   if len(w) > 1 and w not in NEUTRAL_WORDS and _stem(w) not in support})


def _numbers(text):
    return set(_NUM.findall(text))


def _date_forms(iso):
    y, m, d = iso.split("-")
    forms = {iso}
    for dd in {d, str(int(d))}:
        for mm in {m, str(int(m))}:
            for yy in {y, y[2:]}:
                forms |= {f"{dd}/{mm}/{yy}", f"{dd}-{mm}-{yy}", f"{dd}.{mm}.{yy}"}
    return sorted(forms, key=len, reverse=True)


@lru_cache(maxsize=4096)
def _date_pattern(iso):
    alts = "|".join(re.escape(form) for form in _date_forms(iso))
    return re.compile(r"(?<![\w.])(?:" + alts + r")(?![\w])")


def _strip_dates(text, facts):
    """Remove the cited facts' own dates so their digits cannot whitelist other numbers."""
    for iso in {f.clinical_date for f in facts if f.clinical_date}:
        text = _date_pattern(iso).sub(" ", text)
    return text


def _supported_numbers(facts):
    allowed = set()
    for f in facts:
        label_form = f.field.replace("_", " ").replace(".", " ")  # rendered labels such as "Icu in 1"
        allowed |= _numbers(render_value(f.value)) | _numbers(label_form) | _numbers(f.verbatim)
    return allowed | {str(float(n)).rstrip("0").rstrip(".") for n in list(allowed) if "." in n}


def _med_status(f):
    v = f.value if isinstance(f.value, dict) else {}
    return v.get("status") or LEGACY_ACTIONS.get(v.get("action"))


def _drug_names(f):
    names = {drug_key(f.field)}
    if isinstance(f.value, dict) and isinstance(f.value.get("name"), str):
        names.add(" ".join(f.value["name"].split()).casefold())
    return names


def _section_allows(section, f):
    if section == "discharge_medications":
        return f.field.startswith(MED_PREFIX)
    if section == "hospital_course":
        return f.field.startswith(SECTION_PREFIXES["hospital_course"] + (MED_PREFIX,) + SECTION_PREFIXES["procedures"]
                                  + INVESTIGATION_NAMESPACES)
    prefixes = SECTION_PREFIXES.get(section)
    return bool(prefixes) and f.field.startswith(prefixes)


def _valid_document(document):
    if not isinstance(document, dict) or not isinstance(document.get("claims"), list):
        return False
    for c in document["claims"]:
        if not isinstance(c, dict) or not isinstance(c.get("text"), str) or not isinstance(c.get("section"), str):
            return False
        if c.get("kind") not in KINDS or not isinstance(c.get("evidence_ids"), list):
            return False
        if not all(isinstance(i, str) for i in c["evidence_ids"]):
            return False
    return isinstance(document.get("encounter"), str)


def verify(document, facts, reconciled=None, entailment=None):
    """Recheck a draft. `reconciled` is optional and only compared, never trusted.

    entailment: optional local callable(claim_text, [evidence_text]) -> bool.
    """
    issues = []

    def add(kind, ref, detail=""):
        sev = "critical" if kind in CRITICAL else ("major" if kind in MAJOR else "minor")
        issues.append({"type": kind, "ref": ref, "detail": detail, "severity": sev, "key": f"{kind}:{ref}"})

    if not _valid_document(document):
        add("MALFORMED_DOCUMENT", None, "Document structure invalid")
        return _summary(document if isinstance(document, dict) else {}, None, issues, 0)
    facts = tuple(facts)
    encounter, institution = document["encounter"], document.get("institution")
    department = document.get("department", "general_medicine")
    usable, packet = usable_facts(encounter, facts, institution)
    truth = reconcile(encounter, facts, institution)
    timeline = build_timeline(truth)
    by_id = {f.id: f for f in usable}
    all_drugs = set()
    for f in usable:
        if f.field.startswith(MED_PREFIX):
            all_drugs |= _drug_names(f)

    if document_hash(document) != document.get("document_hash"):
        add("DOCUMENT_HASH_MISMATCH", None, "Document changed after drafting")
    if document.get("evidence_hash") != packet["evidence_hash"]:
        add("EVIDENCE_CHANGED", None, "Evidence set differs from the one drafted from")
    if reconciled is not None:
        if reconciled.get("encounter") != encounter:
            add("WRONG_ENCOUNTER", None, "Supplied reconciliation belongs to another encounter")
        elif reconciled.get("evidence_hash") != packet["evidence_hash"]:
            add("EVIDENCE_CHANGED", None, "Supplied reconciliation does not match the evidence")

    conflict_groups = [set(o["evidence_ids"]) for o in truth["observations"] if o["status"] in {"CONFLICT", "MULTIPLE_VALUES"}]
    for row in truth["investigations"]["rows"]:
        for cell in row["cells"].values():
            if cell["status"] == "CONFLICT":
                conflict_groups.append({r["evidence_id"] for r in cell["results"]})

    date_conflicts = {r for k, r in timeline["flags"] if k == "EVENT_DATE_CONFLICT"}
    cited_all = set()
    for n, c in enumerate(document["claims"]):
        ref = f"claim[{n}]"
        text, ids, kind, section = c["text"], c["evidence_ids"], c["kind"], c["section"]
        if len(text) > MAX_CLAIM_TEXT:
            add("CLAIM_TOO_LONG", ref)
            continue
        if kind == "missing":
            if ids or text not in PLACEHOLDERS:
                add("INVALID_PLACEHOLDER", ref, "Missing-section placeholder carries content")
            continue
        if not ids:
            add("NO_EVIDENCE", ref, text)
            continue
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            add("UNKNOWN_EVIDENCE", ref, ", ".join(unknown))
            continue
        cited = [by_id[i] for i in ids]
        cited_all.update(ids)
        for f in cited:
            if kind != "conflict" and not _section_allows(section, f):
                add("SECTION_EVIDENCE_MISMATCH", ref, f"{section} cites {f.field}")
            if section == "discharge_medications" and f.field.startswith(MED_PREFIX) and _med_status(f) != "discharge":
                add("INPATIENT_ORDER_AS_DISCHARGE", ref, f.field)
        allowed = _supported_numbers(cited)
        # A date-conflict note is allowed only if the recomputed timeline has that exact conflict.
        def _note_ok(m):
            dates = m.group(1).replace(" and ", "|")
            return any(f"{f.field}@{dates}" in date_conflicts for f in cited)
        note = _DATE_NOTE.search(text)
        text_body = text
        if note:
            if _note_ok(note):
                text_body = text[:note.start()] + text[note.end():]
            else:
                add("DATE_MISMATCH", ref, "date-conflict note not supported by evidence")
        stripped = _strip_dates(text_body, cited)
        cited_text = " ".join(_fact_text(f) for f in cited)
        for token in _DATE.findall(stripped):
            if token not in cited_text:
                add("DATE_MISMATCH", ref, token)
        stripped = _DATE.sub(" ", stripped)
        if kind == "conflict":
            if set(ids) not in conflict_groups or len(ids) != len(set(ids)):
                add("CONFLICT_CLAIM_INVALID", ref, "Conflict claim does not match a reconciled conflict")
            allowed |= {n for i in ids for n in _numbers(i)}
            extra = _numbers(stripped) - allowed
            if extra:
                add("UNSUPPORTED_NUMBER", ref, ", ".join(sorted(extra)))
            terms = _unsupported_terms(text, cited, extra=[w for i in ids for w in _WORD.findall(i.casefold())])
            if terms:
                add("UNSUPPORTED_TERM", ref, ", ".join(terms))
            continue
        extra = _numbers(stripped) - allowed
        if extra:
            add("UNSUPPORTED_NUMBER", ref, ", ".join(sorted(extra)))
        terms = _unsupported_terms(text, cited)
        if terms:
            add("UNSUPPORTED_TERM", ref, ", ".join(terms))
        if entailment is not None:
            evidence = [f"{f.field}: {render_value(f.value)} ({f.assertion})" for f in cited]
            if entailment(text, evidence) is not True:
                add("NOT_ENTAILED", ref, text)
        value_text = " ".join(render_value(f.value) for f in cited)
        if all(f.assertion == "absent" for f in cited) and not _NEG.search(text):
            add("NEGATION_DROPPED", ref, text)
        neg_text = text
        if section == "investigations" and any(
                f.field.startswith(INVESTIGATION_NAMESPACES) and f.clinical_date is None
                and not (isinstance(f.value, dict) and (f.value.get("collected") or f.value.get("reported")))
                for f in cited):
            # Only the renderer's exact metadata marker, not arbitrary clinical negation.
            neg_text = neg_text.replace(" (date not documented)", "")
        if any(f.assertion == "uncertain" for f in cited):
            neg_text = re.sub(r"\bnot confirmed\b", " ", neg_text, flags=re.I)  # hedge on a suspected item, not a negation
        if _NEG.search(neg_text) and not any(f.assertion == "absent" for f in cited) and not _NEG.search(value_text):
            add("NEGATION_INTRODUCED", ref, text)
        if any(f.assertion == "uncertain" for f in cited) and not _UNC.search(text):
            add("UNCERTAINTY_DROPPED", ref, text)
        low = text.casefold()
        cited_drugs = set()
        for f in cited:
            if f.field.startswith(MED_PREFIX):
                names = _drug_names(f)
                cited_drugs |= names
                if not any(nm in low for nm in names):
                    add("MEDICATION_NAME_MISSING", ref, f.field)
        cited_low = cited_text.casefold().replace("_", " ")
        for name in all_drugs - cited_drugs:
            # A drug named inside the cited evidence itself (e.g. "diabetes on metformin") is supported.
            if re.search(r"\b" + re.escape(name) + r"\b", low) and not re.search(r"\b" + re.escape(name) + r"\b", cited_low):
                add("UNCITED_MEDICATION", ref, name)

    for group in conflict_groups:
        if not any(c["kind"] == "conflict" and group == set(c["evidence_ids"])
                   and len(c["evidence_ids"]) == len(group) for c in document["claims"]):
            add("CONFLICT_NOT_SURFACED", None, ", ".join(sorted(group)))
    for f in usable:
        if f.id not in cited_all and not f.field.startswith(("encounter.", "patient.")):
            add("OMITTED", f.id, f.field)
    for kind, ref in packet["flags"]:
        if kind in {"DUPLICATE_FACT_ID", "CROSS_PATIENT", "CROSS_INSTITUTION"}:
            add("LEDGER_" + kind, ref)
        if kind == "CONFLICT" and str(ref).startswith("patient."):
            add("IDENTITY_CONFLICT", ref)
    profile = PROFILES.get(department)
    if profile is None:
        add("MALFORMED_DOCUMENT", None, "Unknown department profile")
    else:
        sections = {c["section"] for c in document["claims"]}
        for s in profile["sections"]:
            if s not in sections:
                add("SECTION_MISSING", s)
        for s in profile["essential"]:
            in_s = [c for c in document["claims"] if c["section"] == s]
            if in_s and all(c["kind"] == "missing" for c in in_s):
                add("MISSING_ESSENTIAL", s)
    for kind, ref in truth["medication_flags"] + truth["investigation_flags"] + timeline["flags"]:
        if kind in MAJOR or kind in CRITICAL:
            add(kind, ref)
    conflicts = sum(1 for c in document["claims"] if c["kind"] == "conflict")
    return _summary(document, packet["evidence_hash"], issues, conflicts)


def _summary(document, evidence_hash, issues, conflicts):
    def count(s):
        return sum(1 for i in issues if i["severity"] == s)
    critical, major, minor = count("critical"), count("major"), count("minor")
    return {"document_hash": document.get("document_hash"), "evidence_hash": evidence_hash,
            "issues": issues, "critical_count": critical, "major_count": major, "minor_count": minor,
            "review_count": major + minor,
            "major_issue_keys": sorted({i["key"] for i in issues if i["severity"] == "major"}),
            "ready_for_clinician_review": critical == 0,
            "unresolved_conflicts": conflicts, "release_blocked": True,
            "clinician_approval_required": True, "final_export_allowed": False}
