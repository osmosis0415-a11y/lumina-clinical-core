"""Reconcile verified facts into observations without choosing between sources.

Agreement is reported, disagreement is preserved as CONFLICT or MULTIPLE_VALUES,
and nothing is resolved automatically. Medication events are ordered, not judged.
"""
from dsa.evidence_ledger import INVARIANT_FIELDS, canonical_value, usable_facts

MED_PREFIX = "medication."
MED_ACTIONS = frozenset({"started", "continued", "dose_changed", "stopped", "held", "discharge"})


def _observation(field, day, entries):
    variants = {}
    for f in entries:
        key = (canonical_value(f.value), f.assertion)
        v = variants.setdefault(key, {"value": f.value, "assertion": f.assertion, "evidence_ids": []})
        v["evidence_ids"].append(f.id)
    values = sorted(variants.values(), key=lambda v: v["evidence_ids"][0])
    for v in values:
        v["evidence_ids"].sort()
    assertions = {v["assertion"] for v in values}
    if len(values) > 1 and (field in INVARIANT_FIELDS or {"present", "absent"} <= assertions):
        status = "CONFLICT"
    elif len(values) > 1:
        status = "MULTIPLE_VALUES"  # e.g. serial same-day results; needs human reading
    elif values[0]["assertion"] == "uncertain":
        status = "UNCERTAIN"
    else:
        status = "CONSISTENT"
    return {"field": field, "clinical_date": day, "status": status, "values": values,
            "evidence_ids": sorted(i for v in values for i in v["evidence_ids"])}


def _medications(facts):
    drugs = {}
    flags = []
    for f in facts:
        if not f.field.startswith(MED_PREFIX):
            continue
        drug = f.field[len(MED_PREFIX):]
        action = f.value.get("action") if isinstance(f.value, dict) else None
        if action not in MED_ACTIONS:
            flags.append(("MED_ACTION_UNKNOWN", f.id))
        if f.clinical_date is None and action != "discharge":
            flags.append(("MED_EVENT_UNDATED", f.id))
        drugs.setdefault(drug, []).append({"evidence_id": f.id, "clinical_date": f.clinical_date,
                                           "action": action, "detail": f.value, "assertion": f.assertion})
    for drug, events in drugs.items():
        events.sort(key=lambda e: (e["clinical_date"] is None, e["clinical_date"] or "", e["evidence_id"]))
        last = None
        for e in events:
            if e["action"] == "discharge" and last == "stopped":
                flags.append(("MED_DISCHARGED_AFTER_STOP", drug))
            if e["action"] in MED_ACTIONS - {"discharge"}:
                last = e["action"]
    return {d: drugs[d] for d in sorted(drugs)}, flags


def reconcile(encounter, facts, institution=None):
    facts = tuple(facts)
    usable, packet = usable_facts(encounter, facts, institution)
    keep = {f.id for f in usable}
    excluded = sorted({(ref, kind) for kind, ref in packet["flags"]
                       if kind in {"DUPLICATE_FACT_ID", "UNVERIFIED", "MISSING_VALUE", "CROSS_PATIENT", "CROSS_INSTITUTION"}
                       and ref not in keep})
    groups = {}
    for f in usable:
        if f.field.startswith(MED_PREFIX):
            continue
        day = None if f.field in INVARIANT_FIELDS else f.clinical_date
        groups.setdefault((f.field, day), []).append(f)
    observations = [_observation(field, day, entries)
                    for (field, day), entries in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))]
    meds, med_flags = _medications(usable)
    blocking = packet["blocking"] or any(o["status"] == "CONFLICT" for o in observations)
    return {"encounter": encounter, "institution": institution, "evidence_hash": packet["evidence_hash"],
            "observations": observations, "medications": meds, "flags": packet["flags"] + med_flags,
            "excluded": [{"id": i, "reason": r} for i, r in excluded],
            "blocking": blocking, "final_export_allowed": False}
