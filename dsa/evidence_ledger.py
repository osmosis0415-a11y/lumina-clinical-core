"""Experimental evidence ledger. Synthetic data only until validated."""
from dataclasses import dataclass
from datetime import date
from typing import Any
import json
import hashlib

@dataclass(frozen=True)
class Fact:
    id: str
    encounter: str
    field: str
    value: Any
    source: str
    page: int
    region: str
    clinical_date: str
    verified_by: str = ""

    def __post_init__(self):
        if not all((self.id,self.encounter,self.field,self.source,self.region)):
            raise ValueError("Missing evidence identity")
        if self.page < 1:
            raise ValueError("Invalid page")
        date.fromisoformat(self.clinical_date)
        json.dumps(self.value, allow_nan=False)

def assess(encounter, facts):
    """Conservative draft checks; not clinical approval."""
    flags = []
    groups = {}
    ids = set()
    for f in facts:
        if f.id in ids:
            flags.append(("DUPLICATE_FACT_ID", f.id))
        ids.add(f.id)
        if f.encounter != encounter:
            flags.append(("CROSS_PATIENT", f.id))
            continue
        if not f.verified_by.strip():
            flags.append(("UNVERIFIED", f.id))
        if f.value is None or f.value == "":
            flags.append(("MISSING_VALUE", f.id))
        # These fields require explicit reconciliation across the encounter.
        if f.field in {"patient.sex","patient.uhid","procedure.tubectomy_status"}:
            groups.setdefault(f.field, []).append(f)
    for field, entries in groups.items():
        values = {json.dumps(f.value,sort_keys=True) for f in entries}
        if len(values)>1:
            flags.append(("CONFLICT", field))
    return flags

def draft_packet(encounter, facts):
    facts = tuple(facts)
    flags = assess(encounter,facts)
    accepted = [f.__dict__ for f in facts if f.encounter==encounter]
    canonical = json.dumps(accepted,sort_keys=True,allow_nan=False)
    return {"encounter":encounter,"facts":accepted,"flags":flags,
            "evidence_hash":hashlib.sha256(canonical.encode()).hexdigest(),
            "status":"DRAFT_ONLY","final_export_allowed":False}

