"""Read-only clinical documentation review; never recommends treatment."""
import copy
import math
from dsa.reconciliation import reconcile
from dsa.investigations import grid_table
from dsa.medication import MED_PREFIX

def review(encounter, institution, facts):
    facts = tuple(facts)
    rec = reconcile(encounter, facts, institution)
    ids = set()
    medications = []
    for key, med in rec["medications"].items():
        ids.update(e["evidence_id"] for e in med["events"])
        discharge = med["discharge_entries"]
        assertions = {e["assertion"] for e in discharge}
        medications.append(dict(med, discharge_review_status=(
            "NOT_DOCUMENTED" if not discharge else
            "REVIEW_REQUIRED" if len(assertions) > 1 or "uncertain" in assertions or
            any(k == "MED_CONFLICTING_DISCHARGE_ENTRIES" and ref == key for k, ref in rec["medication_flags"])
            else "DOCUMENTED_ONLY")))
    grid = rec["investigations"]
    series = []
    for row in grid["rows"]:
        points, omitted = [], []
        for day, cell in row["cells"].items():
            rs = cell["results"]
            ids.update(r["evidence_id"] for r in rs)
            r = rs[0]
            # Only comparable, explicitly dated, present numeric observations.
            # No unit conversion, averaging, inferred order or clinical judgement.
            comparable = (cell["status"] != "CONFLICT" and bool(row["unit"])
                          and all(x["assertion"] == "present" and type(x["value"]) in (int,float)
                                  and math.isfinite(x["value"]) for x in rs)
                          and len({(x["date_basis"], str(x["specimen"]), str(x["method"])) for x in rs}) == 1)
            if comparable:
                points.append({"date": day, "value": r["value"], "date_basis": r["date_basis"],
                               "specimen": r["specimen"], "method": r["method"],
                               "evidence_ids": [x["evidence_id"] for x in rs]})
            else:
                omitted.append({"date": day, "reason": "NOT_COMPARABLE", "evidence_ids": [x["evidence_id"] for x in rs]})
        ids.update(r["evidence_id"] for r in row["undated"])
        groups = {}
        for p in points:
            key = (p["date_basis"], str(p["specimen"]), str(p["method"]))
            groups.setdefault(key, []).append(p)
        series.append({"panel": row["panel"], "analyte": row["analyte"], "unit": row["unit"],
                       "groups": list(groups.values()), "omitted": omitted,
                       "undated_evidence_ids": sorted(r["evidence_id"] for r in row["undated"])})
    sources = {f.id: {"source": f.source, "page": f.page, "region": f.region,
                       "anchors": f.anchors, "verified_by": f.verified_by, "verbatim": f.verbatim}
               for f in facts if f.id in ids and f.encounter == encounter and f.institution == institution}
    return copy.deepcopy({"evidence_hash": rec["evidence_hash"], "medications": medications,
                          "medication_flags": rec["medication_flags"], "investigations": grid,
                          "investigation_table": grid_table(grid), "numeric_series": series,
                          "sources": sources, "excluded": rec["excluded"],
                          "status": "DRAFT_ONLY", "final_export_allowed": False})
