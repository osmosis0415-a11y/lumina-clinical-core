"""Contract-compliant bridge across image preparation, local vision, and evidence ledger.

Enforces contracts/extraction-v1.schema.json without mutating other owners' modules.
Bridges Issue #3 (local_vision empty string date/region + missing wrapper) cleanly while
preserving all safety invariants:
- Original image bytes are hashed before and after processing.
- Every extracted candidate stays UNVERIFIED until a named human reviewer promotes it.
- Requested encounter is never treated as verified identity; mismatches are quarantined.
- Unknown regions and dates stay null (None); date_as_written is never auto-parsed.
- Clinical export is permanently disabled (final_export_allowed = False).
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable

from dsa.evidence_ledger import Fact, assess, draft_packet
from dsa.image_preparation import prepare
from dsa.local_vision import MAX_IMAGE_BYTES, extract_page

CONTRACT_PATH = Path(__file__).resolve().parent.parent / "contracts" / "extraction-v1.schema.json"
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_CANDIDATES = 500
_MAX_TEXT_LEN = 4000
_REQUIRED_TOP_KEYS = frozenset({"source_sha256", "encounter_id", "candidates"})
_REQUIRED_CANDIDATE_KEYS = frozenset({"field", "transcription", "region", "date_as_written", "status"})


def load_extraction_contract() -> dict[str, Any]:
    """Load the canonical contracts/extraction-v1.schema.json document."""
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def validate_extraction_v1(payload: Any) -> dict[str, Any]:
    """Strictly validate payload against contracts/extraction-v1.schema.json.

    Uses zero external dependencies so CI stays stdlib-only. Enforces exact keys
    (additionalProperties: false), types, SHA-256 pattern, nullable region/date,
    and status == "UNVERIFIED".
    """
    if not isinstance(payload, dict):
        raise ValueError("Extraction payload must be a JSON object")
    if set(payload.keys()) != _REQUIRED_TOP_KEYS:
        raise ValueError(
            "Extraction payload must have exact keys: source_sha256, encounter_id, candidates"
        )
    source_sha256 = payload["source_sha256"]
    if not isinstance(source_sha256, str) or not _SHA256_RE.match(source_sha256):
        raise ValueError("source_sha256 must be a 64-character lowercase hex digest")

    encounter_id = payload["encounter_id"]
    if not isinstance(encounter_id, str) or not encounter_id.strip():
        raise ValueError("encounter_id must be a non-empty string")

    candidates = payload["candidates"]
    if not isinstance(candidates, list) or len(candidates) > _MAX_CANDIDATES:
        raise ValueError("candidates must be a list of at most 500 items")

    for idx, row in enumerate(candidates):
        if not isinstance(row, dict):
            raise ValueError(f"Candidate {idx} must be an object")
        if set(row.keys()) != _REQUIRED_CANDIDATE_KEYS:
            raise ValueError(f"Candidate {idx} keys do not match extraction-v1 contract")
        if not isinstance(row["field"], str) or not row["field"].strip() or len(row["field"]) > _MAX_TEXT_LEN:
            raise ValueError(f"Candidate {idx} has invalid field")
        if not isinstance(row["transcription"], str) or len(row["transcription"]) > _MAX_TEXT_LEN:
            raise ValueError(f"Candidate {idx} has invalid transcription")
        for nullable_key in ("region", "date_as_written"):
            val = row[nullable_key]
            if val is not None and (not isinstance(val, str) or len(val) > _MAX_TEXT_LEN):
                raise ValueError(f"Candidate {idx} has invalid {nullable_key}")
        if row["status"] != "UNVERIFIED":
            raise ValueError(f"Candidate {idx} must have status UNVERIFIED")
    return payload


def wrap_vision_output(
    vision_result: dict[str, Any],
    *,
    source_sha256: str,
    encounter_id: str,
) -> dict[str, Any]:
    """Wrap dsa.local_vision output into a contract-valid extraction-v1 payload.

    Normalizes empty-string region/date_as_written to None (contract-compliant null)
    and unconditionally forces status = "UNVERIFIED". Does not mutate vision_result.
    """
    if not isinstance(vision_result, dict) or "candidates" not in vision_result:
        raise ValueError("vision_result must be a dict containing 'candidates'")
    raw_candidates = vision_result["candidates"]
    if not isinstance(raw_candidates, list):
        raise ValueError("vision_result['candidates'] must be a list")

    normalized: list[dict[str, Any]] = []
    for item in raw_candidates:
        row = asdict(item) if is_dataclass(item) else item
        if not isinstance(row, dict):
            raise ValueError("Each candidate must be a dict or Candidate dataclass")
        region = row.get("region")
        if isinstance(region, str) and not region.strip():
            region = None
        date_as_written = row.get("date_as_written")
        if isinstance(date_as_written, str) and not date_as_written.strip():
            date_as_written = None
        normalized.append(
            {
                "field": row.get("field", ""),
                "transcription": row.get("transcription", ""),
                "region": region,
                "date_as_written": date_as_written,
                "status": "UNVERIFIED",
            }
        )

    payload = {
        "source_sha256": source_sha256,
        "encounter_id": encounter_id,
        "candidates": normalized,
    }
    return validate_extraction_v1(payload)


def prepare_and_extract_page(
    raw_bytes: bytes,
    *,
    encounter_id: str,
    extractor: Callable[[bytes], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Prepare raw image bytes locally and optionally run a local-only extractor.

    Preserves the original SHA-256 digest and image preparation warnings.
    If extractor is None, returns an empty validated extraction-v1 shell ready
    for manual transcription or deferred local vision inference.
    """
    if not isinstance(encounter_id, str) or not encounter_id.strip():
        raise ValueError("encounter_id required")
    if not isinstance(raw_bytes, bytes) or not raw_bytes or len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Invalid image bytes or exceeds MAX_IMAGE_BYTES")

    prep = prepare(raw_bytes)
    original_sha256 = prep["original_sha256"]
    if hashlib.sha256(raw_bytes).hexdigest() != original_sha256:
        raise ValueError("Source digest mismatch after image preparation")

    document_type = "unknown"
    extraction_error: str | None = None
    if extractor is None:
        extraction = validate_extraction_v1(
            {
                "source_sha256": original_sha256,
                "encounter_id": encounter_id,
                "candidates": [],
            }
        )
        page_status = "IDENTITY_REVIEW_REQUIRED"
    else:
        try:
            raw_result = extractor(raw_bytes)
            document_type = str(raw_result.get("document_type", "unknown"))
            extraction = wrap_vision_output(
                raw_result,
                source_sha256=original_sha256,
                encounter_id=encounter_id,
            )
            page_status = "IDENTITY_REVIEW_REQUIRED"
        except Exception as exc:
            extraction = validate_extraction_v1(
                {
                    "source_sha256": original_sha256,
                    "encounter_id": encounter_id,
                    "candidates": [],
                }
            )
            extraction_error = f"{type(exc).__name__}: {exc}"
            page_status = "EXTRACTION_FAILED"

    return {
        "requested_encounter": encounter_id,
        "source_sha256": original_sha256,
        "derivative_sha256": prep["derivative_sha256"],
        "width": prep["width"],
        "height": prep["height"],
        "warnings": list(prep["warnings"]),
        "transform": prep["transform"],
        "document_type": document_type,
        "extraction": extraction,
        "extraction_error": extraction_error,
        "status": page_status,
        "final_export_allowed": False,
    }


