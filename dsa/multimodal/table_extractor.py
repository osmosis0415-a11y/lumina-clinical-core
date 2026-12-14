"""Hardened clinical table detection (pure Pillow) and laboratory numerical safety (Correction #4).

Invariants:
- Pure Pillow ruling-line grid detection (zero OpenCV/NumPy dependency).
- Verifies every individual laboratory cell's numeric string, unit, and date against
  its corresponding source OCR evidence.
- NEVER silently infers missing lab values or missing units.
- Rejects/quarantines lab cells with mismatched numerical representation or invalid bboxes.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image

from dsa.multimodal.clinical_semantics import verify_lab_cell_grounded
from dsa.multimodal.evidence import TransformChain, compute_crop_sha256, validate_bbox_norm
from dsa.multimodal.schema import (
    EvidenceAnchor,
    EvidenceStatus,
    ExtractedTable,
    QuarantinedItem,
    TableCell,
    TableRow,
)


@dataclass(frozen=True)
class DetectedCellBox:
    row_index: int
    col_index: int
    bbox_preproc_px: Tuple[int, int, int, int]


@dataclass(frozen=True)
class DetectedTableGrid:
    bbox_preproc_px: Tuple[int, int, int, int]
    num_rows: int
    num_cols: int
    cells: List[DetectedCellBox]
    detection_mode: str


def _cluster_1d_positions(positions: Sequence[int], merge_gap: int = 12) -> List[int]:
    if not positions:
        return []
    sorted_pos = sorted(positions)
    clusters: List[List[int]] = [[sorted_pos[0]]]
    for p in sorted_pos[1:]:
        if p - clusters[-1][-1] <= merge_gap:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [int(round(sum(c) / len(c))) for c in clusters]


class ClinicalTableDetector:
    """Ruling-line table grid detector using Pillow binary masks (zero OpenCV)."""

    def __init__(
        self,
        min_table_width_ratio: float = 0.25,
        min_table_height_ratio: float = 0.08,
        min_rows: int = 2,
        min_cols: int = 2,
    ) -> None:
        self.min_table_width_ratio = min_table_width_ratio
        self.min_table_height_ratio = min_table_height_ratio
        self.min_rows = min_rows
        self.min_cols = min_cols

    def detect_grids(self, binary_ink: Image.Image) -> List[DetectedTableGrid]:
        mask = binary_ink.convert("L")
        w, h = mask.size
        if w < 32 or h < 32:
            return []
        data = mask.tobytes()

        min_h_run = max(25, int(w * self.min_table_width_ratio))
        # Find rows that contain a long continuous horizontal ink run
        h_line_rows: List[Tuple[int, int, int]] = []
        for y in range(h):
            row_off = y * w
            run_start = -1
            best_len = 0
            best_span = (0, 0)
            for x in range(w):
                if data[row_off + x] > 0:
                    if run_start < 0:
                        run_start = x
                else:
                    if run_start >= 0:
                        length = x - run_start
                        if length > best_len:
                            best_len = length
                            best_span = (run_start, x)
                        run_start = -1
            if run_start >= 0:
                length = w - run_start
                if length > best_len:
                    best_len = length
                    best_span = (run_start, w)
            if best_len >= min_h_run:
                h_line_rows.append((y, best_span[0], best_span[1]))

        if not h_line_rows:
            return []

        row_ys = _cluster_1d_positions([r[0] for r in h_line_rows], merge_gap=10)
        if len(row_ys) < self.min_rows + 1:
            return []

        y_top, y_bot = row_ys[0], row_ys[-1]
        table_h = y_bot - y_top
        if table_h < int(h * self.min_table_height_ratio):
            return []

        x_left = min(r[1] for r in h_line_rows)
        x_right = max(r[2] for r in h_line_rows)
        if (x_right - x_left) < min_h_run:
            return []

        # Find vertical ruling lines spanning at least min_table_height_ratio of image height
        min_v_run = max(20, int(h * self.min_table_height_ratio))
        v_line_cols: List[Tuple[int, int, int]] = []
        for x in range(max(0, x_left - 4), min(w, x_right + 5)):
            run_start = -1
            best_len = 0
            best_span = (0, 0)
            for y in range(h):
                if data[y * w + x] > 0:
                    if run_start < 0:
                        run_start = y
                else:
                    if run_start >= 0:
                        length = y - run_start
                        if length > best_len:
                            best_len = length
                            best_span = (run_start, y)
                        run_start = -1
            if run_start >= 0:
                length = h - run_start
                if length > best_len:
                    best_len = length
                    best_span = (run_start, h)
            if best_len >= min_v_run:
                v_line_cols.append((x, best_span[0], best_span[1]))

        col_xs = _cluster_1d_positions([c[0] for c in v_line_cols], merge_gap=10)
        if len(col_xs) < self.min_cols + 1:
            return []

        # Restrict horizontal ruling lines to the vertical span bounded by the vertical ruling lines
        v_top = min(c[1] for c in v_line_cols) - 4
        v_bot = max(c[2] for c in v_line_cols) + 4
        bounded_h_rows = [r[0] for r in h_line_rows if v_top <= r[0] <= v_bot]
        row_ys = _cluster_1d_positions(bounded_h_rows, merge_gap=10)
        if len(row_ys) < self.min_rows + 1:
            return []

        cells: List[DetectedCellBox] = []
        num_rows = len(row_ys) - 1
        num_cols = len(col_xs) - 1
        for r in range(num_rows):
            for c in range(num_cols):
                bx1, by1, bx2, by2 = col_xs[c], row_ys[r], col_xs[c + 1], row_ys[r + 1]
                if (bx2 - bx1) >= 4 and (by2 - by1) >= 4:
                    cells.append(DetectedCellBox(r, c, (bx1, by1, bx2, by2)))

        if not cells:
            return []
        return [
            DetectedTableGrid(
                bbox_preproc_px=(col_xs[0], row_ys[0], col_xs[-1], row_ys[-1]),
                num_rows=num_rows,
                num_cols=num_cols,
                cells=cells,
                detection_mode="ruling_lines_pillow",
            )
        ]


_LAB_VAL_RE = re.compile(
    r"^\s*(?P<op>[<>]=?)?\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z%/\u00b5u0-9\^\-\.]+(?:/[A-Za-z0-9\^\-\.]+)?)?\s*(?P<flag>\b(?:H|L|HIGH|LOW|CRIT|CRITICAL)\b)?\s*$",
    re.IGNORECASE,
)
_REF_RANGE_RE = re.compile(r"(?P<low>\d+(?:\.\d+)?)\s*[-–]\s*(?P<high>\d+(?:\.\d+)?)")


def parse_lab_measurement(
    value_text: str,
    unit_text: Optional[str] = None,
    ref_range_text: Optional[str] = None,
) -> Tuple[Optional[float], Optional[str], Optional[str], Optional[str]]:
    """Parse lab measurement verbatim without inventing missing values or units.

    Returns (numeric_value, numeric_verbatim, unit, abnormal_flag).
    """
    m = _LAB_VAL_RE.match(value_text.strip())
    if not m:
        return None, None, (unit_text.strip() if unit_text and unit_text.strip() else None), None
    num_verbatim = m.group("num")
    num = float(num_verbatim)
    if not math.isfinite(num):
        return None, None, None, None
    parsed_unit = (unit_text.strip() if unit_text and unit_text.strip() else None) or m.group("unit")
    explicit_flag = m.group("flag")

    flag: Optional[str] = None
    if explicit_flag:
        uf = explicit_flag.upper()
        flag = "HIGH" if uf in ("H", "HIGH") else "LOW" if uf in ("L", "LOW") else "CRITICAL"
    if flag is None and ref_range_text:
        rm = _REF_RANGE_RE.search(ref_range_text)
        if rm:
            low, high = float(rm.group("low")), float(rm.group("high"))
            if low <= high:
                flag = "LOW" if num < low else "HIGH" if num > high else "NORMAL"
    return num, num_verbatim, parsed_unit, flag


def build_extracted_table(
    *,
    table_id: str,
    table_type: str,
    headers: List[str],
    raw_rows: List[List[Dict]],
    table_bbox_preproc_px: Optional[Tuple[int, int, int, int]],
    transform_chain: TransformChain,
    original_raw_rgb: Image.Image,
    evidence_corpus: str,
) -> Tuple[Optional[ExtractedTable], List[QuarantinedItem]]:
    """Build a verified ExtractedTable, quarantining ungrounded or invalid lab cells."""
    quarantined: List[QuarantinedItem] = []

    if table_bbox_preproc_px is None:
        quarantined.append(
            QuarantinedItem(
                item_kind="table",
                item_id=table_id,
                reason="INSUFFICIENT_EVIDENCE_MISSING_TABLE_BBOX",
                raw_excerpt=" | ".join(headers),
                missing_or_unsupported_fields=["bbox_preproc_norm"],
            )
        )
        return None, quarantined

    try:
        t_orig_px = transform_chain.map_bbox_to_original_px(table_bbox_preproc_px)
        t_orig_norm = transform_chain.map_bbox_to_original_norm(table_bbox_preproc_px)
    except ValueError as exc:
        quarantined.append(
            QuarantinedItem(
                item_kind="table",
                item_id=table_id,
                reason=f"INVALID_TABLE_BBOX:{exc}",
                raw_excerpt=" | ".join(headers),
                missing_or_unsupported_fields=["bbox_preproc_norm"],
            )
        )
        return None, quarantined

    rows_out: List[TableRow] = []

    for r_idx, row_cells in enumerate(raw_rows):
        cells_out: List[TableCell] = []
        row_unit: Optional[str] = None
        row_ref: Optional[str] = None
        row_date: Optional[str] = None

        if table_type == "investigation_lab":
            for c_data in row_cells:
                hdr = (c_data.get("header") or "").lower()
                c_txt = str(c_data.get("text", "")).strip()
                if "unit" in hdr and c_txt:
                    row_unit = c_txt
                elif any(k in hdr for k in ("ref", "range", "normal")) and c_txt:
                    row_ref = c_txt
                elif "date" in hdr and c_txt:
                    row_date = c_txt

        for c_idx, c_data in enumerate(row_cells):
            hdr = c_data.get("header") or (headers[c_idx] if c_idx < len(headers) else None)
            text = str(c_data.get("text", "")).strip()
            cell_date = c_data.get("date_as_written") or row_date

            # Determine cell bbox strictly; never silently accept inverted/non-finite cell bboxes
            c_bbox_norm: Optional[Tuple[float, float, float, float]] = None
            try:
                if "bbox_preproc_norm" in c_data and c_data["bbox_preproc_norm"] is not None:
                    c_bbox_norm, _, _ = transform_chain.map_norm_preprocessed_to_original(c_data["bbox_preproc_norm"])
                elif "bbox_normalized" in c_data and c_data["bbox_normalized"] is not None:
                    c_bbox_norm = validate_bbox_norm(c_data["bbox_normalized"])
                elif "bbox_preproc_px" in c_data and c_data["bbox_preproc_px"] is not None:
                    c_bbox_norm = transform_chain.map_bbox_to_original_norm(c_data["bbox_preproc_px"])
                else:
                    c_bbox_norm = t_orig_norm
            except ValueError as exc:
                quarantined.append(
                    QuarantinedItem(
                        item_kind="lab_cell" if table_type == "investigation_lab" else "table_cell",
                        item_id=f"{table_id}:r{r_idx}c{c_idx}",
                        reason=f"INVALID_CELL_BBOX:{exc}",
                        raw_excerpt=text,
                        missing_or_unsupported_fields=["bbox_normalized"],
                    )
                )
                continue

            num_val = c_data.get("numeric_value")
            num_verbatim: Optional[str] = c_data.get("numeric_verbatim")
            unit_val = c_data.get("unit")
            ref_val = c_data.get("reference_range")
            abn_flag = c_data.get("abnormal_flag")

            is_lab_result_col = (
                table_type == "investigation_lab"
                and hdr is not None
                and any(k in hdr.lower() for k in ("result", "value", "observed"))
            )

            if is_lab_result_col:
                p_num, p_verb, p_unit, p_flag = parse_lab_measurement(text, unit_val or row_unit, ref_val or row_ref)
                # Reject discrepancies where model supplied a numeric_value that disagrees with parsed text
                if num_val is not None and p_num is not None and abs(float(num_val) - p_num) > 1e-6:
                    quarantined.append(
                        QuarantinedItem(
                            item_kind="lab_cell",
                            item_id=f"{table_id}:r{r_idx}c{c_idx}",
                            reason="LAB_NUMERIC_REPRESENTATION_CONFLICT",
                            raw_excerpt=f"text={text!r} vs numeric_value={num_val!r}",
                            missing_or_unsupported_fields=[f"numeric_value:{num_val}"],
                        )
                    )
                    continue
                if num_val is not None and p_num is None:
                    quarantined.append(
                        QuarantinedItem(
                            item_kind="lab_cell",
                            item_id=f"{table_id}:r{r_idx}c{c_idx}",
                            reason="LAB_NUMERIC_INFERRED_WITHOUT_TEXT_VALUE",
                            raw_excerpt=f"text={text!r}, numeric_value={num_val!r}",
                            missing_or_unsupported_fields=[f"numeric_value:{num_val}"],
                        )
                    )
                    continue
                num_val = p_num
                num_verbatim = num_verbatim or p_verb
                # Never infer a unit that isn't present in the cell or explicit unit column
                unit_val = unit_val or p_unit
                ref_val = ref_val or row_ref
                abn_flag = abn_flag or p_flag

                grounded, bad_fields = verify_lab_cell_grounded(
                    text=text,
                    numeric_verbatim=num_verbatim,
                    unit=unit_val,
                    date_as_written=cell_date,
                    evidence_text=evidence_corpus,
                )
                if not grounded:
                    quarantined.append(
                        QuarantinedItem(
                            item_kind="lab_cell",
                            item_id=f"{table_id}:r{r_idx}c{c_idx}",
                            reason="UNGROUNDED_LAB_CELL",
                            raw_excerpt=text,
                            missing_or_unsupported_fields=bad_fields,
                        )
                    )
                    continue
            elif table_type == "investigation_lab":
                # Verify non-result lab cells (analyte name, unit, ref range, date) exist in evidence
                grounded, bad_fields = verify_lab_cell_grounded(
                    text=text,
                    numeric_verbatim=None,
                    unit=None,
                    date_as_written=cell_date if "date" in (hdr or "").lower() else None,
                    evidence_text=evidence_corpus,
                )
                if not grounded:
                    quarantined.append(
                        QuarantinedItem(
                            item_kind="lab_cell",
                            item_id=f"{table_id}:r{r_idx}c{c_idx}",
                            reason="UNGROUNDED_LAB_CELL",
                            raw_excerpt=text,
                            missing_or_unsupported_fields=bad_fields,
                        )
                    )
                    continue

            cells_out.append(
                TableCell(
                    col_index=c_idx,
                    header=hdr,
                    text=text,
                    numeric_value=num_val,
                    numeric_verbatim=num_verbatim,
                    unit=unit_val,
                    reference_range=ref_val,
                    date_as_written=cell_date,
                    abnormal_flag=abn_flag,
                    bbox_normalized=c_bbox_norm,
                    evidence_status=EvidenceStatus.GROUNDED,
                )
            )
        if cells_out:
            rows_out.append(TableRow(row_index=r_idx, cells=cells_out))

    anchor = EvidenceAnchor(
        page_index=0,
        bbox_normalized=t_orig_norm,
        bbox_original_px=t_orig_px,
        bbox_preprocessed_px=table_bbox_preproc_px,
        raw_text_span=" | ".join(headers),
        crop_sha256=compute_crop_sha256(original_raw_rgb, t_orig_px),
        image_dimensions_original=original_raw_rgb.size,
        evidence_status=EvidenceStatus.GROUNDED,
    )
    return (
        ExtractedTable(
            table_id=table_id,
            table_type=table_type,
            headers=headers,
            rows=rows_out,
            evidence_anchors=[anchor],
        ),
        quarantined,
    )
