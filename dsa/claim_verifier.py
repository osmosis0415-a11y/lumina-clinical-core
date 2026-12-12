"""Independent check of a drafted document against verified evidence.

Recomputes support from the original Facts rather than trusting the drafter.
Passing means "ready for clinician review", never "approved for release".
"""
import re
from dsa.evidence_ledger import usable_facts
from dsa.narrative import document_hash, render_value, MAX_CLAIM_TEXT, NOT_DOCUMENTED

_NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
_NEG = re.compile(r"\b(no|not|absent|negative|denies|denied|nil|without|none)\b", re.I)
_UNC = re.compile(r"(\?|\b(uncertain|possible|possibly|probable|probably|query|suspected|likely|unclear|cannot be excluded)\b)", re.I)
CRITICAL = frozenset({"DOCUMENT_HASH_MISMATCH", "WRONG_ENCOUNTER", "NO_EVIDENCE", "UNKNOWN_EVIDENCE",
                      "UNSUPPORTED_NUMBER", "NEGATION_DROPPED", "NEGATION_INTRODUCED", "UNCERTAINTY_DROPPED",
                      "CONFLICT_NOT_SURFACED", "MEDICATION_NAME_MISSING", "UNCITED_MEDICATION",
                      "EVIDENCE_CHANGED", "CLAIM_TOO_LONG", "INVALID_PLACEHOLDER", "CONFLICT_CLAIM_INVALID",
                      "LEDGER_DUPLICATE_FACT_ID", "LEDGER_CROSS_PATIENT", "LEDGER_CROSS_INSTITUTION",
                      "UNSUPPORTED_TERM", "NOT_ENTAILED"})


def _drug(field):
    return field.split(".", 1)[1].replace("_", " ").casefold()


_WORD = re.compile(r"[a-z]+")
# Connective and reporting words that add no clinical content. Anything else in a
# claim must appear in the cited evidence (field labels or values).
NEUTRAL_WORDS = frozenset("""
a an the and or but of on in at to for by from with as per was were is are be been being has had have
this that these those which who whose it its their her his she he they them patient pt
noted documented recorded reported seen showed shows show found observed revealed
value values level levels result results reading readings measured
date dated day days time during while when after before then also
not no absent negative denies denied nil without none
uncertain possible possibly probable probably query suspected likely unclear cannot excluded
documentation event action
unresolved conflict multiple clinician resolution required
""".split())


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _evidence_words(facts):
    words = set()
    for f in facts:
        text = " ".join((f.field.replace("_", " ").replace(".", " "), render_value(f.value), f.verbatim))
        words |= {_stem(w) for w in _WORD.findall(text.casefold())}
    return words


def _unsupported_terms(text, facts):
    support = _evidence_words(facts)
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


def _strip_cited_dates(text, facts):
    """Remove the cited facts' own dates so their digits cannot whitelist other numbers."""
    for f in facts:
        if f.clinical_date:
            for form in _date_forms(f.clinical_date):
                text = re.sub(r"(?<![\w.])" + re.escape(form) + r"(?![\w])", " ", text)
    return text


def _supported_numbers(facts):
    allowed = set()
    for f in facts:
        allowed |= _numbers(render_value(f.value)) | _numbers(f.field)
    return allowed | {str(float(n)).rstrip("0").rstrip(".") for n in list(allowed) if "." in n}


