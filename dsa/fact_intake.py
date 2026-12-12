"""Human verification step: UNVERIFIED extraction candidate -> verified Fact.

Validates payloads against contracts/extraction-v1.schema.json without extra
dependencies. A model can never promote its own output; a named reviewer must
confirm the encounter identity and supply the value read from the source page.
"""
import re
from dsa.evidence_ledger import Fact, MAX_TEXT

_SHA = re.compile(r"^[a-f0-9]{64}$")
_CANDIDATE_KEYS = {"field", "transcription", "region", "date_as_written", "status"}
MAX_CANDIDATES = 500


def validate_extraction(payload):
    """Raise ValueError unless payload matches extraction-v1."""
    if not isinstance(payload, dict) or set(payload) != {"source_sha256", "encounter_id", "candidates"}:
        raise ValueError("Extraction must have exactly source_sha256, encounter_id, candidates")
    if not isinstance(payload["source_sha256"], str) or not _SHA.match(payload["source_sha256"]):
        raise ValueError("Invalid source_sha256")
    if not isinstance(payload["encounter_id"], str) or not payload["encounter_id"]:
        raise ValueError("Invalid encounter_id")
    rows = payload["candidates"]
    if not isinstance(rows, list) or len(rows) > MAX_CANDIDATES:
        raise ValueError("Invalid candidates")
    for row in rows:
        if not isinstance(row, dict) or set(row) != _CANDIDATE_KEYS:
            raise ValueError("Candidate keys do not match contract")
        if not isinstance(row["field"], str) or not row["field"]:
            raise ValueError("Invalid candidate field")
        if not isinstance(row["transcription"], str) or len(row["transcription"]) > MAX_TEXT:
            raise ValueError("Invalid transcription")
        for k in ("region", "date_as_written"):
            if row[k] is not None and (not isinstance(row[k], str) or len(row[k]) > MAX_TEXT):
                raise ValueError(f"Invalid {k}")
        if row["status"] != "UNVERIFIED":
            raise ValueError("Candidates must arrive UNVERIFIED")
    return payload


def promote(extraction, index, *, fact_id, confirmed_encounter, verified_by, page, field, value,
            clinical_date, assertion="present", institution="", region=None):
    """Create a verified Fact from one candidate after human review.

    clinical_date must be what the reviewer confirmed from the source, or None.
    It is never derived from date_as_written automatically.
    """
    validate_extraction(extraction)
    if not isinstance(verified_by, str) or not verified_by.strip():
        raise ValueError("A named human reviewer is required")
    if confirmed_encounter != extraction["encounter_id"]:
        # The requested encounter is not verified identity; mismatch means quarantine.
        raise ValueError("Reviewer-confirmed encounter does not match requested encounter")
    rows = extraction["candidates"]
    if type(index) is not int or not 0 <= index < len(rows):
        raise ValueError("Candidate index out of range")
    cand = rows[index]
    chosen_region = cand["region"] if cand["region"] else region
    if not isinstance(chosen_region, str) or not chosen_region.strip():
        raise ValueError("Region unknown; reviewer must locate the value on the page")
    return Fact(id=fact_id, encounter=confirmed_encounter, field=field, value=value,
                source="sha256:" + extraction["source_sha256"], page=page, region=chosen_region,
                clinical_date=clinical_date, verified_by=verified_by.strip(), assertion=assertion,
                institution=institution, verbatim=cand["transcription"])
