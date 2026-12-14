"""Hardened source evidence coordinate validation and exact inverse spatial transforms.

Correction #2 invariants:
- Rejects inverted (x2 <= x1 or y2 <= y1), empty, non-finite (NaN/Inf), boolean,
  and out-of-bounds bounding boxes.
- Verifies pixel coordinates strictly against original raw image dimensions.
- Preserves ALL geometric transforms including EXIF orientation, scaling, crop,
  and affine deskew rotation using pure-Python 3x3 homogeneous matrices (zero numpy).
- Never substitutes an entire-page bounding box for missing evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
from typing import List, Optional, Sequence, Tuple

from PIL import Image

BBoxPx = Tuple[int, int, int, int]
BBoxNorm = Tuple[float, float, float, float]
Matrix3x3 = Tuple[
    Tuple[float, float, float],
    Tuple[float, float, float],
    Tuple[float, float, float],
]

IDENTITY_3X3: Matrix3x3 = (
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
)


def _is_real_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def validate_bbox_norm(bbox: Sequence[object]) -> BBoxNorm:
    """Strictly validate a normalized [x1, y1, x2, y2] box in [0.0, 1.0] with positive area."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError(f"Normalized bbox must be a 4-element sequence, got {bbox!r}")
    if not all(_is_real_number(v) for v in bbox):
        raise ValueError(f"Normalized bbox contains non-finite or non-numeric coordinate: {bbox!r}")
    x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    for coord in (x1, y1, x2, y2):
        if coord < 0.0 or coord > 1.0:
            raise ValueError(f"Normalized bbox coordinate out of [0.0, 1.0]: {bbox!r}")
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"Normalized bbox is empty or inverted (requires x2 > x1 and y2 > y1): {bbox!r}")
    return (x1, y1, x2, y2)


def validate_bbox_px(bbox: Sequence[object], image_size: Tuple[int, int]) -> BBoxPx:
    """Strictly validate an integer pixel box [x1, y1, x2, y2] against (width, height)."""
    width, height = image_size
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError(f"Invalid image dimensions: {image_size!r}")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError(f"Pixel bbox must be a 4-element sequence, got {bbox!r}")
    if not all(_is_real_number(v) for v in bbox):
        raise ValueError(f"Pixel bbox contains non-finite or non-numeric coordinate: {bbox!r}")
    x1, y1, x2, y2 = (int(round(float(bbox[0]))), int(round(float(bbox[1]))), int(round(float(bbox[2]))), int(round(float(bbox[3]))))
    if x1 < 0 or y1 < 0 or x2 > width or y2 > height:
        raise ValueError(f"Pixel bbox {(x1, y1, x2, y2)} exceeds image bounds ({width}x{height})")
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"Pixel bbox {(x1, y1, x2, y2)} is empty or inverted")
    return (x1, y1, x2, y2)


def mat3_mul(a: Matrix3x3, b: Matrix3x3) -> Matrix3x3:
    return tuple(
        tuple(sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3))
        for r in range(3)
    )  # type: ignore[return-value]


def mat3_inv(m: Matrix3x3) -> Matrix3x3:
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if not math.isfinite(det) or abs(det) < 1e-12:
        raise ValueError("Singular or non-finite 3x3 transform matrix cannot be inverted")
    inv_det = 1.0 / det
    return (
        ((e * i - f * h) * inv_det, (c * h - b * i) * inv_det, (b * f - c * e) * inv_det),
        ((f * g - d * i) * inv_det, (a * i - c * g) * inv_det, (c * d - a * f) * inv_det),
        ((d * h - e * g) * inv_det, (b * g - a * h) * inv_det, (a * e - b * d) * inv_det),
    )


def project_point(matrix: Matrix3x3, x: float, y: float) -> Tuple[float, float]:
    px = matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]
    py = matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]
    pw = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2]
    if not math.isfinite(pw) or abs(pw) < 1e-12:
        raise ValueError("Degenerate homogeneous projection")
    rx, ry = px / pw, py / pw
    if not (math.isfinite(rx) and math.isfinite(ry)):
        raise ValueError("Non-finite projected coordinate")
    return (rx, ry)


