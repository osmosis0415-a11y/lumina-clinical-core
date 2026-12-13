"""Synthetic performance benchmark for the clinical backend (no patient data).

Usage: python -m dsa.perf_bench [days ...]     e.g. python -m dsa.perf_bench 7 30 90
Timings depend on hardware; record the machine with any result.
"""
import json
import sys
import time
import tracemalloc

from dsa.chronology import build_timeline
from dsa.claim_verifier import verify
from dsa.evidence_ledger import Fact
from dsa.fact_intake import promote
from dsa.narrative import draft
from dsa.reconciliation import reconcile

ANALYTES = [("lab.hemoglobin", "g/dL"), ("lab.tlc", "cells/cumm"), ("lab.platelets", "/cumm"), ("lab.creatinine", "mg/dL"),
            ("lab.urea", "mg/dL"), ("lab.sodium", "mmol/L"), ("lab.potassium", "mmol/L"), ("lab.ast", "IU/L"),
            ("lab.alt", "IU/L"), ("lab.total_bilirubin", "mg/dL")]
DRUGS = ["drug_a", "drug_b", "drug_c", "drug_d", "drug_e"]


def synthetic_admission(days, enc="PERF", inst="perf-inst"):
    facts, n = [], 0

    def add(field, value, day, assertion="present"):
        nonlocal n
        n += 1
        facts.append(Fact(f"f{n}", enc, field, value, f"perf:p{n // 20}", 1 + n // 20, f"r{n}", day, "dr-perf",
                          assertion, inst))
    start = 1
    iso = lambda k: f"2026-{1 + (k - 1) // 28:02d}-{1 + (k - 1) % 28:02d}"
    add("encounter.admission_date", iso(start), None)
    add("encounter.discharge_date", iso(days), None)
    add("diagnosis.primary", "Synthetic condition", iso(1))
    for k in range(1, days + 1):
        add("progress.note", f"Synthetic progress day {k}", iso(k))
        for i, (a, u) in enumerate(ANALYTES):
            add(a, {"value": round(1 + (k * 7 + i) % 50 / 3, 1), "unit": u}, iso(k))
        for j, dname in enumerate(DRUGS):
            add("medication." + dname, {"status": "administered", "dose": f"{10 * (j + 1)} mg", "route": "oral"}, iso(k))
    for dname in DRUGS[:3]:
        add("medication." + dname, {"status": "discharge", "dose": "10 mg", "route": "oral", "frequency": "BD"}, None)
    for field, value in [("discharge_condition.general", "Stable"), ("advice.diet", "Normal diet"),
                         ("followup.opd", "OPD after 1 week"), ("complaint.main", "Synthetic complaint")]:
        add(field, value, iso(days))
    return facts


def _timed(fn):
    t = time.perf_counter()
    out = fn()
    return out, (time.perf_counter() - t) * 1000


def bench(days):
    facts, ms_build = _timed(lambda: synthetic_admission(days))
    extraction = {"source_sha256": "e" * 64, "encounter_id": "PERF", "candidates": [
        {"field": "x", "transcription": "1", "region": "r", "date_as_written": None, "status": "UNVERIFIED"}] * 50}
    _, ms_promote = _timed(lambda: [promote(extraction, i, fact_id=f"p{i}", confirmed_encounter="PERF", verified_by="dr",
                                            page=1, field="lab.x", value=1, clinical_date=None, assertion="present") for i in range(50)])
    tracemalloc.start()
    rec, ms_rec = _timed(lambda: reconcile("PERF", facts, "perf-inst"))
    tl, ms_tl = _timed(lambda: build_timeline(rec))
    doc, ms_draft = _timed(lambda: draft(rec, tl))
    ver, ms_ver = _timed(lambda: verify(doc, facts))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"days": days, "facts": len(facts), "claims": len(doc["claims"]),
            "fact_construction_ms": round(ms_build, 1), "intake_promote_ms_per_candidate": round(ms_promote / 50, 3),
            "reconciliation_ms": round(ms_rec, 1), "chronology_ms": round(ms_tl, 1),
            "narrative_ms": round(ms_draft, 1), "verification_ms": round(ms_ver, 1),
            "peak_memory_mb": round(peak / 1e6, 1), "critical_issues": ver["critical_count"]}


def main(argv):
    days = [int(a) for a in argv] or [7, 14, 30, 90]
    print(json.dumps([bench(d) for d in days], indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