def verify(document, facts, reconciled, entailment=None):
    """entailment: optional local callable(claim_text, [evidence_text]) -> bool."""
    encounter, institution = document["encounter"], document.get("institution")
    usable, packet = usable_facts(encounter, facts, institution)
    by_id = {f.id: f for f in usable}
    meds = {_drug(f.field) for f in usable if f.field.startswith("medication.")}
    issues = []

    def add(kind, ref, detail=""):
        issues.append({"type": kind, "ref": ref, "detail": detail,
                       "severity": "critical" if kind in CRITICAL else "review"})

    if document_hash(document) != document.get("document_hash"):
        add("DOCUMENT_HASH_MISMATCH", None, "Document changed after drafting")
    if document.get("evidence_hash") != packet["evidence_hash"] or reconciled.get("evidence_hash") != packet["evidence_hash"]:
        add("EVIDENCE_CHANGED", None, "Evidence set differs from the one drafted from")
    if reconciled.get("encounter") != encounter:
        add("WRONG_ENCOUNTER", None, "Reconciliation belongs to another encounter")

    cited_all = set()
    for n, c in enumerate(document["claims"]):
        ref = f"claim[{n}]"
        text, ids, kind = c["text"], c["evidence_ids"], c["kind"]
        if len(text) > MAX_CLAIM_TEXT:
            add("CLAIM_TOO_LONG", ref)
            continue
        if kind == "missing":
            if ids or text != NOT_DOCUMENTED:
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
        allowed = _supported_numbers(cited)
        if kind == "conflict":
            groups = [set(o["evidence_ids"]) for o in reconciled["observations"]
                      if o["status"] in {"CONFLICT", "MULTIPLE_VALUES"}]
            if set(ids) not in groups:
                add("CONFLICT_CLAIM_INVALID", ref, "Conflict claim does not match a reconciled conflict")
            allowed |= {n for i in ids for n in _numbers(i)}
            extra = _numbers(_strip_cited_dates(text, cited)) - allowed
            if extra:
                add("UNSUPPORTED_NUMBER", ref, ", ".join(sorted(extra)))
            terms = [t for t in _unsupported_terms(text, cited) if t not in {i.casefold() for i in ids}]
            if terms:
                add("UNSUPPORTED_TERM", ref, ", ".join(terms))
            continue
        extra = _numbers(_strip_cited_dates(text, cited)) - allowed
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
        if _NEG.search(text) and not any(f.assertion == "absent" for f in cited) and not _NEG.search(value_text):
            add("NEGATION_INTRODUCED", ref, text)
        if any(f.assertion == "uncertain" for f in cited) and not _UNC.search(text):
            add("UNCERTAINTY_DROPPED", ref, text)
        low = text.casefold()
        for f in cited:
            if f.field.startswith("medication.") and _drug(f.field) not in low:
                add("MEDICATION_NAME_MISSING", ref, f.field)
        cited_meds = {_drug(f.field) for f in cited if f.field.startswith("medication.")}
        for name in meds:
            if name not in cited_meds and re.search(r"\b" + re.escape(name) + r"\b", low):
                add("UNCITED_MEDICATION", ref, name)

    for o in reconciled["observations"]:
        if o["status"] in {"CONFLICT", "MULTIPLE_VALUES"}:
            need = set(o["evidence_ids"])
            if not any(c["kind"] == "conflict" and need <= set(c["evidence_ids"]) for c in document["claims"]):
                add("CONFLICT_NOT_SURFACED", o["field"], ", ".join(sorted(need)))
    for f in usable:
        if f.id not in cited_all and not f.field.startswith("encounter.") and not f.field.startswith("patient."):
            add("OMITTED", f.id, f.field)
    for kind, ref in packet["flags"]:
        if kind in {"DUPLICATE_FACT_ID", "CROSS_PATIENT", "CROSS_INSTITUTION"}:
            add("LEDGER_" + kind, ref)

    critical = sum(1 for i in issues if i["severity"] == "critical")
    conflicts = sum(1 for c in document["claims"] if c["kind"] == "conflict")
    return {"document_hash": document.get("document_hash"), "evidence_hash": packet["evidence_hash"],
            "issues": issues, "critical_count": critical,
            "review_count": sum(1 for i in issues if i["severity"] == "review"),
            "ready_for_clinician_review": critical == 0,
            "unresolved_conflicts": conflicts, "release_blocked": True,
            "clinician_approval_required": True, "final_export_allowed": False}