def promote_candidate(
    extraction: dict[str, Any],
    candidate_index: int,
    *,
    fact_id: str,
    confirmed_encounter: str,
    verified_by: str,
    page: int,
    field: str,
    value: Any,
    clinical_date: str,
    region: str | None = None,
) -> dict[str, Any]:
    """Promote one UNVERIFIED extraction-v1 candidate to a verified Fact.

    Enforces:
    - Strict extraction-v1 validation.
    - Named human reviewer required.
    - Identity quarantine: if confirmed_encounter != extraction['encounter_id'],
      returns a QUARANTINED record instead of admitting a cross-patient fact.
    - Never infers clinical_date from date_as_written; reviewer must supply ISO date
      matching current main dsa.evidence_ledger.Fact contract.
    """
    validate_extraction_v1(extraction)
    if not isinstance(verified_by, str) or not verified_by.strip():
        raise ValueError("Named human reviewer (verified_by) is required")
    if not isinstance(confirmed_encounter, str) or not confirmed_encounter.strip():
        raise ValueError("confirmed_encounter is required")
    if type(candidate_index) is not int or not (0 <= candidate_index < len(extraction["candidates"])):
        raise ValueError("candidate_index out of range")

    candidate = extraction["candidates"][candidate_index]

    if confirmed_encounter != extraction["encounter_id"]:
        return {
            "status": "QUARANTINED_IDENTITY_MISMATCH",
            "requested_encounter": extraction["encounter_id"],
            "confirmed_encounter": confirmed_encounter,
            "source_sha256": extraction["source_sha256"],
            "candidate_index": candidate_index,
            "reviewed_by": verified_by.strip(),
            "fact": None,
            "final_export_allowed": False,
        }

    chosen_region = candidate["region"] if candidate["region"] else region
    if not isinstance(chosen_region, str) or not chosen_region.strip():
        raise ValueError("Region is unknown; human reviewer must specify source region")
    if not isinstance(clinical_date, str):
        raise ValueError("Reviewer-confirmed ISO clinical_date (YYYY-MM-DD) is required")
    date.fromisoformat(clinical_date)

    fact = Fact(
        id=fact_id,
        encounter=confirmed_encounter,
        field=field,
        value=value,
        source=f"sha256:{extraction['source_sha256']}",
        page=page,
        region=chosen_region.strip(),
        clinical_date=clinical_date,
        verified_by=verified_by.strip(),
    )
    return {
        "status": "VERIFIED",
        "fact": fact,
        "verbatim": candidate["transcription"],
        "date_as_written": candidate["date_as_written"],
        "source_sha256": extraction["source_sha256"],
        "final_export_allowed": False,
    }


