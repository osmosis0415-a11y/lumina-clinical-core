"""Hospital-course chronology from reconciled evidence. Dates are never invented.

- Events keep every evidence ID; duplicates from several pages merge into one event.
- Undated events are listed separately, never placed in the sequence.
- Order within a day is reported as not documented (no times are assumed).
- Once-only events documented on different dates are flagged, not resolved.
"""
from dsa.dates import is_iso
from dsa.evidence_ledger import canonical_value

EVENT_TYPES = (
    ("progress.", "progress_note"), ("course.", "progress_note"), ("condition.", "condition_change"),
    ("procedure.", "procedure"), ("operative.", "procedure"), ("transfer.", "transfer"),
    ("referral.", "referral"), ("lab.", "investigation"), ("micro.", "investigation"),
    ("serology.", "investigation"), ("histopath.", "investigation"), ("radiology.", "investigation"),
    ("urine.", "investigation"), ("coag.", "investigation"), ("delivery.", "procedure"),
    ("medication.", "medication"),
)
ONCE_ONLY = frozenset({"procedure"})


def event_type(field):
    for prefix, kind in EVENT_TYPES:
        if field.startswith(prefix):
            return kind
    return "other"


def _encounter_date(observations, field, flags):
    for o in observations:
        if o["field"] != field:
            continue
        if o["status"] != "CONSISTENT" or o["values"][0]["assertion"] != "present":
            flags.append((field.split(".")[1].upper() + "_CONFLICT_OR_UNCERTAIN", field))
            return None
        v = o["values"][0]["value"]
        if not is_iso(v):
            flags.append((field.split(".")[1].upper() + "_NOT_ISO", field))
            return None
        return v
    return None


def _transfer_direction(value):
    text = " ".join(str(value.get(k, "")) for k in ("from", "to")) if isinstance(value, dict) else str(value)
    to = str(value.get("to", "")).casefold() if isinstance(value, dict) else ""
    frm = str(value.get("from", "")).casefold() if isinstance(value, dict) else ""
    if "icu" in to:
        return "icu_in"
    if "icu" in frm:
        return "icu_out"
    return "transfer" if text.strip() else "unknown"


def build_timeline(reconciled):
    obs = reconciled["observations"]
    flags = []
    admitted = _encounter_date(obs, "encounter.admission_date", flags)
    discharged = _encounter_date(obs, "encounter.discharge_date", flags)
    if admitted and discharged and discharged < admitted:
        flags.append(("DISCHARGE_BEFORE_ADMISSION", None))
    events = []
    for o in obs:
        if o["field"].startswith("encounter.") or o["field"].startswith("patient."):
            continue
        kind = event_type(o["field"])
        events.append({"type": kind, "field": o["field"], "date": o["clinical_date"], "status": o["status"],
                       "values": o["values"], "evidence_ids": o["evidence_ids"],
                       "duplicate_sources": o.get("source_count", 1) > 1})
    for drug, med in reconciled.get("medications", {}).items():
        for e in med["events"]:
            events.append({"type": "medication", "field": "medication." + drug, "date": e["clinical_date"],
                           "status": e["status"] or "UNKNOWN_STATUS",
                           "values": [{"value": e["detail"], "assertion": e["assertion"], "evidence_ids": [e["evidence_id"]]}],
                           "evidence_ids": [e["evidence_id"]], "duplicate_sources": False})
    # Once-only events (procedures) with the same documented content on different dates.
    seen = {}
    for e in events:
        if e["type"] in ONCE_ONLY and e["date"]:
            for v in e["values"]:
                seen.setdefault((e["field"], canonical_value(v["value"])), set()).add(e["date"])
    for (field, _), dates in seen.items():
        if len(dates) > 1:
            flags.append(("EVENT_DATE_CONFLICT", field + "@" + "|".join(sorted(dates))))
    icu = []
    for e in events:
        if e["type"] == "transfer":
            e["direction"] = _transfer_direction(e["values"][0]["value"])
            if e["direction"] in {"icu_in", "icu_out"}:
                icu.append(e)
        if e["date"] and ((admitted and e["date"] < admitted) or (discharged and e["date"] > discharged)):
            flags.append(("OUTSIDE_ENCOUNTER_WINDOW", e["field"] + "@" + e["date"]))
    episodes, open_in = [], None
    for e in sorted(icu, key=lambda e: (e["date"] is None, e["date"] or "")):
        if e["date"] is None:
            flags.append(("ICU_TRANSFER_UNDATED", e["field"]))
        elif e["direction"] == "icu_in":
            if open_in:
                flags.append(("ICU_TRANSFER_UNPAIRED", open_in["field"] + "@" + open_in["date"]))
            open_in = e
        else:
            if not open_in:
                flags.append(("ICU_TRANSFER_UNPAIRED", e["field"] + "@" + e["date"]))
            else:
                episodes.append({"icu_in": open_in["date"], "icu_out": e["date"],
                                 "evidence_ids": sorted(open_in["evidence_ids"] + e["evidence_ids"])})
                open_in = None
    if open_in:
        episodes.append({"icu_in": open_in["date"], "icu_out": None, "evidence_ids": open_in["evidence_ids"]})
        flags.append(("ICU_DISCHARGE_NOT_DOCUMENTED", open_in["field"] + "@" + open_in["date"]))
    days = {}
    undated = []
    for e in events:
        (days.setdefault(e["date"], []) if e["date"] else undated).append(e)
    dated = [{"date": d, "order_within_day": "not documented",
              "items": sorted(days[d], key=lambda e: (e["type"], e["field"], e["evidence_ids"]))} for d in sorted(days)]
    if admitted is None:
        flags.append(("ADMISSION_DATE_UNVERIFIED", None))
    if discharged is None:
        flags.append(("DISCHARGE_DATE_UNVERIFIED", None))
    return {"admission_date": admitted, "discharge_date": discharged, "dated": dated,
            "undated": sorted(undated, key=lambda e: (e["type"], e["field"], e["evidence_ids"])),
            "icu_episodes": episodes, "flags": flags}