def exif_orientation_matrix(orientation: int, raw_width: int, raw_height: int) -> Tuple[Matrix3x3, Tuple[int, int]]:
    """Return exact forward 3x3 matrix mapping raw stored pixels -> EXIF-transposed pixels.

    Follows TIFF/EXIF orientation codes 1..8 (matching PIL.ImageOps.exif_transpose).
    """
    w = float(raw_width)
    h = float(raw_height)
    if orientation == 1:
        return IDENTITY_3X3, (raw_width, raw_height)
    if orientation == 2:  # Flip horizontal
        return ((-1.0, 0.0, w), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (raw_width, raw_height)
    if orientation == 3:  # Rotate 180
        return ((-1.0, 0.0, w), (0.0, -1.0, h), (0.0, 0.0, 1.0)), (raw_width, raw_height)
    if orientation == 4:  # Flip vertical
        return ((1.0, 0.0, 0.0), (0.0, -1.0, h), (0.0, 0.0, 1.0)), (raw_width, raw_height)
    if orientation == 5:  # Transpose
        return ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), (raw_height, raw_width)
    if orientation == 6:  # Rotate 90 CW (270 CCW in PIL)
        return ((0.0, -1.0, h), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), (raw_height, raw_width)
    if orientation == 7:  # Transverse
        return ((0.0, -1.0, h), (-1.0, 0.0, w), (0.0, 0.0, 1.0)), (raw_height, raw_width)
    if orientation == 8:  # Rotate 90 CCW (270 CW)
        return ((0.0, 1.0, 0.0), (-1.0, 0.0, w), (0.0, 0.0, 1.0)), (raw_height, raw_width)
    raise ValueError(f"Unsupported EXIF orientation tag: {orientation}")


def rotation_matrix_2d(cx: float, cy: float, angle_deg: float) -> Matrix3x3:
    """Affine rotation around (cx, cy) by angle_deg counter-clockwise (matching PIL.Image.rotate)."""
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    # PIL Image.rotate(angle) rotates CCW in screen coordinates: x' = cos*dx + sin*dy + cx, y' = -sin*dx + cos*dy + cy
    tx = (1.0 - cos_a) * cx - sin_a * cy
    ty = sin_a * cx + (1.0 - cos_a) * cy
    return (
        (cos_a, sin_a, tx),
        (-sin_a, cos_a, ty),
        (0.0, 0.0, 1.0),
    )


@dataclass(frozen=True)
class CoordinateTransformStep:
    """Single invertible 3x3 homogeneous transformation step applied to an image."""

    name: str
    matrix: Matrix3x3

    def inverse_matrix(self) -> Matrix3x3:
        return mat3_inv(self.matrix)


