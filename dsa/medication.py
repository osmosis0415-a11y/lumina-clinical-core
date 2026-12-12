"""Medication reconciliation: preserve what was documented, flag what needs a clinician.

Each verified medication fact is one documented event. Status is taken only from
the source (prescribed, ordered, administered, withheld, discontinued, discharge).
An inpatient order never becomes a discharge medication. No dose checking, no
substitution, no recommendations.

Fact convention: field "medication.<drug_key>", value
{"name", "status", "strength", "dose", "unit", "route", "frequency", "duration",
 "prn": bool, "stat": bool}. Legacy {"action": ...} values are mapped and flagged.
"""
import re

MED_PREFIX = "medication."
STATUSES = frozenset({"prescribed", "ordered", "administered", "withheld", "discontinued", "discharge"})
LEGACY_ACTIONS = {"started": "ordered", "continued": "ordered", "dose_changed": "ordered",
                  "stopped": "discontinued", "held": "withheld", "discharge": "discharge"}
COMPONENTS = ("name", "strength", "dose", "unit", "route", "frequency", "duration")
ORDER_COMPONENTS = ("strength", "dose", "unit", "route", "frequency")
ACTIVE = frozenset({"prescribed", "ordered"})

# ISMP-style error-prone abbreviations: flagged for clinician verification, never rewritten.
AMBIGUOUS_ABBREVIATIONS = {
    "u": "U (units) can be misread as 0 or 4", "iu": "IU can be misread as IV or 10",
    "qd": "QD can be misread as QID", "qod": "QOD can be misread as QD/QID", "od": "OD: once daily or right eye",
    "hs": "HS: bedtime or half-strength", "cc": "cc can be misread as u", "sc": "SC can be misread as SL",
    "sq": "SQ can be misread as 5Q", "tiw": "TIW: three times a week or twice", "ss": "ss: sliding scale or 1/2",
    "d/c": "D/C: discharge or discontinue", "ms": "MS: morphine or magnesium sulfate",
    "mso4": "MSO4 can be confused with MgSO4", "mgso4": "MgSO4 can be confused with MSO4",
    "µg": "µg can be misread as mg", "ug": "ug can be misread as mg",
}
_TRAILING_ZERO = re.compile(r"\b\d+\.0\b")
_NAKED_DECIMAL = re.compile(r"(?<![\d])\.\d")
_HAS_UNIT = re.compile(r"(mg|mcg|µg|ug|g|gm|ml|l|units?|iu|meq|mmol|%|tab|tabs|cap|caps|puff|drops?)\b", re.I)

# High-alert medicines (ISMP categories, partial list). Flag = verify, not a judgement.
HIGH_ALERT = {
    "insulin": "insulin", "heparin": "anticoagulant", "enoxaparin": "anticoagulant", "dalteparin": "anticoagulant",
    "fondaparinux": "anticoagulant", "warfarin": "anticoagulant", "acenocoumarol": "anticoagulant",
    "apixaban": "anticoagulant", "rivaroxaban": "anticoagulant", "dabigatran": "anticoagulant",
    "potassium chloride": "concentrated electrolyte", "kcl": "concentrated electrolyte",
    "potassium phosphate": "concentrated electrolyte", "magnesium sulfate": "concentrated electrolyte",
    "magnesium sulphate": "concentrated electrolyte", "mgso4": "concentrated electrolyte",
    "hypertonic saline": "concentrated electrolyte", "3% saline": "concentrated electrolyte",
    "morphine": "opioid", "fentanyl": "opioid", "pethidine": "opioid", "tramadol": "opioid",
    "buprenorphine": "opioid", "methadone": "opioid", "oxycodone": "opioid", "hydromorphone": "opioid",
    "midazolam": "sedative", "propofol": "sedative", "ketamine": "sedative", "dexmedetomidine": "sedative",
    "noradrenaline": "vasoactive", "norepinephrine": "vasoactive", "adrenaline": "vasoactive",
    "epinephrine": "vasoactive", "dopamine": "vasoactive", "dobutamine": "vasoactive", "vasopressin": "vasoactive",
    "amiodarone": "antiarrhythmic", "digoxin": "antiarrhythmic", "oxytocin": "oxytocic",
    "methotrexate": "antineoplastic/immunosuppressant", "vecuronium": "neuromuscular blocker",
    "rocuronium": "neuromuscular blocker", "succinylcholine": "neuromuscular blocker",
    "atracurium": "neuromuscular blocker", "alteplase": "thrombolytic", "tenecteplase": "thrombolytic",
    "streptokinase": "thrombolytic", "glibenclamide": "sulfonylurea", "glimepiride": "sulfonylurea",
    "gliclazide": "sulfonylurea", "nitroprusside": "vasoactive",
}


def drug_key(field):
    return field[len(MED_PREFIX):].replace("_", " ").strip().casefold()


def _norm(v):
    return " ".join(str(v).split()).casefold() if v not in (None, "") else None