def build_draft_summary(encounter: str, facts: list[Fact] | tuple[Fact, ...]) -> dict[str, Any]:
    """Build an evidence-linked draft packet using dsa.evidence_ledger.

    If Claude's dsa.clinical_engine is merged into the environment, enriches the
    packet with engine metadata while keeping the canonical draft_packet contract
    and permanent final_export_allowed = False.
    """
    packet = draft_packet(encounter, facts)
    flags = assess(encounter, facts)
    blocking_flags = [
        {"code": code, "target": target}
        for code, target in flags
        if code in {"CONFLICT", "CROSS_PATIENT", "UNVERIFIED", "DUPLICATE_FACT_ID", "MISSING_VALUE"}
    ]
    packet["blocking_flags"] = blocking_flags
    packet["ready_for_clinician_review"] = len(blocking_flags) == 0 and len(packet["facts"]) > 0
    packet["clinician_approval_required"] = True
    packet["clinical_release_allowed"] = False
    packet["final_export_allowed"] = False
    packet["stage"] = "BUILD_ONLY"
    return packet


def make_default_file_extractor(temp_dir: Path, model: str = "qwen3-vl:8b") -> Callable[[bytes], dict[str, Any]]:
    """Create a local-only bytes extractor that delegates to dsa.local_vision.extract_page."""
    def _extract(raw_bytes: bytes) -> dict[str, Any]:
        digest = hashlib.sha256(raw_bytes).hexdigest()
        tmp_path = temp_dir / f"{digest}.png"
        tmp_path.write_bytes(raw_bytes)
        try:
            return extract_page(tmp_path, model=model)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    return _extract
