"""Phase A1 integration adapter connecting dsa.multimodal to Lumina Clinical integration layer.

Owner: Antigravity (feature/antigravity-integration)
Works standalone (before feature/neon-multimodal-intelligence merges) AND directly with
dsa.multimodal.LuminaMultimodalPipeline once merged.

Safety invariants:
- Refuses any document with auto_approved=True or final_export_allowed=True.
- Propagates QUARANTINED_FAILED_QUALITY and QUARANTINED_POSSIBLE_WRONG_PATIENT with ZERO
  candidates emitted to contracts/extraction-v1.schema.json.
- Enforces strict separation between engineering fixture_cqi and Lumina 9-dimension clinical LCQI.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Callable, Dict, List, Optional

from integration.contract_bridge import validate_extraction_v1

BLOCKING_QUARANTINE_STATUSES = frozenset({
    "QUARANTINED_FAILED_QUALITY",
    "QUARANTINED_POSSIBLE_WRONG_PATIENT",
})


def _to_plain_dict(doc: Any) -> Dict[str, Any]:
    if isinstance(doc, dict):
        return doc
    if hasattr(doc, "to_json_dict") and callable(doc.to_json_dict):
        return doc.to_json_dict()
    raise TypeError("Expected multimodal extraction document dict or object with to_json_dict()")


def _format_anchor_region(anchors: List[Dict[str, Any]]) -> Optional[str]:
    if not anchors:
        return None
    first = anchors[0]
    if first.get("evidence_status") != "GROUNDED":
        return None
    bbox = first.get("bbox_normalized")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    page_idx = int(first.get("page_index", 0))
    return f"page:{page_idx};bbox_norm:{float(bbox[0]):.4f},{float(bbox[1]):.4f},{float(bbox[2]):.4f},{float(bbox[3]):.4f}"


def adapt_multimodal_document_to_extraction_v1(doc: Any) -> Dict[str, Any]:
    """Convert a hardened multimodal extraction document into a strict extraction-v1 envelope.

    Returns a dictionary containing:
    - extraction_v1: validated contracts/extraction-v1.schema.json payload (all UNVERIFIED)
    - quarantine_status: NONE or QUARANTINED_*
    - quarantined_item_count: count of quarantined claims/cells
    - quality_passed: bool
    - final_export_allowed: False (always)
    """
    data = _to_plain_dict(doc)
    gov = data.get("safety_governance")
    if not isinstance(gov, dict):
        raise ValueError("Missing safety_governance in multimodal document")
    if gov.get("auto_approved") is not False:
        raise ValueError("Safety violation: multimodal document attempted auto_approved=True")
    if gov.get("final_export_allowed") is not False:
        raise ValueError("Safety violation: multimodal document attempted final_export_allowed=True")
    if gov.get("clinician_verification_required") is not True:
        raise ValueError("Safety violation: clinician_verification_required must be True")

    source_sha256 = data.get("source_sha256")
    encounter_id = data.get("encounter_id")
    quarantine_status = str(gov.get("quarantine_status", "NONE"))
    quality_info = data.get("quality_assessment", {})
    quality_passed = bool(quality_info.get("passes_quality_gate", False))

    candidates: List[Dict[str, Any]] = []
    if quarantine_status not in BLOCKING_QUARANTINE_STATUSES:
        for ent in data.get("entities", []):
            if ent.get("verification_status", "UNVERIFIED") != "UNVERIFIED":
                raise ValueError("Safety violation: extracted entity is not UNVERIFIED")
            candidates.append({
                "field": f"entity.{ent.get('category', 'other')}",
                "transcription": str(ent.get("verbatim_text", "")),
                "region": _format_anchor_region(ent.get("evidence_anchors", [])),
                "date_as_written": ent.get("date_as_written"),
                "status": "UNVERIFIED",
            })

        for med in data.get("medications", []):
            if med.get("verification_status", "UNVERIFIED") != "UNVERIFIED":
                raise ValueError("Safety violation: extracted medication is not UNVERIFIED")
            parts = [str(med.get("drug_name_verbatim", "")).strip()]
            if med.get("dose_value"):
                parts.append(f"{med['dose_value']} {med.get('dose_unit') or ''}".strip())
            if med.get("route"):
                parts.append(str(med["route"]))
            if med.get("frequency"):
                parts.append(str(med["frequency"]))
            parts.append(f"[{med.get('event_type', 'UNKNOWN')}]")
            candidates.append({
                "field": f"medication.{med.get('med_id', 'item')}",
                "transcription": " ".join(p for p in parts if p),
                "region": _format_anchor_region(med.get("evidence_anchors", [])),
                "date_as_written": med.get("event_date_as_written"),
                "status": "UNVERIFIED",
            })

        for tbl in data.get("tables", []):
            if tbl.get("table_type") != "investigation_lab":
                continue
            for row in tbl.get("rows", []):
                cells = row.get("cells", [])
                row_label = str(cells[0].get("text", "value")) if cells else "value"
                slug = re.sub(r"[^a-z0-9]+", "_", row_label.lower()).strip("_") or "value"
                for cell in cells:
                    nv = cell.get("numeric_verbatim")
                    if nv is None:
                        continue
                    bbox = cell.get("bbox_normalized")
                    region = (
                        f"page:0;bbox_norm:{float(bbox[0]):.4f},{float(bbox[1]):.4f},{float(bbox[2]):.4f},{float(bbox[3]):.4f}"
                        if isinstance(bbox, (list, tuple)) and len(bbox) == 4
                        else None
                    )
                    unit = cell.get("unit")
                    val_str = f"{nv} {unit}".strip() if unit else str(nv)
                    candidates.append({
                        "field": f"lab.{slug}",
                        "transcription": val_str,
                        "region": region,
                        "date_as_written": cell.get("date_as_written"),
                        "status": "UNVERIFIED",
                    })

    extraction_v1 = validate_extraction_v1({
        "source_sha256": source_sha256,
        "encounter_id": encounter_id,
        "candidates": candidates,
    })
    return {
        "document_type": str(data.get("document_type", "unknown")),
        "institution_id": data.get("institution_id"),
        "encounter_id": encounter_id,
        "quarantine_status": quarantine_status,
        "quarantined_item_count": len(data.get("quarantined_items", [])),
        "quality_passed": quality_passed,
        "safety_warnings": list(gov.get("safety_warnings", [])),
        "extraction_v1": extraction_v1,
        "candidates": extraction_v1["candidates"],
        "final_export_allowed": False,
    }


def build_local_multimodal_extractor(
    pipeline: Any,
    *,
    institution_id: str,
    encounter_id: str,
    expected_identity_id: Optional[str] = None,
) -> Callable[[bytes], Dict[str, Any]]:
    """Build an extractor callable for integration.local_server.LuminaLocalApp backed by dsa.multimodal."""
    if not hasattr(pipeline, "process_document"):
        raise TypeError("pipeline must expose process_document(...)")

    def _extract(raw_bytes: bytes) -> Dict[str, Any]:
        digest = hashlib.sha256(raw_bytes).hexdigest()
        doc = pipeline.process_document(
            raw_bytes,
            institution_id=institution_id,
            encounter_id=encounter_id,
            document_id=f"page-{digest[:12]}",
            expected_identity_id=expected_identity_id,
        )
        adapted = adapt_multimodal_document_to_extraction_v1(doc)
        if adapted["quarantine_status"] in BLOCKING_QUARANTINE_STATUSES:
            raise ValueError(f"Document quarantined by multimodal safety gate: {adapted['quarantine_status']}")
        return adapted

    return _extract


def separate_fixture_cqi_from_lcqi(
    fixture_summary: Dict[str, Any],
    lcqi_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Enforce strict separation between Gemini's engineering fixture CQI and Lumina's 9-dimension LCQI.

    Raises ValueError if a fixture CQI summary attempts to claim LCQI measurement or clinical release.
    """
    if not isinstance(fixture_summary, dict):
        raise ValueError("fixture_summary must be a dict")
    if fixture_summary.get("clinical_release_allowed") is not False:
        raise ValueError("Safety violation: fixture benchmark cannot authorize clinical release")
    if fixture_summary.get("lcqi_measured") is True:
        raise ValueError("Safety violation: fixture CQI must never claim lcqi_measured=True")
    if "mean_fixture_cqi" not in fixture_summary or "dataset_sha256" not in fixture_summary:
        raise ValueError("fixture_summary must contain mean_fixture_cqi and dataset_sha256")

    lcqi_measured = False
    lcqi_value: Optional[float] = None
    lcqi_target_met = False
    if lcqi_report is not None:
        if lcqi_report.get("clinical_release_allowed") is not False:
            raise ValueError("Safety violation: LCQI gate cannot authorize clinical release in BUILD stage")
        lcqi_measured = True
        lcqi_value = float(lcqi_report["lcqi"])
        lcqi_target_met = bool(lcqi_report.get("engineering_target_met", False))

    return {
        "engineering_fixture_cqi": {
            "mean_fixture_cqi": float(fixture_summary["mean_fixture_cqi"]),
            "dataset_sha256": str(fixture_summary["dataset_sha256"]),
            "backend_name": str(fixture_summary.get("backend_name", "unknown")),
            "model_id": str(fixture_summary.get("model_id", "unknown")),
            "is_clinical_lcqi": False,
        },
        "clinical_lcqi": {
            "measured": lcqi_measured,
            "lcqi_score": lcqi_value,
            "engineering_target_met": lcqi_target_met,
        },
        "clinical_release_allowed": False,
        "final_export_allowed": False,
    }
