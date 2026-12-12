"""Hardened four-pass offline clinical multimodal pipeline (Phase A1).

Implements Corrections #1 through #8:
- Pass 0: Safe EXIF-preserving preprocessing, context-scoped dedup, ruling-line table pre-detection,
  and strict quality-gate quarantine (refuses unreadable pages unless authorized override).
- Pass 1: Local-only VLM layout & verbatim OCR, PHI scan, unverified identity hint extraction,
  and wrong-patient quarantine check.
- Pass 2: Structured extraction with strict bounding-box inverse mapping (no silent whole-page fallback).
- Pass 3: Field-level evidence verification for entities, medications (name, dose, unit, route,
  frequency, date), and lab cells; medication event-type safety; negation/uncertainty restoration;
  quarantine of unsupported facts; strict schema validation.
- Interrupted processing safety: rolls back uncommitted dedup state on exception.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Union

from PIL import Image

from dsa.multimodal.backends import LocalExtractionBackend, RawPass1Layout, RawPass2Extraction
from dsa.multimodal.clinical_semantics import (
    analyze_assertion,
    detect_abbreviations,
    extract_identity_hints,
    scan_for_phi,
    verify_entity_grounded,
    verify_medication_fields_grounded,
)
from dsa.multimodal.deduplication import DocumentDeduplicator, compute_image_sha256, compute_sha256_bytes
from dsa.multimodal.evidence import compute_crop_sha256
from dsa.multimodal.medication_extractor import parse_medication_line
from dsa.multimodal.preprocessing import ClinicalImagePreprocessor, PreprocessingConfig
from dsa.multimodal.schema import (
    AssertionStatus,
    AuditReport,
    ClinicalEntity,
    ClinicalExtractionDocument,
    ClinicalSection,
    DocumentType,
    EntityCategory,
    EvidenceAnchor,
    EvidenceStatus,
    ExtractedTable,
    MedicationEntry,
    ProcessingMetadata,
    QualityAssessmentInfo,
    QuarantinedItem,
    QuarantineStatus,
    SafetyGovernance,
    to_extraction_v1,
    validate_multimodal_document,
)
from dsa.multimodal.table_extractor import ClinicalTableDetector, build_extracted_table


@dataclass(frozen=True)
class PipelineConfig:
    preprocessing: PreprocessingConfig = PreprocessingConfig()
    strict_schema_validation: bool = True
    quarantine_failed_quality: bool = True


class LuminaMultimodalPipeline:
    """Hardened offline-only 4-pass clinical multimodal extraction orchestrator."""

    def __init__(
        self,
        backend: LocalExtractionBackend,
        deduplicator: Optional[DocumentDeduplicator] = None,
        config: Optional[PipelineConfig] = None,
    ) -> None:
        self.backend = backend
        self.deduplicator = deduplicator or DocumentDeduplicator()
        self.config = config or PipelineConfig()
        self.preprocessor = ClinicalImagePreprocessor(self.config.preprocessing)
        self.table_detector = ClinicalTableDetector()

    def process_document(
        self,
        source: Union[str, Path, bytes, Image.Image],
        *,
        institution_id: str,
        encounter_id: str,
        document_id: str,
        expected_identity_id: Optional[str] = None,
        allow_authorized_quality_override: bool = False,
        authorized_override_by: Optional[str] = None,
    ) -> ClinicalExtractionDocument:
        if not isinstance(institution_id, str) or not institution_id.strip():
            raise ValueError("Authorized institution_id is required")
        if not isinstance(encounter_id, str) or not encounter_id.strip():
            raise ValueError("Authorized encounter_id is required")
        if not isinstance(document_id, str) or not document_id.strip():
            raise ValueError("document_id is required")
        if allow_authorized_quality_override and not (authorized_override_by and authorized_override_by.strip()):
            raise ValueError("Authorized quality override requires a named authorized_override_by clinician")

        t0 = time.perf_counter()
        passes_executed: List[str] = []

        raw_bytes: Optional[bytes] = None
        if isinstance(source, bytes):
            raw_bytes = source
        elif isinstance(source, (str, Path)):
            raw_bytes = Path(source).read_bytes()

        # Pass 0: Safe preprocessing, EXIF-tracked inverse geometry, quality gate, scoped dedup
        pre = self.preprocessor.process(source)
        source_sha = compute_sha256_bytes(raw_bytes) if raw_bytes is not None else compute_image_sha256(pre.original_raw_rgb)
        dedup_info = self.deduplicator.check_and_register(
            institution_id=institution_id,
            encounter_id=encounter_id,
            document_id=document_id,
            image=pre.original_oriented_rgb,
            raw_bytes=raw_bytes,
            register=True,
        )
        passes_executed.append("pass0_intake_preprocess_scoped_dedup")

        orig_w, orig_h = pre.original_raw_rgb.size
        pre_w, pre_h = pre.enhanced_rgb.size

        # Correction #7: Quarantine documents failing quality gate unless authorized override provided
        if self.config.quarantine_failed_quality and not pre.quality.passes_quality_gate and not allow_authorized_quality_override:
            doc = ClinicalExtractionDocument(
                institution_id=institution_id.strip(),
                encounter_id=encounter_id.strip(),
                document_id=document_id.strip(),
                source_sha256=source_sha,
                document_type=DocumentType.MIXED_OR_UNKNOWN,
                document_type_confidence=0.0,
                processing_metadata=ProcessingMetadata(
                    backend_name=self.backend.backend_name,
                    model_id=self.backend.model_id,
                    passes_executed=passes_executed,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    image_dimensions_original=(orig_w, orig_h),
                    image_dimensions_preprocessed=(pre_w, pre_h),
                    exif_orientation=pre.transform_chain.exif_orientation,
                ),
                safety_governance=SafetyGovernance(
                    auto_approved=False,
                    review_status="PENDING_CLINICIAN_REVIEW",
                    clinician_verification_required=True,
                    final_export_allowed=False,
                    identity_status="UNVERIFIED",
                    quarantine_status=QuarantineStatus.QUARANTINED_FAILED_QUALITY,
                    phi_detected=False,
                    phi_flags=[],
                    safety_warnings=list(pre.quality.warnings)
                    + ["DOCUMENT_QUARANTINED_FAILED_QUALITY: Recapture or authorized clinician review required."],
                ),
                deduplication=dedup_info,
                quality_assessment=QualityAssessmentInfo(
                    overall_score=pre.quality.overall_score,
                    blur_score=pre.quality.blur_score,
                    skew_angle_deg=pre.quality.skew_angle_deg,
                    contrast_score=pre.quality.contrast_score,
                    passes_quality_gate=False,
                    requires_recapture_or_review=True,
                    warnings=list(pre.quality.warnings),
                ),
                audit_report=AuditReport(
                    grounding_rate=0.0,
                    ungrounded_claims_removed=0,
                    quarantined_item_count=1,
                    negation_preserved=True,
                    uncertainty_preserved=True,
                    hallucination_flags=["QUARANTINED_FAILED_QUALITY"],
                    audit_passed=False,
                ),
                quarantined_items=[
                    QuarantinedItem(
                        item_kind="document",
                        item_id=document_id,
                        reason="FAILED_IMAGE_QUALITY_GATE",
                        raw_excerpt="; ".join(pre.quality.warnings),
                        missing_or_unsupported_fields=["image_quality"],
                    )
                ],
            )
            if self.config.strict_schema_validation:
                validate_multimodal_document(doc.to_json_dict())
                to_extraction_v1(doc)
            return doc

        detected_grids = self.table_detector.detect_grids(pre.binary_for_layout)

        # Transactional boundary: roll back deduplicator registration if Pass 1 / Pass 2 is interrupted
        try:
            pass1: RawPass1Layout = self.backend.run_pass1_layout(pre.enhanced_rgb, document_id)
            passes_executed.append("pass1_layout_and_verbatim_ocr")
            full_ocr_text = "\n".join(str(line.get("text", "")) for line in pass1.ocr_lines)
            self.deduplicator.update_text_fingerprint(
                institution_id=institution_id,
                encounter_id=encounter_id,
                document_id=document_id,
                extracted_text=full_ocr_text,
            )
            pass2: RawPass2Extraction = self.backend.run_pass2_extract(pre.enhanced_rgb, pass1, document_id)
            passes_executed.append("pass2_structured_extraction")
        except BaseException:
            self.deduplicator.unregister(
                institution_id=institution_id,
                encounter_id=encounter_id,
                document_id=document_id,
            )
            raise

        phi_flags = scan_for_phi(full_ocr_text)
        identity_hints = extract_identity_hints(full_ocr_text)
        safety_warnings: List[str] = list(pre.quality.warnings)
        if allow_authorized_quality_override and not pre.quality.passes_quality_gate:
            safety_warnings.append(f"QUALITY_GATE_OVERRIDDEN_BY_AUTHORIZED_REVIEWER:{authorized_override_by}")
        if phi_flags:
            safety_warnings.append("Potential identifiable patient data (PHI) detected; verify de-identification.")

        try:
            doc_type_enum = DocumentType(pass1.document_type)
        except ValueError:
            doc_type_enum = DocumentType.MIXED_OR_UNKNOWN

        # Correction #3: Check extracted unverified identity hints for possible wrong-patient document
        wrong_patient_reason: Optional[str] = None
        if expected_identity_id is not None and identity_hints:
            norm_expected = expected_identity_id.strip().lower()
            for hint_key, hint_val in identity_hints.items():
                if hint_val.strip().lower() != norm_expected:
                    wrong_patient_reason = (
                        f"Extracted unverified {hint_key}={hint_val!r} conflicts with expected identity {expected_identity_id!r}"
                    )
                    break

        if wrong_patient_reason is not None:
            safety_warnings.append(f"QUARANTINED_POSSIBLE_WRONG_PATIENT: {wrong_patient_reason}")
            doc = ClinicalExtractionDocument(
                institution_id=institution_id.strip(),
                encounter_id=encounter_id.strip(),
                document_id=document_id.strip(),
                source_sha256=source_sha,
                document_type=doc_type_enum,
                document_type_confidence=round(float(pass1.document_type_confidence), 4),
                processing_metadata=ProcessingMetadata(
                    backend_name=self.backend.backend_name,
                    model_id=self.backend.model_id,
                    passes_executed=passes_executed + ["pass3_identity_quarantine"],
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    image_dimensions_original=(orig_w, orig_h),
                    image_dimensions_preprocessed=(pre_w, pre_h),
                    exif_orientation=pre.transform_chain.exif_orientation,
                ),
                safety_governance=SafetyGovernance(
                    auto_approved=False,
                    review_status="PENDING_CLINICIAN_REVIEW",
                    clinician_verification_required=True,
                    final_export_allowed=False,
                    identity_status="QUARANTINED_POSSIBLE_WRONG_PATIENT",
                    quarantine_status=QuarantineStatus.QUARANTINED_POSSIBLE_WRONG_PATIENT,
                    phi_detected=bool(phi_flags),
                    phi_flags=phi_flags,
                    safety_warnings=safety_warnings,
                ),
                deduplication=dedup_info,
                quality_assessment=QualityAssessmentInfo(
                    overall_score=pre.quality.overall_score,
                    blur_score=pre.quality.blur_score,
                    skew_angle_deg=pre.quality.skew_angle_deg,
                    contrast_score=pre.quality.contrast_score,
                    passes_quality_gate=pre.quality.passes_quality_gate,
                    requires_recapture_or_review=pre.quality.requires_recapture_or_review,
                    warnings=list(pre.quality.warnings),
                ),
                extracted_identity_hints=identity_hints,
                audit_report=AuditReport(
                    grounding_rate=0.0,
                    ungrounded_claims_removed=0,
                    quarantined_item_count=1,
                    negation_preserved=True,
                    uncertainty_preserved=True,
                    hallucination_flags=["QUARANTINED_POSSIBLE_WRONG_PATIENT"],
                    audit_passed=False,
                ),
                quarantined_items=[
                    QuarantinedItem(
                        item_kind="document",
                        item_id=document_id,
                        reason="POSSIBLE_WRONG_PATIENT_IDENTITY_CONFLICT",
                        raw_excerpt=wrong_patient_reason,
                        missing_or_unsupported_fields=["identity_verification"],
                    )
                ],
            )
            if self.config.strict_schema_validation:
                validate_multimodal_document(doc.to_json_dict())
                to_extraction_v1(doc)
            return doc

        # Helper: strictly build grounded anchor or raise ValueError (NO silent whole-page substitution)
        def make_strict_anchor(bbox_preproc_norm: Any, raw_span: str) -> EvidenceAnchor:
            orig_norm, orig_px, pre_px = pre.transform_chain.map_norm_preprocessed_to_original(bbox_preproc_norm)
            return EvidenceAnchor(
                page_index=0,
                raw_text_span=raw_span,
                evidence_status=EvidenceStatus.GROUNDED,
                bbox_normalized=orig_norm,
                bbox_original_px=orig_px,
                bbox_preprocessed_px=pre_px,
                crop_sha256=compute_crop_sha256(pre.original_raw_rgb, orig_px),
                image_dimensions_original=(orig_w, orig_h),
            )

        # Sections: if bbox missing/invalid, mark INSUFFICIENT_EVIDENCE explicitly instead of whole-page box
        sections_out: List[ClinicalSection] = []
        for sec in pass2.clinical_sections:
            sec_text = str(sec.get("verbatim_text", "")).strip()
            sec_name = str(sec.get("section_name", "unspecified"))
            try:
                anchor = make_strict_anchor(sec.get("bbox_preproc_norm"), sec_text)
            except ValueError:
                anchor = EvidenceAnchor(
                    page_index=0,
                    raw_text_span=sec_text,
                    evidence_status=EvidenceStatus.INSUFFICIENT_EVIDENCE,
                )
                safety_warnings.append(f"INSUFFICIENT_SECTION_EVIDENCE:{sec_name}")
            sections_out.append(
                ClinicalSection(section_name=sec_name, verbatim_text=sec_text, evidence_anchors=[anchor])
            )

        # Pass 3: Field-level grounding, bbox verification, negation/uncertainty audit & quarantine
        passes_executed.append("pass3_field_level_verification_and_quarantine")
        hallucination_flags: List[str] = []
        quarantined_items: List[QuarantinedItem] = []
        ungrounded_removed = total_candidate_claims = grounded_claims = 0
        negation_preserved = uncertainty_preserved = True

        entities_out: List[ClinicalEntity] = []
        for idx, raw_ent in enumerate(pass2.entities):
            total_candidate_claims += 1
            ent_id = str(raw_ent.get("entity_id") or f"ent_{idx:03d}")
            verbatim = str(raw_ent.get("verbatim_text", "")).strip()
            raw_span = str(raw_ent.get("raw_text_span") or verbatim).strip()
            date_written = raw_ent.get("date_as_written")

            try:
                anchor = make_strict_anchor(raw_ent.get("bbox_preproc_norm"), raw_span)
            except ValueError as exc:
                ungrounded_removed += 1
                hallucination_flags.append(f"QUARANTINED_INVALID_BBOX_ENTITY:{ent_id}")
                quarantined_items.append(
                    QuarantinedItem("entity", ent_id, f"INVALID_BBOX:{exc}", verbatim, ["bbox_preproc_norm"])
                )
                continue

            grounded, bad_fields = verify_entity_grounded(
                verbatim_text=verbatim,
                raw_text_span=raw_span,
                evidence_corpus=full_ocr_text,
                date_as_written=date_written,
            )
            if not grounded:
                ungrounded_removed += 1
                hallucination_flags.append(f"QUARANTINED_UNGROUNDED_ENTITY:{ent_id}:'{verbatim}'")
                quarantined_items.append(
                    QuarantinedItem("entity", ent_id, "UNGROUNDED_ENTITY_FIELDS", verbatim, bad_fields)
                )
                continue

            grounded_claims += 1
            try:
                proposed_status = AssertionStatus(raw_ent.get("assertion_status", AssertionStatus.PRESENT.value))
            except ValueError:
                proposed_status = AssertionStatus.UNCERTAIN
            audited = analyze_assertion(raw_span, target_term=verbatim)
            final_status = proposed_status
            neg_cue = raw_ent.get("negation_cue") or audited.negation_cue
            unc_cue = raw_ent.get("uncertainty_cue") or audited.uncertainty_cue

            if audited.status == AssertionStatus.ABSENT and proposed_status != AssertionStatus.ABSENT:
                negation_preserved = False
                final_status = AssertionStatus.ABSENT
                safety_warnings.append(f"NEGATION_RESTORED_BY_AUDIT: '{verbatim}' restored to ABSENT.")
            elif audited.status == AssertionStatus.UNCERTAIN and proposed_status not in (
                AssertionStatus.UNCERTAIN,
                AssertionStatus.ABSENT,
            ):
                uncertainty_preserved = False
                final_status = AssertionStatus.UNCERTAIN
                safety_warnings.append(f"UNCERTAINTY_RESTORED_BY_AUDIT: '{verbatim}' restored to UNCERTAIN.")
            elif proposed_status == AssertionStatus.PRESENT and audited.status in (
                AssertionStatus.HISTORICAL,
                AssertionStatus.FAMILY_HISTORY,
                AssertionStatus.CONDITIONAL,
            ):
                final_status = audited.status

            abbrs = detect_abbreviations(raw_span)
            if any(a.ambiguous for a in abbrs):
                safety_warnings.append(f"AMBIGUOUS_ABBREVIATION_PRESERVED_VERBATIM: {[a.token for a in abbrs if a.ambiguous]}")

            try:
                category = EntityCategory(raw_ent.get("category", EntityCategory.OTHER.value))
            except ValueError:
                category = EntityCategory.OTHER

            entities_out.append(
                ClinicalEntity(
                    entity_id=ent_id,
                    category=category,
                    verbatim_text=verbatim,
                    normalized_term=raw_ent.get("normalized_term"),
                    assertion_status=final_status,
                    negation_cue=neg_cue,
                    uncertainty_cue=unc_cue,
                    date_as_written=str(date_written) if date_written is not None else None,
                    abbreviations=abbrs,
                    confidence=round(float(raw_ent.get("confidence", 0.85)), 4),
                    requires_review=True,
                    verification_status="UNVERIFIED",
                    evidence_anchors=[anchor],
                )
            )

        # Medications: verify name, dose, unit, route, frequency, and date individually!
        meds_out: List[MedicationEntry] = []
        for idx, raw_med in enumerate(pass2.medications):
            total_candidate_claims += 1
            med_id = str(raw_med.get("med_id") or f"med_{idx:03d}")
            raw_line = str(raw_med.get("raw_text_span") or raw_med.get("drug_name_verbatim") or "").strip()

            try:
                anchor = make_strict_anchor(raw_med.get("bbox_preproc_norm"), raw_line)
            except ValueError as exc:
                ungrounded_removed += 1
                hallucination_flags.append(f"QUARANTINED_INVALID_BBOX_MEDICATION:{med_id}")
                quarantined_items.append(
                    QuarantinedItem("medication", med_id, f"INVALID_BBOX:{exc}", raw_line, ["bbox_preproc_norm"])
                )
                continue

            if not raw_line:
                ungrounded_removed += 1
                hallucination_flags.append(f"QUARANTINED_EMPTY_MEDICATION:{med_id}")
                quarantined_items.append(
                    QuarantinedItem("medication", med_id, "EMPTY_MEDICATION_LINE", "", ["raw_text_span"])
                )
                continue

            med_entry = parse_medication_line(
                med_id=med_id,
                raw_line=raw_line,
                anchor=anchor,
                confidence=float(raw_med.get("confidence", 0.88)),
                timing_schedule=raw_med.get("timing_schedule"),
                explicit_fields=raw_med,
                document_type=doc_type_enum,
                section_name=str(raw_med.get("section", "")),
            )

            # Field-level medication grounding check against Pass-1 OCR corpus
            med_grounded, bad_med_fields = verify_medication_fields_grounded(
                drug_name_verbatim=med_entry.drug_name_verbatim,
                dose_value=med_entry.dose_value,
                dose_unit=med_entry.dose_unit,
                route=med_entry.route,
                frequency=med_entry.frequency,
                event_date_as_written=med_entry.event_date_as_written,
                evidence_text=full_ocr_text,
            )
            if not med_grounded:
                ungrounded_removed += 1
                hallucination_flags.append(f"QUARANTINED_UNGROUNDED_MEDICATION:{med_id}:{bad_med_fields}")
                quarantined_items.append(
                    QuarantinedItem(
                        "medication",
                        med_id,
                        "UNGROUNDED_MEDICATION_FIELDS",
                        raw_line,
                        bad_med_fields,
                    )
                )
                continue

            grounded_claims += 1
            if med_entry.high_alert_flag:
                safety_warnings.append(f"HIGH_ALERT_MEDICATION:{med_entry.drug_name_verbatim}")
            meds_out.append(med_entry)

        # Tables & Labs: strict per-cell numerical/unit/date grounding + no whole-page bbox fallback
        tables_out: List[ExtractedTable] = []
        cw, ch = pre.transform_chain.current_size
        for idx, raw_tbl in enumerate(pass2.tables):
            tbl_id = str(raw_tbl.get("table_id") or f"tbl_{idx:03d}")
            t_norm = raw_tbl.get("bbox_preproc_norm")
            t_pre_px: Optional[tuple[int, int, int, int]] = None
            if t_norm is not None:
                try:
                    _, _, t_pre_px = pre.transform_chain.map_norm_preprocessed_to_original(t_norm)
                except ValueError as exc:
                    ungrounded_removed += 1
                    hallucination_flags.append(f"QUARANTINED_INVALID_TABLE_BBOX:{tbl_id}")
                    quarantined_items.append(
                        QuarantinedItem("table", tbl_id, f"INVALID_TABLE_BBOX:{exc}", tbl_id, ["bbox_preproc_norm"])
                    )
                    continue
            elif idx < len(detected_grids):
                t_pre_px = detected_grids[idx].bbox_preproc_px
            else:
                t_pre_px = None  # Explicitly missing; build_extracted_table will quarantine, never whole-page!

            built_table, tbl_quarantined = build_extracted_table(
                table_id=tbl_id,
                table_type=str(raw_tbl.get("table_type") or "generic_clinical"),
                headers=list(raw_tbl.get("headers", [])),
                raw_rows=list(raw_tbl.get("rows", [])),
                table_bbox_preproc_px=t_pre_px,
                transform_chain=pre.transform_chain,
                original_raw_rgb=pre.original_raw_rgb,
                evidence_corpus=full_ocr_text,
            )
            if tbl_quarantined:
                ungrounded_removed += len(tbl_quarantined)
                quarantined_items.extend(tbl_quarantined)
                for q in tbl_quarantined:
                    hallucination_flags.append(f"QUARANTINED_{q.item_kind.upper()}:{q.item_id}:{q.reason}")
            if built_table is not None:
                tables_out.append(built_table)

        grounding_rate = float(grounded_claims / total_candidate_claims) if total_candidate_claims > 0 else 1.0
        quarantine_status = (
            QuarantineStatus.QUARANTINED_UNGROUNDED_OUTPUT
            if quarantined_items and not (entities_out or meds_out or tables_out)
            else QuarantineStatus.NONE
        )

        doc = ClinicalExtractionDocument(
            institution_id=institution_id.strip(),
            encounter_id=encounter_id.strip(),
            document_id=document_id.strip(),
            source_sha256=source_sha,
            document_type=doc_type_enum,
            document_type_confidence=round(float(pass1.document_type_confidence), 4),
            processing_metadata=ProcessingMetadata(
                backend_name=self.backend.backend_name,
                model_id=self.backend.model_id,
                passes_executed=passes_executed,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                image_dimensions_original=(orig_w, orig_h),
                image_dimensions_preprocessed=(pre_w, pre_h),
                exif_orientation=pre.transform_chain.exif_orientation,
            ),
            safety_governance=SafetyGovernance(
                auto_approved=False,
                review_status="PENDING_CLINICIAN_REVIEW",
                clinician_verification_required=True,
                final_export_allowed=False,
                identity_status="UNVERIFIED",
                quarantine_status=quarantine_status,
                phi_detected=bool(phi_flags),
                phi_flags=phi_flags,
                safety_warnings=safety_warnings,
            ),
            deduplication=dedup_info,
            quality_assessment=QualityAssessmentInfo(
                overall_score=pre.quality.overall_score,
                blur_score=pre.quality.blur_score,
                skew_angle_deg=pre.quality.skew_angle_deg,
                contrast_score=pre.quality.contrast_score,
                passes_quality_gate=pre.quality.passes_quality_gate,
                requires_recapture_or_review=pre.quality.requires_recapture_or_review,
                warnings=list(pre.quality.warnings),
            ),
            extracted_identity_hints=identity_hints,
            clinical_sections=sections_out,
            entities=entities_out,
            medications=meds_out,
            tables=tables_out,
            quarantined_items=quarantined_items,
            audit_report=AuditReport(
                grounding_rate=round(grounding_rate, 4),
                ungrounded_claims_removed=ungrounded_removed,
                quarantined_item_count=len(quarantined_items),
                negation_preserved=negation_preserved,
                uncertainty_preserved=uncertainty_preserved,
                hallucination_flags=hallucination_flags,
                audit_passed=(ungrounded_removed == 0) and negation_preserved and uncertainty_preserved,
            ),
        )
        if self.config.strict_schema_validation:
            validate_multimodal_document(doc.to_json_dict())
            to_extraction_v1(doc)
        return doc
