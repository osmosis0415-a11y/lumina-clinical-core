"""Hardened structured clinical extraction schema with extraction-v1 contract compliance.

Zero external schema/validation dependencies (pure Python stdlib + strict validators).
Enforces:
- Mandatory institution_id and encounter_id association; extracted identity is always UNVERIFIED.
- Strict bounding box checks against original image dimensions; insufficient evidence marked explicitly.
- Explicit MedicationEventType separating ORDER, ADMINISTRATION, WITHHELD, DISCONTINUED, DISCHARGE_INSTRUCTION.
- Strict additionalProperties rejection on inbound/outbound payloads.
- Full compatibility with contracts/extraction-v1.schema.json (every candidate UNVERIFIED).
- Permanent BUILD-stage invariants: auto_approved=False, final_export_allowed=False.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from dsa.multimodal.evidence import validate_bbox_norm, validate_bbox_px

ENGINE_VERSION = "1.1.0-hardened-offline"
SCHEMA_VERSION = "2.0.0-proposed"
CONTRACT_V1_PATH = Path(__file__).resolve().parents[2] / "contracts" / "extraction-v1.schema.json"
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_TEXT = 4000
_MAX_CANDIDATES = 500


class DocumentType(str, Enum):
    HANDWRITTEN_CASE_SHEET = "handwritten_case_sheet"
    MEDICATION_CHART = "medication_chart"
    INVESTIGATION_REPORT = "investigation_report"
    OPERATIVE_NOTE = "operative_note"
    MIXED_OR_UNKNOWN = "mixed_or_unknown"


class AssertionStatus(str, Enum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"
    UNCERTAIN = "UNCERTAIN"
    HISTORICAL = "HISTORICAL"
    FAMILY_HISTORY = "FAMILY_HISTORY"
    CONDITIONAL = "CONDITIONAL"


class EntityCategory(str, Enum):
    CHIEF_COMPLAINT = "chief_complaint"
    SYMPTOM = "symptom"
    DIAGNOSIS = "diagnosis"
    PROCEDURE = "procedure"
    FINDING = "finding"
    VITAL_SIGN = "vital_sign"
    ALLERGY = "allergy"
    HISTORY = "history"
    PLAN = "plan"
    OTHER = "other"


class OrderStatus(str, Enum):
    ACTIVE = "ACTIVE"
    HOLD = "HOLD"
    DISCONTINUED = "DISCONTINUED"
    PRN = "PRN"
    STAT = "STAT"
    UNCERTAIN = "UNCERTAIN"


class MedicationEventType(str, Enum):
    """Distinguishes medication clinical events without unsafe cross-inference."""

    ORDER = "ORDER"
    ADMINISTRATION = "ADMINISTRATION"
    WITHHELD = "WITHHELD"
    DISCONTINUED = "DISCONTINUED"
    DISCHARGE_INSTRUCTION = "DISCHARGE_INSTRUCTION"
    UNKNOWN = "UNKNOWN"


class DuplicateStatus(str, Enum):
    UNIQUE = "UNIQUE"
    EXACT_DUPLICATE = "EXACT_DUPLICATE"
    NEAR_DUPLICATE_REPHOTO = "NEAR_DUPLICATE_REPHOTO"
    PARTIAL_OVERLAP = "PARTIAL_OVERLAP"


class EvidenceStatus(str, Enum):
    GROUNDED = "GROUNDED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class QuarantineStatus(str, Enum):
    NONE = "NONE"
    QUARANTINED_FAILED_QUALITY = "QUARANTINED_FAILED_QUALITY"
    QUARANTINED_POSSIBLE_WRONG_PATIENT = "QUARANTINED_POSSIBLE_WRONG_PATIENT"
    QUARANTINED_UNGROUNDED_OUTPUT = "QUARANTINED_UNGROUNDED_OUTPUT"


def _check_confidence(val: float, name: str = "confidence") -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f"{name} must be a finite float")
    f = float(val)
    if f < 0.0 or f > 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {f}")
    return round(f, 4)


@dataclass(frozen=True)
class EvidenceAnchor:
    page_index: int
    raw_text_span: str
    evidence_status: EvidenceStatus = EvidenceStatus.GROUNDED
    bbox_normalized: Optional[Tuple[float, float, float, float]] = None
    bbox_original_px: Optional[Tuple[int, int, int, int]] = None
    bbox_preprocessed_px: Optional[Tuple[int, int, int, int]] = None
    crop_sha256: Optional[str] = None
    image_dimensions_original: Optional[Tuple[int, int]] = None

    def __post_init__(self) -> None:
        if type(self.page_index) is not int or self.page_index < 0:
            raise ValueError("page_index must be a non-negative integer")
        if not isinstance(self.raw_text_span, str) or len(self.raw_text_span) > _MAX_TEXT:
            raise ValueError("Invalid raw_text_span")
        if self.evidence_status == EvidenceStatus.GROUNDED:
            if self.bbox_normalized is None or self.bbox_original_px is None:
                raise ValueError("GROUNDED anchor requires valid bbox_normalized and bbox_original_px")
            validate_bbox_norm(self.bbox_normalized)
            if self.image_dimensions_original is not None:
                validate_bbox_px(self.bbox_original_px, self.image_dimensions_original)
            else:
                x1, y1, x2, y2 = self.bbox_original_px
                if any(type(v) is not int for v in (x1, y1, x2, y2)) or x1 < 0 or y1 < 0 or x2 <= x1 or y2 <= y1:
                    raise ValueError(f"Invalid bbox_original_px: {self.bbox_original_px}")
        else:
            # Explicit insufficient evidence must never fabricate a whole-page grounded box
            if self.bbox_normalized is not None or self.bbox_original_px is not None:
                raise ValueError("INSUFFICIENT_EVIDENCE anchor must leave bbox fields as None")


@dataclass(frozen=True)
class AbbreviationResolution:
    token: str
    ambiguous: bool
    candidates: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ClinicalSection:
    section_name: str
    verbatim_text: str
    evidence_anchors: List[EvidenceAnchor] = field(default_factory=list)


@dataclass(frozen=True)
class ClinicalEntity:
    entity_id: str
    category: EntityCategory
    verbatim_text: str
    confidence: float
    evidence_anchors: List[EvidenceAnchor]
    normalized_term: Optional[str] = None
    assertion_status: AssertionStatus = AssertionStatus.PRESENT
    negation_cue: Optional[str] = None
    uncertainty_cue: Optional[str] = None
    date_as_written: Optional[str] = None
    abbreviations: List[AbbreviationResolution] = field(default_factory=list)
    requires_review: bool = True
    verification_status: str = "UNVERIFIED"

    def __post_init__(self) -> None:
        _check_confidence(self.confidence)
        if not self.evidence_anchors:
            raise ValueError("ClinicalEntity requires at least one EvidenceAnchor")
        if self.verification_status != "UNVERIFIED":
            raise ValueError("Extracted entities must remain UNVERIFIED")
        if self.requires_review is not True:
            raise ValueError("Extracted entities must require clinician review")


@dataclass(frozen=True)
class MedicationEntry:
    med_id: str
    drug_name_verbatim: str
    confidence: float
    evidence_anchors: List[EvidenceAnchor]
    event_type: MedicationEventType = MedicationEventType.UNKNOWN
    order_status: OrderStatus = OrderStatus.UNCERTAIN
    dose_value: Optional[str] = None
    dose_unit: Optional[str] = None
    route: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    event_date_as_written: Optional[str] = None
    timing_schedule: Dict[str, Any] = field(default_factory=dict)
    administration_evidenced: bool = False
    discharge_instruction_evidenced: bool = False
    high_alert_flag: bool = False
    safety_notes: List[str] = field(default_factory=list)
    requires_review: bool = True
    verification_status: str = "UNVERIFIED"

    def __post_init__(self) -> None:
        _check_confidence(self.confidence)
        if not self.evidence_anchors:
            raise ValueError("MedicationEntry requires at least one EvidenceAnchor")
        if self.verification_status != "UNVERIFIED":
            raise ValueError("Extracted medications must remain UNVERIFIED")
        if self.event_type == MedicationEventType.ADMINISTRATION and not self.administration_evidenced:
            raise ValueError("Cannot mark ADMINISTRATION without explicit administration evidence")
        if self.event_type == MedicationEventType.DISCHARGE_INSTRUCTION and not self.discharge_instruction_evidenced:
            raise ValueError("Cannot mark DISCHARGE_INSTRUCTION without explicit discharge evidence")


@dataclass(frozen=True)
class TableCell:
    col_index: int
    text: str
    header: Optional[str] = None
    numeric_value: Optional[float] = None
    numeric_verbatim: Optional[str] = None
    unit: Optional[str] = None
    reference_range: Optional[str] = None
    date_as_written: Optional[str] = None
    abnormal_flag: Optional[str] = None
    bbox_normalized: Optional[Tuple[float, float, float, float]] = None
    evidence_status: EvidenceStatus = EvidenceStatus.GROUNDED

    def __post_init__(self) -> None:
        if type(self.col_index) is not int or self.col_index < 0:
            raise ValueError("col_index must be >= 0")
        if self.numeric_value is not None:
            if isinstance(self.numeric_value, bool) or not isinstance(self.numeric_value, (int, float)) or not math.isfinite(float(self.numeric_value)):
                raise ValueError("numeric_value must be finite")
        if self.abnormal_flag is not None and self.abnormal_flag not in {"HIGH", "LOW", "CRITICAL", "NORMAL"}:
            raise ValueError(f"Invalid abnormal_flag: {self.abnormal_flag}")
        if self.evidence_status == EvidenceStatus.GROUNDED:
            if self.bbox_normalized is None:
                raise ValueError("GROUNDED TableCell requires valid bbox_normalized")
            validate_bbox_norm(self.bbox_normalized)


@dataclass(frozen=True)
class TableRow:
    row_index: int
    cells: List[TableCell] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedTable:
    table_id: str
    table_type: str
    headers: List[str]
    rows: List[TableRow]
    evidence_anchors: List[EvidenceAnchor]

    def __post_init__(self) -> None:
        if self.table_type not in {"investigation_lab", "medication_grid", "vitals_chart", "generic_clinical"}:
            raise ValueError(f"Invalid table_type: {self.table_type}")
        if not self.evidence_anchors:
            raise ValueError("ExtractedTable requires at least one EvidenceAnchor")


@dataclass(frozen=True)
class QuarantinedItem:
    item_kind: str
    item_id: str
    reason: str
    raw_excerpt: str
    missing_or_unsupported_fields: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProcessingMetadata:
    backend_name: str
    model_id: str
    passes_executed: List[str]
    latency_ms: float
    image_dimensions_original: Tuple[int, int]
    image_dimensions_preprocessed: Tuple[int, int]
    exif_orientation: int = 1
    engine_version: str = ENGINE_VERSION


@dataclass(frozen=True)
class SafetyGovernance:
    auto_approved: bool = False
    review_status: str = "PENDING_CLINICIAN_REVIEW"
    clinician_verification_required: bool = True
    final_export_allowed: bool = False
    identity_status: str = "UNVERIFIED"
    quarantine_status: QuarantineStatus = QuarantineStatus.NONE
    phi_detected: bool = False
    phi_flags: List[str] = field(default_factory=list)
    safety_warnings: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.auto_approved is not False:
            raise ValueError("Safety violation: auto_approved must always be False")
        if self.final_export_allowed is not False:
            raise ValueError("Safety violation: final_export_allowed must always be False in BUILD stage")
        if self.clinician_verification_required is not True:
            raise ValueError("Safety violation: clinician_verification_required must always be True")
        if self.review_status != "PENDING_CLINICIAN_REVIEW":
            raise ValueError("Safety violation: review_status must be PENDING_CLINICIAN_REVIEW")
        if self.identity_status not in {"UNVERIFIED", "QUARANTINED_POSSIBLE_WRONG_PATIENT"}:
            raise ValueError("Extracted identity status must be UNVERIFIED or QUARANTINED_POSSIBLE_WRONG_PATIENT")


@dataclass(frozen=True)
class DeduplicationInfo:
    institution_id: str
    encounter_id: str
    perceptual_hash: str
    status: DuplicateStatus = DuplicateStatus.UNIQUE
    similarity_score: float = 0.0
    matched_document_id: Optional[str] = None


@dataclass(frozen=True)
class QualityAssessmentInfo:
    overall_score: float
    blur_score: float
    skew_angle_deg: float
    contrast_score: float
    passes_quality_gate: bool
    requires_recapture_or_review: bool
    warnings: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class AuditReport:
    grounding_rate: float
    ungrounded_claims_removed: int
    quarantined_item_count: int
    negation_preserved: bool
    uncertainty_preserved: bool
    hallucination_flags: List[str] = field(default_factory=list)
    audit_passed: bool = False


@dataclass(frozen=True)
class ClinicalExtractionDocument:
    institution_id: str
    encounter_id: str
    document_id: str
    source_sha256: str
    document_type: DocumentType
    document_type_confidence: float
    processing_metadata: ProcessingMetadata
    safety_governance: SafetyGovernance
    deduplication: DeduplicationInfo
    quality_assessment: QualityAssessmentInfo
    audit_report: AuditReport
    schema_version: str = SCHEMA_VERSION
    extracted_identity_hints: Dict[str, str] = field(default_factory=dict)
    clinical_sections: List[ClinicalSection] = field(default_factory=list)
    entities: List[ClinicalEntity] = field(default_factory=list)
    medications: List[MedicationEntry] = field(default_factory=list)
    tables: List[ExtractedTable] = field(default_factory=list)
    quarantined_items: List[QuarantinedItem] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.institution_id.strip() or not self.encounter_id.strip() or not self.document_id.strip():
            raise ValueError("institution_id, encounter_id, and document_id are required")
        if not _SHA256_RE.match(self.source_sha256):
            raise ValueError("source_sha256 must be a 64-character lowercase hex digest")
        _check_confidence(self.document_type_confidence, "document_type_confidence")

    def to_json_dict(self) -> Dict[str, Any]:
        def _convert(obj: Any) -> Any:
            if isinstance(obj, Enum):
                return obj.value
            if isinstance(obj, dict):
                return {k: _convert(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [_convert(v) for v in obj]
            return obj

        return _convert(asdict(self))


_TOP_ALLOWED_KEYS = frozenset({
    "schema_version", "institution_id", "encounter_id", "document_id", "source_sha256",
    "document_type", "document_type_confidence", "processing_metadata", "safety_governance",
    "deduplication", "quality_assessment", "audit_report", "extracted_identity_hints",
    "clinical_sections", "entities", "medications", "tables", "quarantined_items",
})


def validate_multimodal_document(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Strictly validate serialized multimodal payload (rejects unexpected top-level keys & unsafe flags)."""
    if not isinstance(payload, dict):
        raise ValueError("Multimodal extraction payload must be a dict")
    unexpected = set(payload.keys()) - _TOP_ALLOWED_KEYS
    if unexpected:
        raise ValueError(f"Unexpected properties in multimodal document: {sorted(unexpected)}")
    missing = _TOP_ALLOWED_KEYS - set(payload.keys())
    if missing:
        raise ValueError(f"Missing required properties in multimodal document: {sorted(missing)}")
    if not isinstance(payload["source_sha256"], str) or not _SHA256_RE.match(payload["source_sha256"]):
        raise ValueError("Invalid source_sha256")
    gov = payload["safety_governance"]
    if not isinstance(gov, dict):
        raise ValueError("Invalid safety_governance")
    if gov.get("auto_approved") is not False or gov.get("final_export_allowed") is not False:
        raise ValueError("Safety violation: clinical auto-approval or export enabled")
    if gov.get("clinician_verification_required") is not True:
        raise ValueError("Safety violation: clinician_verification_required must be True")
    if gov.get("review_status") != "PENDING_CLINICIAN_REVIEW":
        raise ValueError("Safety violation: invalid review_status")
    # Ensure strict JSON serializability without NaN/Infinity
    json.dumps(payload, allow_nan=False)
    return payload