def _tokens(text):
    return re.findall(r"[a-zµ/0-9]+", text.casefold())


def parse_event(fact):
    """Return (event, flags) for one medication fact. Values are never rewritten."""
    flags = []
    value = fact.value if isinstance(fact.value, dict) else {}
    if not isinstance(fact.value, dict):
        flags.append(("MED_VALUE_NOT_STRUCTURED", fact.id))
    status = value.get("status")
    if status is None and "action" in value:
        status = LEGACY_ACTIONS.get(value["action"])
        flags.append(("MED_LEGACY_ACTION", fact.id))
    if status not in STATUSES:
        flags.append(("MED_STATUS_UNKNOWN", fact.id))
        status = None
    event = {"evidence_id": fact.id, "drug": drug_key(fact.field), "clinical_date": fact.clinical_date,
             "status": status, "status_as_written": value.get("status") or value.get("action"),
             "assertion": fact.assertion, "detail": fact.value, "verbatim": fact.verbatim,
             "prn": value.get("prn") is True, "stat": value.get("stat") is True}
    for c in COMPONENTS:
        event[c] = value.get(c)
    if event["name"] is None:
        event["name"] = fact.field[len(MED_PREFIX):].replace("_", " ")
    if fact.clinical_date is None and status != "discharge":
        flags.append(("MED_EVENT_UNDATED", fact.id))
    dose = value.get("dose")
    if dose not in (None, "") and value.get("unit") in (None, "") and not _HAS_UNIT.search(str(dose)):
        flags.append(("MED_MISSING_UNIT", fact.id))
    if status == "discharge" and fact.assertion == "present":
        for c in ("dose", "frequency"):
            if value.get(c) in (None, ""):
                flags.append((f"MED_DISCHARGE_MISSING_{c.upper()}", fact.id))
    text = " ".join(str(value.get(c, "")) for c in COMPONENTS[1:]) + " " + fact.verbatim
    for t in _tokens(text):
        if t in AMBIGUOUS_ABBREVIATIONS:
            flags.append(("MED_AMBIGUOUS_ABBREVIATION", f"{fact.id}:{t}"))
    if _TRAILING_ZERO.search(text) or _NAKED_DECIMAL.search(text):
        flags.append(("MED_DECIMAL_HAZARD", fact.id))
    return event, flags


def high_alert_category(drug):
    d = drug.casefold()
    for name, cat in HIGH_ALERT.items():
        if re.search(r"\b" + re.escape(name) + r"\b", d):
            return cat
    return None


def reconcile_medications(facts):
    """facts: verified, in-scope medication Facts. Returns {drug: summary}, flags."""
    drugs, flags = {}, []
    for f in facts:
        if not f.field.startswith(MED_PREFIX):
            continue
        event, ev_flags = parse_event(f)
        flags.extend(ev_flags)
        drugs.setdefault(event["drug"], []).append(event)
    out = {}
    for drug in sorted(drugs):
        events = sorted(drugs[drug], key=lambda e: (e["clinical_date"] is None, e["clinical_date"] or "", e["evidence_id"]))
        category = high_alert_category(drug)
        if category:
            flags.append(("MED_HIGH_ALERT", drug))
        # Conflicting active orders on the same day (different documented components).
        by_day = {}
        for e in events:
            if e["status"] in ACTIVE and e["assertion"] == "present" and e["clinical_date"]:
                by_day.setdefault(e["clinical_date"], []).append(e)
        for day, same in by_day.items():
            variants = {tuple(_norm(e[c]) for c in ORDER_COMPONENTS) for e in same}
            if len(variants) > 1:
                flags.append(("MED_CONFLICTING_ORDERS", f"{drug}@{day}"))
        has_order = any(e["status"] in ACTIVE for e in events)
        if any(e["status"] == "administered" for e in events) and not has_order:
            flags.append(("MED_ADMINISTERED_WITHOUT_DOCUMENTED_ORDER", drug))
        last_status = None
        for e in events:
            if e["status"] == "discharge" and e["assertion"] == "present" and last_status == "discontinued":
                flags.append(("MED_DISCHARGE_AFTER_DISCONTINUATION", drug))
            if e["status"] in ACTIVE | {"discontinued"} and e["assertion"] == "present":
                last_status = e["status"]
        discharge = [e for e in events if e["status"] == "discharge"]
        discharge_variants = {tuple(_norm(e[c]) for c in ORDER_COMPONENTS + ("duration",)) for e in discharge
                              if e["assertion"] == "present"}
        if len(discharge_variants) > 1:
            flags.append(("MED_CONFLICTING_DISCHARGE_ENTRIES", drug))
        out[drug] = {"drug": drug, "high_alert": category, "events": events,
                     "discharge_entries": discharge,
                     "inpatient_events": [e for e in events if e["status"] != "discharge"]}
    return out, flags


def discharge_list(medications):
    """Only medications explicitly documented for discharge, with their own evidence."""
    return [e for m in medications.values() for e in m["discharge_entries"]]
