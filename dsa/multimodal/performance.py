"""Local inference tiling, token budgeting, atomic cache, and profiling (Pillow + stdlib only)."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import time
import tracemalloc
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

from PIL import Image

T = TypeVar("T")


@dataclass(frozen=True)
class HardwareProfile:
    name: str
    vram_gb: int
    recommended_vlm: str
    recommended_quant: str
    max_image_pixels: int
    patch_size: int = 28
    max_tiles_per_page: int = 4


HARDWARE_PROFILES: Dict[str, HardwareProfile] = {
    "edge_8gb": HardwareProfile("edge_8gb", 8, "PaddleOCR-VL-1.6 (Apache 2.0) + Qwen3.5-4B (Apache 2.0)", "Q4_K_M", 1024 * 1280, 28, 2),
    "workstation_16gb": HardwareProfile("workstation_16gb", 16, "PaddleOCR-VL-1.6 (Apache 2.0) + Qwen3.5-9B (Apache 2.0)", "Q6_K", 1568 * 2044, 28, 4),
    "hospital_server_24gb": HardwareProfile("hospital_server_24gb", 24, "olmOCR-2 (Apache 2.0) + Qwen3.5-35B-A3B / Gemma4-27B (Apache 2.0)", "Q4_K_M / FP8", 2044 * 2576, 28, 6),
}


@dataclass(frozen=True)
class ImageTile:
    tile_index: int
    bbox_px: Tuple[int, int, int, int]
    image_rgb: Image.Image
    estimated_vision_tokens: int


def estimate_vision_tokens(width: int, height: int, patch_size: int = 28) -> int:
    if width <= 0 or height <= 0 or patch_size <= 0:
        raise ValueError("Image and patch dimensions must be positive")
    return max(1, math.ceil(width / patch_size)) * max(1, math.ceil(height / patch_size))


def generate_overlapping_tiles(
    image: Image.Image,
    max_tile_height: int = 1120,
    overlap_px: int = 112,
    patch_size: int = 28,
) -> List[ImageTile]:
    rgb = image.convert("RGB")
    w, h = rgb.size
    if h <= max_tile_height:
        return [ImageTile(0, (0, 0, w, h), rgb, estimate_vision_tokens(w, h, patch_size))]
    tiles: List[ImageTile] = []
    stride = max(patch_size, max_tile_height - overlap_px)
    y = 0
    idx = 0
    while y < h:
        y2 = min(h, y + max_tile_height)
        crop = rgb.crop((0, y, w, y2))
        tiles.append(ImageTile(idx, (0, y, w, y2), crop, estimate_vision_tokens(w, y2 - y, patch_size)))
        if y2 >= h:
            break
        y += stride
        idx += 1
    return tiles


class LocalExtractionCache:
    """Atomic write-then-replace LRU JSON cache resilient to interrupted writes."""

    def __init__(self, cache_dir: Path, max_entries: int = 256) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_entries = max_entries

    def _entry_path(self, key: str) -> Path:
        safe = "".join(c for c in key if c.isalnum() or c in ("_", "-"))[:96]
        if not safe:
            raise ValueError("Invalid cache key")
        return self.cache_dir / f"{safe}.json"

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        path = self._entry_path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Corrupt/interrupted file is never trusted
            return None
        path.touch()
        return data

    def put(self, key: str, payload: Dict[str, Any]) -> None:
        path = self._entry_path(key)
        tmp = path.with_suffix(".tmp")
        serialized = json.dumps(payload, indent=2, allow_nan=False)
        try:
            tmp.write_text(serialized, encoding="utf-8")
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

        entries = sorted(self.cache_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        while len(entries) > self.max_entries:
            entries.pop(0).unlink(missing_ok=True)


@dataclass(frozen=True)
class ProfileResult:
    wall_time_ms: float
    peak_memory_kb: float
    result: Any


def profile_call(fn: Callable[..., T], *args: Any, **kwargs: Any) -> ProfileResult:
    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        out = fn(*args, **kwargs)
    finally:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    return ProfileResult(round(elapsed_ms, 2), round(peak_bytes / 1024.0, 2), out)