def validate_extraction_v1_payload(payload: Any) -> Dict[str, Any]:
    """Validate payload strictly against contracts/extraction-v1.schema.json."""
    if not isinstance(payload, dict):
        raise ValueError("extraction-v1 payload must be an object")
    if set(payload.keys()) != {"source_sha256", "encounter_id", "candidates"}:
        raise ValueError("extraction-v1 payload must have exact keys: source_sha256, encounter_id, candidates")
    if not isinstance(payload["source_sha256"], str) or not _SHA256_RE.match(payload["source_sha256"]):
        raise ValueError("Invalid source_sha256 in extraction-v1 payload")
    if not isinstance(payload["encounter_id"], str) or not payload["encounter_id"].strip():
        raise ValueError("Invalid encounter_id in extraction-v1 payload")
    cands = payload["candidates"]
    if not isinstance(cands, list) or len(cands) > _MAX_CANDIDATES:
        raise ValueError("Invalid candidates list in extraction-v1 payload")
    req_keys = {"field", "transcription", "region", "date_as_written", "status"}
    for idx, row in enumerate(cands):
        if not isinstance(row, dict) or set(row.keys()) != req_keys:
            raise ValueError(f"Candidate {idx} does not match extraction-v1 keys")
        if not isinstance(row["field"], str) or not row["field"].strip() or len(row["field"]) > _MAX_TEXT:
            raise ValueError(f"Candidate {idx} invalid field")
        if not isinstance(row["transcription"], str) or len(row["transcription"]) > _MAX_TEXT:
            raise ValueError(f"Candidate {idx} invalid transcription")
        for nk in ("region", "date_as_written"):
            if row[nk] is not None and (not isinstance(row[nk], str) or len(row[nk]) > _MAX_TEXT):
                raise ValueError(f"Candidate {idx} invalid {nk}")
        if row["status"] != "UNVERIFIED":
            raise ValueError(f"Candidate {idx} must have status UNVERIFIED")
    return payload


