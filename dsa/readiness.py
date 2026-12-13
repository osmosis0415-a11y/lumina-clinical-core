"""Conservative documentation readiness, never clinical fitness for discharge."""
import copy
import hashlib
import json
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from dsa.narrative import PROFILES
from dsa.claim_verifier import verify

def conflict_groups(rec):
    groups = []
    def add(kind, ref, ids):
        ids = sorted(set(ids))
        key = hashlib.sha256(json.dumps([kind, ref, ids]).encode()).hexdigest()
        groups.append(dict(key=key, kind=kind, ref=ref, evidence_ids=ids))
    for o in rec["observations"]:
        if o["status"] in ("CONFLICT", "MULTIPLE_VALUES"):
            add("OBSERVATION", [o["field"], o["clinical_date"]], o["evidence_ids"])
    for row in rec["investigations"]["rows"]:
        for day, cell in row["cells"].items():
            if cell["status"] == "CONFLICT":
                add("INVESTIGATION", [row["field"], row["unit"], day],
                    [r["evidence_id"] for r in cell["results"]])
    for drug, med in rec["medications"].items():
        es = med["discharge_entries"]
        flags = rec["medication_flags"]
        if len({e["assertion"] for e in es}) > 1 or any(
                k == "MED_CONFLICTING_DISCHARGE_ENTRIES" and ref == drug for k, ref in flags):
            add("DISCHARGE_MEDICATION", drug, [e["evidence_id"] for e in es])
        for k, ref in flags:
            if k == "MED_CONFLICTING_ORDERS" and ref.startswith(drug + "@"):
                day = ref.rsplit("@", 1)[1]
                add("MEDICATION_ORDER", ref, [e["evidence_id"] for e in med["events"]
                    if e["clinical_date"] == day and e["status"] in ("ordered","prescribed")
                    and e["assertion"] == "present"])
    for kind, ref in build_timeline(rec)["flags"]:
        if kind == "EVENT_DATE_CONFLICT":
            field, dates = ref.rsplit("@", 1)
            add("EVENT_DATE", ref, [i for o in rec["observations"]
                if o["field"] == field and o["clinical_date"] in dates.split("|")
                for i in o["evidence_ids"]])
    return sorted(groups, key=lambda g: g["key"])

def assess(encounter, institution, facts, document=None, department="general_medicine"):
    facts = tuple(facts)
    rec = reconcile(encounter, facts, institution)
    groups = conflict_groups(rec)
    ids = {i for g in groups for i in g["evidence_ids"]}
    sources = {f.id: dict(source=f.source, page=f.page, region=f.region, anchors=f.anchors,
                         value=f.value, assertion=f.assertion, verified_by=f.verified_by)
               for f in facts if f.id in ids and f.encounter == encounter and f.institution == institution}
    if document is None:
        missing = list(PROFILES[department]["essential"])
        check = None
        status = "DRAFT_REQUIRED"
    else:
        check = verify(document, facts)
        profile = PROFILES[document["department"]]
        missing = [s for s in profile["essential"] if not any(
            c["section"] == s and c["kind"] != "missing" for c in document["claims"])]
        status = ("BLOCKED" if groups or rec["blocking"] or missing or check["critical_count"]
                  or check["unresolved_conflicts"] else
                  "REVIEW_REQUIRED" if check["major_count"] else "READY_FOR_CLINICIAN_REVIEW")
    return copy.deepcopy(dict(status=status, evidence_hash=rec["evidence_hash"], conflicts=groups,
                              sources=sources, missing_essential=missing, verification=check,
                              excluded=rec["excluded"], final_export_allowed=False,
                              clinical_discharge_authorized=False))
