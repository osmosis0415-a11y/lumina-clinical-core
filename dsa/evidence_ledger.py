"""Experimental evidence ledger. Synthetic data only until validated.

A Fact is one clinician-verified observation tied to its source page and region.
Nothing here authorizes clinical use; every packet stays DRAFT_ONLY.
"""
from dataclasses import dataclass, asdict
from datetime import date
from typing import Any, Optional
import json
import hashlib
import math
import re

ASSERTIONS = frozenset({"present", "absent", "uncertain"})
# Fields that must hold one value for the whole encounter, whatever the date.
INVARIANT_FIELDS = frozenset({
    "patient.sex", "patient.uhid", "patient.name", "patient.dob", "patient.blood_group",
    "procedure.tubectomy_status", "encounter.admission_date", "encounter.discharge_date",
})
# Flags that make the whole packet unsafe to draft from until a human resolves them.
BLOCKING_FLAGS = frozenset({"DUPLICATE_FACT_ID", "CROSS_PATIENT", "CROSS_INSTITUTION", "CONFLICT"})
MAX_FACTS = 5000
MAX_TEXT = 4000
MAX_VALUE_JSON = 20000
MAX_ANCHORS = 32
_HEX64 = re.compile(r"[a-f0-9]{64}")


def _anchor(a, source):
    """Validate one evidence-v2-shaped anchor at the backend boundary; return a normalized copy."""
    if not isinstance(a, dict) or set(a) != {"page", "bbox", "source_sha256"}:
        raise ValueError("Invalid anchor")
    if type(a["page"]) is not int or not 1 <= a["page"] <= 10000:
        raise ValueError("Invalid anchor page")
    sha = a["source_sha256"]
    if not isinstance(sha, str) or not _HEX64.fullmatch(sha):
        raise ValueError("Invalid anchor source digest")
    if source.startswith("sha256:") and source != "sha256:" + sha:
        raise ValueError("Anchor source does not match fact source")
    box = a["bbox"]
    if not isinstance(box, (list, tuple)) or len(box) != 4 or any(
            type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in box):
        raise ValueError("Invalid anchor geometry")
    if not (box[0] < box[2] and box[1] < box[3]):
        raise ValueError("Degenerate anchor geometry")
    return {"page": a["page"], "bbox": [float(n) for n in box], "source_sha256": sha}


def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


@dataclass(frozen=True)
class Fact:
    id: str
    encounter: str
    field: str
    value: Any
    source: str
    page: int
    region: str
    clinical_date: Optional[str]  # ISO date as verified, or None when unknown. Never inferred.
    verified_by: str = ""
    assertion: str = "present"    # present | absent (documented negative) | uncertain
    institution: str = ""
    verbatim: str = ""            # original transcription, kept for audit
    anchors: tuple = ()           # evidence-v2 style {"page","bbox","source_sha256"}; empty = location unknown

    def __post_init__(self):
        if not all(_nonempty_str(x) for x in (self.id, self.encounter, self.field, self.source, self.region)):
            raise ValueError("Missing evidence identity")
        if type(self.page) is not int or self.page < 1:
            raise ValueError("Invalid page")
        if self.clinical_date is not None:
            if not isinstance(self.clinical_date, str):
                raise ValueError("Invalid clinical date")
            date.fromisoformat(self.clinical_date)
        if not isinstance(self.verified_by, str) or not isinstance(self.institution, str):
            raise ValueError("Invalid verifier or institution")
        if self.assertion not in ASSERTIONS:
            raise ValueError("Invalid assertion")
        if not isinstance(self.verbatim, str) or len(self.verbatim) > MAX_TEXT:
            raise ValueError("Invalid verbatim text")
        if any(len(x) > MAX_TEXT for x in (self.id, self.encounter, self.field, self.source, self.region)):
            raise ValueError("Evidence identity too long")
        if len(json.dumps(self.value, allow_nan=False)) > MAX_VALUE_JSON:
            raise ValueError("Value too large")
        if not isinstance(self.anchors, (tuple, list)) or len(self.anchors) > MAX_ANCHORS:
            raise ValueError("Invalid anchors")
        object.__setattr__(self, "anchors", tuple(_anchor(a, self.source) for a in self.anchors))
        if self.anchors and self.page not in {a["page"] for a in self.anchors}:
            raise ValueError("Fact page must be one of its anchored pages")

    @property
    def verified(self):
        return bool(self.verified_by.strip())

    @property
    def missing(self):
        return self.value is None or (isinstance(self.value, str) and not self.value.strip())


def canonical_value(value):
    """Comparison key only; original values are always preserved."""
    if isinstance(value, str):
        return "s:" + " ".join(value.split()).casefold()
    return "j:" + json.dumps(value, sort_keys=True, allow_nan=False)


def _in_scope(f, encounter, institution):
    return f.encounter == encounter and (institution is None or f.institution == institution)


def assess(encounter, facts, institution=None):
    """Conservative draft checks; not clinical approval."""
    facts = tuple(facts)
    if len(facts) > MAX_FACTS:
        raise ValueError("Too many facts")
    flags = []
    invariant = {}
    dated = {}
    ids = set()
    for f in facts:
        if not isinstance(f, Fact):
            raise ValueError("Facts must be Fact instances")
        if f.id in ids:
            flags.append(("DUPLICATE_FACT_ID", f.id))
        ids.add(f.id)
        if f.encounter != encounter:
            flags.append(("CROSS_PATIENT", f.id))
            continue
        if institution is not None and f.institution != institution:
            flags.append(("CROSS_INSTITUTION", f.id))
            continue
        if not f.verified:
            flags.append(("UNVERIFIED", f.id))
        if f.missing:
            flags.append(("MISSING_VALUE", f.id))
        if f.field in INVARIANT_FIELDS:
            invariant.setdefault(f.field, []).append(f)
        elif f.clinical_date is not None:
            dated.setdefault((f.field, f.clinical_date), []).append(f)
    for field, entries in invariant.items():
        if len({(canonical_value(f.value), f.assertion) for f in entries}) > 1:
            flags.append(("CONFLICT", field))
    # Same field, same day, one record says present and another says absent.
    for (field, day), entries in dated.items():
        if {"present", "absent"} <= {f.assertion for f in entries}:
            flags.append(("CONFLICT", f"{field}@{day}"))
    return flags


def draft_packet(encounter, facts, institution=None):
    facts = tuple(facts)
    flags = assess(encounter, facts, institution)
    accepted = [asdict(f) for f in facts if _in_scope(f, encounter, institution)]
    flagged = {ref for kind, ref in flags if kind in {"DUPLICATE_FACT_ID", "UNVERIFIED", "MISSING_VALUE"}}
    usable = [f["id"] for f in accepted if f["id"] not in flagged]
    canonical = json.dumps(accepted, sort_keys=True, allow_nan=False)
    return {"encounter": encounter, "institution": institution, "facts": accepted, "flags": flags,
            "verified_fact_ids": usable,
            "blocking": any(kind in BLOCKING_FLAGS for kind, _ in flags),
            "evidence_hash": hashlib.sha256(canonical.encode()).hexdigest(),
            "status": "DRAFT_ONLY", "final_export_allowed": False}


def usable_facts(encounter, facts, institution=None):
    """Facts that downstream drafting may cite: in scope, verified, unique id, non-empty."""
    facts = tuple(facts)
    packet = draft_packet(encounter, facts, institution)
    keep = set(packet["verified_fact_ids"])
    return [f for f in facts if _in_scope(f, encounter, institution) and f.id in keep], packet
