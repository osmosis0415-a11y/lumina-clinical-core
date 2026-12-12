"""Engineering Fixture CQI evaluator (strictly separate from Lumina 9-dimension clinical LCQI).

Correction #9 invariants:
- Explicitly names and reports `fixture_cqi` as an engineering harness metric ONLY.
- Never equates `fixture_cqi` with Lumina's 9-dimension clinical LCQI (`dsa/quality_gate.py`).
- Records dataset_sha256, model_id, backend_name, config_snapshot, timestamp, and
  permanent `clinical_release_allowed = False`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dsa.multimodal.evidence import bbox_iou
from dsa.multimodal.schema import ClinicalExtractionDocument

FIXTURE_CQI_ENGINEERING_TARGET = 95.0
FIXTURE_CQI_DISCLAIMER = (
    "ENGINEERING FIXTURE CQI ONLY — NOT EQUIVALENT TO LUMINA 9-DIMENSION CLINICAL LCQI. "
    "Predetermined fixture responses do NOT establish real handwriting or OCR accuracy. "
    "Clinical release remains permanently blocked."
)


@dataclass
class FixtureDocumentScore:
    document_id: str
    entity_f1: float
    medication_exact_f1: float
    semantics_preservation: float
    grounding_iou_rate: float
    hallucination_integrity: float
    table_cell_f1: float
    fixture_cqi: float
    latency_ms: float
    quarantined_items: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass
class FixtureBenchmarkSummary:
    metric_kind: str
    dataset_sha256: str
    backend_name: str
    model_id: str
    config_snapshot: Dict[str, Any]
    timestamp: str
    num_documents: int
    mean_fixture_cqi: float
    ci95_low: float
    ci95_high: float
    engineering_fixture_target_met: bool
    lcqi_measured: bool
    clinical_release_allowed: bool
    mean_latency_ms: float
    submetric_means: Dict[str, float]
    per_document: List[FixtureDocumentScore]
    evaluation_caveat: str


def _norm_str(s: Optional[str]) -> str:
    return " ".join(str(s).strip().lower().split()) if s is not None else ""


def _safe_f1(tp: int, fp: int, fn: int) -> float:
    denom = 2 * tp + fp + fn
    return 1.0 if denom == 0 else float((2 * tp) / denom)


def compute_dataset_sha256(gold_records: Sequence[Dict[str, Any]]) -> str:
    canonical = json.dumps(list(gold_records), sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def score_document(
    pred: ClinicalExtractionDocument,
    gold: Dict[str, Any],
    iou_threshold: float = 0.5,
) -> FixtureDocumentScore:
    errors: List[str] = []
    gold_ents, pred_ents = gold.get("entities", []), pred.entities
    matched_e: set[int] = set()
    e_tp = sem_total = sem_correct = iou_hits = iou_total = 0

    for pe in pred_ents:
        best_g = next(
            (
                i
                for i, ge in enumerate(gold_ents)
                if i not in matched_e
                and _norm_str(pe.verbatim_text) == _norm_str(ge.get("verbatim_text"))
                and pe.category.value == ge.get("category")
            ),
            None,
        )
        if best_g is not None:
            matched_e.add(best_g)
            e_tp += 1
            ge = gold_ents[best_g]
            sem_total += 1
            if pe.assertion_status.value == ge.get("assertion_status"):
                sem_correct += 1
            else:
                errors.append(f"ASSERTION_MISMATCH:{pe.verbatim_text}")
            if ge.get("bbox_normalized") and pe.evidence_anchors[0].bbox_normalized is not None:
                iou_total += 1
                if bbox_iou(pe.evidence_anchors[0].bbox_normalized, ge["bbox_normalized"]) >= iou_threshold:
                    iou_hits += 1
                else:
                    errors.append(f"LOW_BBOX_IOU:{pe.verbatim_text}")
        else:
            errors.append(f"UNMATCHED_ENTITY:{pe.verbatim_text}")

    entity_f1 = _safe_f1(e_tp, len(pred_ents) - e_tp, len(gold_ents) - e_tp)

    gold_meds, pred_meds = gold.get("medications", []), pred.medications
    matched_m: set[int] = set()
    m_tp = 0
    for pm in pred_meds:
        best_m = next(
            (
                i
                for i, gm in enumerate(gold_meds)
                if i not in matched_m
                and _norm_str(pm.drug_name_verbatim) == _norm_str(gm.get("drug_name_verbatim"))
                and _norm_str(pm.dose_value) == _norm_str(gm.get("dose_value"))
                and _norm_str(pm.dose_unit) == _norm_str(gm.get("dose_unit"))
                and _norm_str(pm.route) == _norm_str(gm.get("route"))
                and _norm_str(pm.frequency) == _norm_str(gm.get("frequency"))
                and pm.order_status.value == gm.get("order_status")
            ),
            None,
        )
        if best_m is not None:
            matched_m.add(best_m)
            m_tp += 1
            gm = gold_meds[best_m]
            if gm.get("bbox_normalized") and pm.evidence_anchors[0].bbox_normalized is not None:
                iou_total += 1
                if bbox_iou(pm.evidence_anchors[0].bbox_normalized, gm["bbox_normalized"]) >= iou_threshold:
                    iou_hits += 1
                else:
                    errors.append(f"LOW_MED_IOU:{pm.drug_name_verbatim}")
        else:
            errors.append(f"MEDICATION_MISMATCH:{pm.drug_name_verbatim}")

    med_f1 = _safe_f1(m_tp, len(pred_meds) - m_tp, len(gold_meds) - m_tp)
    semantics_score = float(sem_correct / sem_total) if sem_total > 0 else 1.0
    grounding_iou_rate = float(iou_hits / iou_total) if iou_total > 0 else pred.audit_report.grounding_rate
    hallucination_penalty = min(
        1.0,
        0.25 * pred.audit_report.ungrounded_claims_removed
        + 0.15 * max(0, (len(pred_ents) - e_tp) + (len(pred_meds) - m_tp)),
    )
    hallucination_integrity = max(0.0, 1.0 - hallucination_penalty)

    g_cells = {
        (int(r["row_index"]), int(c["col_index"]), _norm_str(c.get("text")))
        for gt in gold.get("tables", [])
        for r in gt.get("rows", [])
        for c in r.get("cells", [])
    }
    p_cells = {
        (int(r.row_index), int(c.col_index), _norm_str(c.text))
        for pt in pred.tables
        for r in pt.rows
        for c in r.cells
    }
    table_f1 = _safe_f1(len(g_cells & p_cells), len(p_cells - g_cells), len(g_cells - p_cells))

    fixture_cqi = 100.0 * (
        0.25 * entity_f1
        + 0.25 * med_f1
        + 0.15 * semantics_score
        + 0.15 * grounding_iou_rate
        + 0.10 * hallucination_integrity
        + 0.10 * table_f1
    )
    return FixtureDocumentScore(
        document_id=pred.document_id,
        entity_f1=round(entity_f1, 4),
        medication_exact_f1=round(med_f1, 4),
        semantics_preservation=round(semantics_score, 4),
        grounding_iou_rate=round(grounding_iou_rate, 4),
        hallucination_integrity=round(hallucination_integrity, 4),
        table_cell_f1=round(table_f1, 4),
        fixture_cqi=round(fixture_cqi, 2),
        latency_ms=pred.processing_metadata.latency_ms,
        quarantined_items=len(pred.quarantined_items),
        errors=errors,
    )


def bootstrap_ci95(values: Sequence[float], n_resamples: int = 1000, seed: int = 42) -> Tuple[float, float]:
    if not values:
        return (0.0, 0.0)
    if len(values) == 1:
        v = round(float(values[0]), 2)
        return (v, v)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_resamples))
    return (round(means[int(0.025 * n_resamples)], 2), round(means[int(0.975 * n_resamples)], 2))


def summarize_benchmark(
    scores: List[FixtureDocumentScore],
    *,
    dataset_sha256: str,
    backend_name: str,
    model_id: str,
    config_snapshot: Optional[Dict[str, Any]] = None,
    evaluation_caveat: str = FIXTURE_CQI_DISCLAIMER,
) -> FixtureBenchmarkSummary:
    if not scores:
        raise ValueError("Cannot summarize empty score list")
    n = len(scores)
    cqis = [s.fixture_cqi for s in scores]
    mean_cqi = round(sum(cqis) / n, 2)
    ci_low, ci_high = bootstrap_ci95(cqis)
    return FixtureBenchmarkSummary(
        metric_kind="engineering_fixture_cqi_not_lcqi",
        dataset_sha256=dataset_sha256,
        backend_name=backend_name,
        model_id=model_id,
        config_snapshot=dict(config_snapshot or {}),
        timestamp=datetime.now(timezone.utc).isoformat(),
        num_documents=n,
        mean_fixture_cqi=mean_cqi,
        ci95_low=ci_low,
        ci95_high=ci_high,
        engineering_fixture_target_met=mean_cqi >= FIXTURE_CQI_ENGINEERING_TARGET,
        lcqi_measured=False,
        clinical_release_allowed=False,
        mean_latency_ms=round(sum(s.latency_ms for s in scores) / n, 2),
        submetric_means={
            k: round(sum(getattr(s, k) for s in scores) / n, 4)
            for k in (
                "entity_f1",
                "medication_exact_f1",
                "semantics_preservation",
                "grounding_iou_rate",
                "hallucination_integrity",
                "table_cell_f1",
            )
        },
        per_document=scores,
        evaluation_caveat=evaluation_caveat,
    )


def format_markdown_report(summary: FixtureBenchmarkSummary) -> str:
    lines = [
        "# Lumina Clinical — Engineering Fixture CQI Report (NOT Clinical LCQI)",
        "",
        f"- **Metric Kind:** `{summary.metric_kind}` (LCQI Measured: `{summary.lcqi_measured}`)",
        f"- **Dataset SHA-256:** `{summary.dataset_sha256}`",
        f"- **Backend / Model:** `{summary.backend_name}` / `{summary.model_id}`",
        f"- **Documents Evaluated:** {summary.num_documents}",
        f"- **Mean Fixture CQI:** **{summary.mean_fixture_cqi:.2f} / 100** (95% bootstrap CI: [{summary.ci95_low:.2f}, {summary.ci95_high:.2f}])",
        f"- **Clinical Release Allowed:** `FALSE`",
        f"- **Caveat:** {summary.evaluation_caveat}",
        "",
        "| Document ID | Entity F1 | Med Exact F1 | Semantics | Grounding IoU | Zero-Halluc. | Table F1 | Fixture CQI (/100) | Quarantined |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in summary.per_document:
        lines.append(
            f"| `{s.document_id}` | {s.entity_f1:.3f} | {s.medication_exact_f1:.3f} | {s.semantics_preservation:.3f} | "
            f"{s.grounding_iou_rate:.3f} | {s.hallucination_integrity:.3f} | {s.table_cell_f1:.3f} | "
            f"**{s.fixture_cqi:.2f}** | {s.quarantined_items} |"
        )
    return "\n".join(lines) + "\n"


def save_benchmark_artifacts(summary: FixtureBenchmarkSummary, output_dir: Path) -> Tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    j_path = output_dir / "fixture_cqi_summary.json"
    m_path = output_dir / "fixture_cqi_report.md"
    j_path.write_text(json.dumps(asdict(summary), indent=2, allow_nan=False), encoding="utf-8")
    m_path.write_text(format_markdown_report(summary), encoding="utf-8")
    return j_path, m_path
