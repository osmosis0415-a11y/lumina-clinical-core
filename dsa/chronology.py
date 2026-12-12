"""Chronological ordering of reconciled observations. Dates are never invented."""


def _single_date(observations, field):
    for o in observations:
        if o["field"] == field and o["status"] == "CONSISTENT" and o["values"][0]["assertion"] == "present":
            v = o["values"][0]["value"]
            return v if isinstance(v, str) else None
    return None


def build_timeline(reconciled):
    obs = reconciled["observations"]
    admitted = _single_date(obs, "encounter.admission_date")
    discharged = _single_date(obs, "encounter.discharge_date")
    flags = []
    if admitted and discharged and discharged < admitted:
        flags.append(("DISCHARGE_BEFORE_ADMISSION", None))
    days = {}
    undated = []
    for o in obs:
        if o["field"].startswith("encounter."):
            continue
        if o["clinical_date"] is None:
            undated.append(o)
            continue
        if (admitted and o["clinical_date"] < admitted) or (discharged and o["clinical_date"] > discharged):
            flags.append(("OUTSIDE_ENCOUNTER_WINDOW", o["field"] + "@" + o["clinical_date"]))
        days.setdefault(o["clinical_date"], []).append(o)
    for drug, events in reconciled.get("medications", {}).items():
        for e in events:
            item = {"field": "medication." + drug, "clinical_date": e["clinical_date"], "status": "EVENT",
                    "values": [{"value": e["detail"], "assertion": e["assertion"], "evidence_ids": [e["evidence_id"]]}],
                    "evidence_ids": [e["evidence_id"]]}
            (days.setdefault(e["clinical_date"], []) if e["clinical_date"] else undated).append(item)
    dated = [{"date": d, "items": sorted(days[d], key=lambda o: (o["field"], o["evidence_ids"]))} for d in sorted(days)]
    if admitted is None:
        flags.append(("ADMISSION_DATE_UNVERIFIED", None))
    if discharged is None:
        flags.append(("DISCHARGE_DATE_UNVERIFIED", None))
    return {"admission_date": admitted, "discharge_date": discharged, "dated": dated,
            "undated": sorted(undated, key=lambda o: (o["field"], o["evidence_ids"])), "flags": flags}
