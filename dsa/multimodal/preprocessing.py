"""Hardened offline image preprocessing using Pillow only, preserving EXIF & inverse geometry.

Corrections #2 & #7:
- Records raw image dimensions & EXIF orientation 3x3 step BEFORE transposing.
- Enforces file size (12 MiB), pixel count (24 MP), format allowlist, and single-frame images.
- Evaluates blur (3x3 Laplacian variance), ink contrast, resolution, and skew.
- Marks failed quality documents explicitly (passes_quality_gate=False, requires_recapture_or_review=True)
  so the pipeline quarantines them instead of silently accepting unreadable pages.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
import math
from pathlib import Path
from typing import List, Optional, Tuple, Union

from PIL import Image, ImageFilter, ImageOps, ImageStat

from dsa.multimodal.evidence import TransformChain

MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
ALLOWED_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
EXIF_ORIENTATION_TAG = 274


@dataclass(frozen=True)
class PreprocessingConfig:
    target_max_dim: int = 2048
    min_short_side: int = 600
    patch_multiple: int = 28
    auto_contrast: bool = True
    denoise_median: bool = False
    auto_deskew: bool = True
    max_deskew_angle_deg: float = 15.0
    min_deskew_angle_deg: float = 0.5
    blur_threshold: float = 40.0
    min_contrast_score: float = 0.18
    min_brightness: float = 35.0
    max_pixels: int = MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class QualityMetrics:
    overall_score: float
    blur_score: float
    skew_angle_deg: float
    contrast_score: float
    passes_quality_gate: bool
    requires_recapture_or_review: bool
    warnings: List[str] = field(default_factory=list)


@dataclass
class PreprocessedDocument:
    original_raw_rgb: Image.Image      # Raw stored orientation BEFORE EXIF transpose
    original_oriented_rgb: Image.Image # EXIF-transposed original RGB
    enhanced_rgb: Image.Image
    binary_for_layout: Image.Image     # Mode "1" / "L" (255 = ink, 0 = background)
    transform_chain: TransformChain
    quality: QualityMetrics


def load_image_with_exif(
    source: Union[str, Path, bytes, Image.Image],
    *,
    max_pixels: int = MAX_IMAGE_PIXELS,
) -> Tuple[Image.Image, Image.Image, int]:
    """Load an image safely, returning (raw_rgb, oriented_rgb, exif_orientation)."""
    if isinstance(source, Image.Image):
        if source.width * source.height > max_pixels:
            raise ValueError("Image exceeds pixel limit")
        orientation = int(source.getexif().get(EXIF_ORIENTATION_TAG, 1))
        if orientation not in range(1, 9):
            orientation = 1
        raw_rgb = source.convert("RGB")
        oriented_rgb = ImageOps.exif_transpose(source).convert("RGB")
        return raw_rgb, oriented_rgb, orientation

    if isinstance(source, bytes):
        if not source or len(source) > MAX_IMAGE_BYTES:
            raise ValueError("Empty or oversized image bytes")
        stream = BytesIO(source)
    else:
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"Clinical image not found: {path}")
        raw = path.read_bytes()
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("Empty or oversized image file")
        stream = BytesIO(raw)

    with Image.open(stream) as img:
        if img.format not in ALLOWED_FORMATS:
            raise ValueError(f"Unsupported image format: {img.format}")
        if img.width * img.height > max_pixels:
            raise ValueError("Image exceeds pixel limit")
        if getattr(img, "n_frames", 1) != 1:
            raise ValueError("Animated multi-frame images are unsupported")
        orientation = int(img.getexif().get(EXIF_ORIENTATION_TAG, 1))
        if orientation not in range(1, 9):
            orientation = 1
        raw_rgb = img.convert("RGB")
        oriented_rgb = ImageOps.exif_transpose(img).convert("RGB")
        return raw_rgb, oriented_rgb, orientation


def _round_to_multiple(val: int, multiple: int) -> int:
    if multiple <= 1:
        return max(1, val)
    return max(multiple, int(round(val / multiple)) * multiple)


def compute_laplacian_variance(gray: Image.Image) -> float:
    """Compute focus sharpness via 3x3 Laplacian kernel variance on a bounded working copy."""
    w, h = gray.size
    if max(w, h) > 900:
        scale = 900.0 / float(max(w, h))
        work = gray.resize((max(16, int(w * scale)), max(16, int(h * scale))), Image.Resampling.BILINEAR)
    else:
        work = gray
    # Center-weighted Laplacian offset by 128 so negative responses don't clip at 0
    lap = work.filter(
        ImageFilter.Kernel(
            size=(3, 3),
            kernel=(0, 1, 0, 1, -4, 1, 0, 1, 0),
            scale=1,
            offset=128,
        )
    )
    stat = ImageStat.Stat(lap)
    return float(stat.var[0])


def compute_contrast_percentile(gray: Image.Image) -> float:
    hist = gray.histogram()
    total = sum(hist)
    if total <= 0:
        return 0.0
    p1_target = total * 0.01
    p99_target = total * 0.99
    cum = 0
    p1 = 0
    p99 = 255
    for val, count in enumerate(hist):
        prev = cum
        cum += count
        if prev < p1_target <= cum:
            p1 = val
        if prev < p99_target <= cum:
            p99 = val
            break
    return max(0.0, min(1.0, (p99 - p1) / 255.0))


def binarize_for_layout(gray: Image.Image) -> Image.Image:
    """Adaptive local-background thresholding returning 'L' mask (255 = ink, 0 = paper)."""
    blurred_bg = gray.filter(ImageFilter.BoxBlur(11))
    g_bytes = gray.tobytes()
    b_bytes = blurred_bg.tobytes()
    out = bytearray(len(g_bytes))
    for i in range(len(g_bytes)):
        # Mark pixel as ink if notably darker than local neighborhood
        if g_bytes[i] + 18 < b_bytes[i] or g_bytes[i] < 90:
            out[i] = 255
    return Image.frombytes("L", gray.size, bytes(out))


def estimate_skew_angle(gray: Image.Image, max_angle_deg: float = 15.0) -> float:
    """Estimate document skew via horizontal projection variance maximization."""
    w, h = gray.size
    scale = min(1.0, 320.0 / float(max(w, h)))
    sw = max(32, int(w * scale))
    sh = max(32, int(h * scale))
    small = gray.resize((sw, sh), Image.Resampling.BILINEAR)
    binary = binarize_for_layout(small)
    # Check if image has enough ink to estimate skew meaningfully
    ink_pixels = sum(1 for b in binary.tobytes() if b > 0)
    if ink_pixels < max(40, int(sw * sh * 0.002)):
        return 0.0

    best_angle = 0.0
    best_var = -1.0
    # Coarse search (-max..+max step 1.5 deg), then fine search around best (+/-1.5 step 0.5 deg)
    def _proj_var(angle: float) -> float:
        rot = binary.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0)
        data = rot.tobytes()
        row_sums = [sum(1 for x in range(sw) if data[r * sw + x] > 0) for r in range(sh)]
        mean = sum(row_sums) / float(sh)
        return sum((v - mean) ** 2 for v in row_sums) / float(sh)

    steps = int(round((2 * max_angle_deg) / 1.5))
    for i in range(steps + 1):
        ang = -max_angle_deg + i * 1.5
        v = _proj_var(ang)
        if v > best_var:
            best_var, best_angle = v, ang

    fine_best = best_angle
    for delta in (-1.0, -0.5, 0.5, 1.0):
        ang = max(-max_angle_deg, min(max_angle_deg, best_angle + delta))
        v = _proj_var(ang)
        if v > best_var:
            best_var, fine_best = v, ang
    return round(float(fine_best), 2)


def compute_quality_metrics(gray: Image.Image, skew_angle_deg: float, cfg: PreprocessingConfig) -> QualityMetrics:
    warnings: List[str] = []
    w, h = gray.size
    blur_score = compute_laplacian_variance(gray)
    contrast_score = compute_contrast_percentile(gray)
    mean_brightness = float(ImageStat.Stat(gray).mean[0])

    if min(w, h) < cfg.min_short_side:
        warnings.append(f"LOW_RESOLUTION ({w}x{h}px < {cfg.min_short_side}px minimum short side)")
    if blur_score < cfg.blur_threshold:
        warnings.append(f"BLUR_DETECTED (Laplacian variance={blur_score:.1f} < {cfg.blur_threshold})")
    if contrast_score < cfg.min_contrast_score:
        warnings.append(f"LOW_CONTRAST (score={contrast_score:.2f} < {cfg.min_contrast_score})")
    if mean_brightness < cfg.min_brightness:
        warnings.append(f"DARK_IMAGE (mean brightness={mean_brightness:.1f} < {cfg.min_brightness})")
    if abs(skew_angle_deg) > cfg.max_deskew_angle_deg:
        warnings.append(f"SEVERE_SKEW ({skew_angle_deg:.1f} deg)")

    blur_norm = max(0.0, min(1.0, blur_score / max(cfg.blur_threshold * 3.0, 1.0)))
    res_norm = max(0.0, min(1.0, min(w, h) / float(cfg.min_short_side)))
    skew_penalty = max(0.0, min(0.5, abs(skew_angle_deg) / 30.0))
    overall = max(0.0, min(1.0, 0.45 * blur_norm + 0.35 * contrast_score + 0.20 * res_norm - 0.25 * skew_penalty))

    passes = (
        blur_score >= cfg.blur_threshold
        and contrast_score >= cfg.min_contrast_score
        and mean_brightness >= cfg.min_brightness
        and min(w, h) >= int(cfg.min_short_side * 0.75)
        and abs(skew_angle_deg) <= cfg.max_deskew_angle_deg
    )
    return QualityMetrics(
        overall_score=round(overall, 4),
        blur_score=round(blur_score, 2),
        skew_angle_deg=round(skew_angle_deg, 2),
        contrast_score=round(contrast_score, 4),
        passes_quality_gate=passes,
        requires_recapture_or_review=not passes,
        warnings=warnings,
    )


class ClinicalImagePreprocessor:
    def __init__(self, config: Optional[PreprocessingConfig] = None) -> None:
        self.config = config or PreprocessingConfig()

    def process(self, source: Union[str, Path, bytes, Image.Image]) -> PreprocessedDocument:
        cfg = self.config
        raw_rgb, oriented_rgb, orientation = load_image_with_exif(source, max_pixels=cfg.max_pixels)

        # Record RAW image size BEFORE EXIF transpose, then append EXIF orientation matrix
        chain = TransformChain(original_size=raw_rgb.size, current_size=raw_rgb.size)
        chain.add_exif_orientation(orientation)
        working = oriented_rgb.copy()

        # Assess quality on the EXIF-oriented original BEFORE synthetic contrast/scaling enhancement
        gray_orig = ImageOps.grayscale(working)
        skew_deg = estimate_skew_angle(gray_orig, max_angle_deg=cfg.max_deskew_angle_deg)
        quality = compute_quality_metrics(gray_orig, skew_deg, cfg)

        # Patch-aligned resize
        cur_w, cur_h = working.size
        scale = cfg.target_max_dim / float(max(cur_w, cur_h)) if max(cur_w, cur_h) > cfg.target_max_dim else 1.0
        new_w = _round_to_multiple(int(round(cur_w * scale)), cfg.patch_multiple)
        new_h = _round_to_multiple(int(round(cur_h * scale)), cfg.patch_multiple)
        if new_w != cur_w or new_h != cur_h:
            working = working.resize((new_w, new_h), Image.Resampling.BICUBIC)
            chain.add_scale(new_w / float(cur_w), new_h / float(cur_h), (new_w, new_h))

        # Deskew with exact inverse rotation matrix
        if cfg.auto_deskew and cfg.min_deskew_angle_deg <= abs(skew_deg) <= cfg.max_deskew_angle_deg:
            working = working.rotate(skew_deg, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
            chain.add_rotation(skew_deg)

        if cfg.denoise_median:
            working = working.filter(ImageFilter.MedianFilter(size=3))
        if cfg.auto_contrast:
            working = ImageOps.autocontrast(working, cutoff=0)

        gray_post = ImageOps.grayscale(working)
        binary_layout = binarize_for_layout(gray_post)

        return PreprocessedDocument(
            original_raw_rgb=raw_rgb,
            original_oriented_rgb=oriented_rgb,
            enhanced_rgb=working,
            binary_for_layout=binary_layout,
            transform_chain=chain,
            quality=quality,
        )
