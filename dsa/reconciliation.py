"""Reconcile verified facts into observations without choosing between sources.

Agreement is reported, disagreement is preserved as CONFLICT or MULTIPLE_VALUES,
and nothing is resolved automatically. Medications and investigations get their
own structures (dsa.medication, dsa.investigations); nothing is interpreted.
"""
from dsa.evidence_ledger import INVARIANT_FIELDS, canonical_value, usable_facts
from dsa.medication import MED_PREFIX, reconcile_medications
from dsa.investigations import build_grid


def _observation(field, day, entries):
    variants = {}
    for f in entries:
        key = (canonical_value(f.value), f.assertion)
        v = variants.setdefault(key, {"value": f.value, "assertion": f.assertion, "evidence_ids": [], "originals": []})
        v["evidence_ids"].append(f.id)
        v["originals"].append({"evidence_id": f.id, "value": f.value, "verbatim": f.verbatim})
    values = sorted(variants.values(), key=lambda v: min(v["evidence_ids"]))
    for v in values:
        v["evidence_ids"].sort()
        v["originals"].sort(key=lambda o: o["evidence_id"])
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
            "evidence_ids": sorted(i for v in values for i in v["evidence_ids"]),
            "source_count": len(entries)}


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
    meds, med_flags = reconcile_medications(usable)
    grid = build_grid(usable)
    blocking = packet["blocking"] or any(o["status"] == "CONFLICT" for o in observations)
    return {"encounter": encounter, "institution": institution, "evidence_hash": packet["evidence_hash"],
            "observations": observations, "medications": meds, "investigations": grid,
            "flags": packet["flags"] + med_flags + grid["flags"],
            "medication_flags": med_flags, "investigation_flags": grid["flags"],
            "excluded": [{"id": i, "reason": r} for i, r in excluded],
            "blocking": blocking, "final_export_allowed": False}