@dataclass
class TransformChain:
    """Tracks every geometric transform from raw original image -> preprocessed image."""

    original_size: Tuple[int, int]  # (width, height) BEFORE EXIF transpose
    current_size: Tuple[int, int]   # (width, height) AFTER all recorded steps
    exif_orientation: int = 1
    steps: List[CoordinateTransformStep] = field(default_factory=list)

    def __post_init__(self) -> None:
        ow, oh = self.original_size
        cw, ch = self.current_size
        if ow <= 0 or oh <= 0 or cw <= 0 or ch <= 0:
            raise ValueError("TransformChain dimensions must be positive")

    def add_exif_orientation(self, orientation: int) -> None:
        cw, ch = self.current_size
        mat, new_size = exif_orientation_matrix(orientation, cw, ch)
        self.exif_orientation = orientation
        if orientation != 1:
            self.steps.append(CoordinateTransformStep(name=f"exif_orientation_{orientation}", matrix=mat))
            self.current_size = new_size

    def add_scale(self, sx: float, sy: float, new_size: Tuple[int, int]) -> None:
        if not (_is_real_number(sx) and _is_real_number(sy)) or sx <= 0.0 or sy <= 0.0:
            raise ValueError("Scale factors must be positive finite numbers")
        mat: Matrix3x3 = ((float(sx), 0.0, 0.0), (0.0, float(sy), 0.0), (0.0, 0.0, 1.0))
        self.steps.append(CoordinateTransformStep(name="scale", matrix=mat))
        self.current_size = new_size

    def add_rotation(self, angle_deg: float) -> None:
        if not _is_real_number(angle_deg):
            raise ValueError("Rotation angle must be finite")
        cw, ch = self.current_size
        mat = rotation_matrix_2d(cw / 2.0, ch / 2.0, float(angle_deg))
        self.steps.append(CoordinateTransformStep(name="deskew_rotate", matrix=mat))

    def add_crop(self, x0: int, y0: int, new_size: Tuple[int, int]) -> None:
        if x0 < 0 or y0 < 0 or new_size[0] <= 0 or new_size[1] <= 0:
            raise ValueError("Invalid crop geometry")
        mat: Matrix3x3 = ((1.0, 0.0, -float(x0)), (0.0, 1.0, -float(y0)), (0.0, 0.0, 1.0))
        self.steps.append(CoordinateTransformStep(name="crop", matrix=mat))
        self.current_size = new_size

    def add_matrix(self, name: str, matrix: Matrix3x3, new_size: Tuple[int, int]) -> None:
        if len(matrix) != 3 or any(len(row) != 3 for row in matrix):
            raise ValueError("Expected 3x3 matrix")
        mat3_inv(matrix)  # Verify invertible
        self.steps.append(CoordinateTransformStep(name=name, matrix=matrix))
        self.current_size = new_size

    def composite_forward(self) -> Matrix3x3:
        mat = IDENTITY_3X3
        for step in self.steps:
            mat = mat3_mul(step.matrix, mat)
        return mat

    def composite_inverse(self) -> Matrix3x3:
        return mat3_inv(self.composite_forward())

    def map_bbox_to_original_px(self, bbox_preprocessed_px: Sequence[object]) -> BBoxPx:
        """Inverse-project a validated preprocessed pixel bbox into original raw pixel space."""
        x1, y1, x2, y2 = validate_bbox_px(bbox_preprocessed_px, self.current_size)
        inv = self.composite_inverse()
        corners = [
            project_point(inv, float(x1), float(y1)),
            project_point(inv, float(x2), float(y1)),
            project_point(inv, float(x2), float(y2)),
            project_point(inv, float(x1), float(y2)),
        ]
        orig_w, orig_h = self.original_size
        ox1 = max(0, min(int(math.floor(min(p[0] for p in corners))), orig_w))
        oy1 = max(0, min(int(math.floor(min(p[1] for p in corners))), orig_h))
        ox2 = max(0, min(int(math.ceil(max(p[0] for p in corners))), orig_w))
        oy2 = max(0, min(int(math.ceil(max(p[1] for p in corners))), orig_h))
        return validate_bbox_px((ox1, oy1, ox2, oy2), self.original_size)

    def map_bbox_to_original_norm(self, bbox_preprocessed_px: Sequence[object]) -> BBoxNorm:
        ox1, oy1, ox2, oy2 = self.map_bbox_to_original_px(bbox_preprocessed_px)
        orig_w, orig_h = self.original_size
        return validate_bbox_norm((
            round(ox1 / orig_w, 6),
            round(oy1 / orig_h, 6),
            round(ox2 / orig_w, 6),
            round(oy2 / orig_h, 6),
        ))

    def map_norm_preprocessed_to_original(
        self, bbox_preprocessed_norm: Sequence[object]
    ) -> Tuple[BBoxNorm, BBoxPx, BBoxPx]:
        """Strictly validate a normalized preprocessed bbox and inverse-map to original image."""
        nx1, ny1, nx2, ny2 = validate_bbox_norm(bbox_preprocessed_norm)
        cw, ch = self.current_size
        px1 = int(math.floor(nx1 * cw))
        py1 = int(math.floor(ny1 * ch))
        px2 = int(math.ceil(nx2 * cw))
        py2 = int(math.ceil(ny2 * ch))
        preproc_px = validate_bbox_px((px1, py1, px2, py2), self.current_size)
        orig_px = self.map_bbox_to_original_px(preproc_px)
        orig_w, orig_h = self.original_size
        orig_norm = validate_bbox_norm((
            round(orig_px[0] / orig_w, 6),
            round(orig_px[1] / orig_h, 6),
            round(orig_px[2] / orig_w, 6),
            round(orig_px[3] / orig_h, 6),
        ))
        return orig_norm, orig_px, preproc_px


def compute_crop_sha256(image: Image.Image, bbox_px: Sequence[object]) -> str:
    """Compute SHA-256 of the verified original-image crop (RGB bytes)."""
    rgb = image.convert("RGB")
    x1, y1, x2, y2 = validate_bbox_px(bbox_px, rgb.size)
    crop = rgb.crop((x1, y1, x2, y2))
    return hashlib.sha256(crop.tobytes()).hexdigest()


def bbox_iou(box_a: Sequence[object], box_b: Sequence[object]) -> float:
    """Compute Intersection-over-Union of two valid positive-area boxes."""
    if len(box_a) != 4 or len(box_b) != 4:
        raise ValueError("Boxes must have 4 coordinates")
    if not all(_is_real_number(v) for v in (*box_a, *box_b)):
        raise ValueError("Box coordinates must be finite numbers")
    ax1, ay1, ax2, ay2 = (float(v) for v in box_a)
    bx1, by1, bx2, by2 = (float(v) for v in box_b)
    if ax2 <= ax1 or ay2 <= ay1 or bx2 <= bx1 or by2 <= by1:
        raise ValueError("Cannot compute IoU for empty or inverted bbox")
    inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter_area = inter_w * inter_h
    area_a = (ax2 - ax1) * (ay2 - ay1)
    area_b = (bx2 - bx1) * (by2 - by1)
    denom = area_a + area_b - inter_area
    return float(inter_area / denom) if denom > 1e-12 else 0.0