def _anchor_to_region_str(anchor: EvidenceAnchor) -> Optional[str]:
    if anchor.evidence_status != EvidenceStatus.GROUNDED or anchor.bbox_normalized is None:
        return None
    x1, y1, x2, y2 = anchor.bbox_normalized
    return f"page:{anchor.page_index};bbox_norm:{x1:.4f},{y1:.4f},{x2:.4f},{y2:.4f}"


def to_extraction_v1(doc: ClinicalExtractionDocument) -> Dict[str, Any]:
    """Convert a ClinicalExtractionDocument to a strict contracts/extraction-v1.schema.json payload.

    Quarantined documents (failed quality or wrong patient) emit ZERO candidates so
    quarantined data cannot silently bypass human review into the clinical ledger.
    """
    if doc.safety_governance.quarantine_status in {
        QuarantineStatus.QUARANTINED_FAILED_QUALITY,
        QuarantineStatus.QUARANTINED_POSSIBLE_WRONG_PATIENT,
    }:
        return validate_extraction_v1_payload({
            "source_sha256": doc.source_sha256,
            "encounter_id": doc.encounter_id,
            "candidates": [],
        })

    candidates: List[Dict[str, Any]] = []
    for ent in doc.entities:
        candidates.append({
            "field": f"entity.{ent.category.value}",
            "transcription": ent.verbatim_text,
            "region": _anchor_to_region_str(ent.evidence_anchors[0]),
            "date_as_written": ent.date_as_written,
            "status": "UNVERIFIED",
        })
    for med in doc.medications:
        parts = [med.drug_name_verbatim]
        if med.dose_value:
            parts.append(f"{med.dose_value} {med.dose_unit or ''}".strip())
        if med.route:
            parts.append(med.route)
        if med.frequency:
            parts.append(med.frequency)
        parts.append(f"[{med.event_type.value}]")
        candidates.append({
            "field": f"medication.{med.med_id}",
            "transcription": " ".join(parts),
            "region": _anchor_to_region_str(med.evidence_anchors[0]),
            "date_as_written": med.event_date_as_written,
            "status": "UNVERIFIED",
        })
    for tbl in doc.tables:
        if tbl.table_type == "investigation_lab":
            for row in tbl.rows:
                row_label = row.cells[0].text if row.cells else f"row_{row.row_index}"
                for cell in row.cells:
                    if cell.numeric_verbatim is not None:
                        region = (
                            f"page:0;bbox_norm:{cell.bbox_normalized[0]:.4f},{cell.bbox_normalized[1]:.4f},"
                            f"{cell.bbox_normalized[2]:.4f},{cell.bbox_normalized[3]:.4f}"
                            if cell.bbox_normalized is not None
                            else None
                        )
                        val_str = f"{cell.numeric_verbatim} {cell.unit}".strip() if cell.unit else cell.numeric_verbatim
                        candidates.append({
                            "field": f"lab.{re.sub(r'[^a-z0-9]+', '_', row_label.lower()).strip('_') or 'value'}",
                            "transcription": val_str,
                            "region": region,
                            "date_as_written": cell.date_as_written,
                            "status": "UNVERIFIED",
                        })

    return validate_extraction_v1_payload({
        "source_sha256": doc.source_sha256,
        "encounter_id": doc.encounter_id,
        "candidates": candidates[:_MAX_CANDIDATES],
    })
