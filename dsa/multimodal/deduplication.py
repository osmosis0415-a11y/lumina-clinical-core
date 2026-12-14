"""Context-scoped clinical document deduplication (SHA-256 + perceptual hashes + text shingles).

Correction #3:
- Strictly scopes duplicate & re-photograph detection to (institution_id, encounter_id).
- Prevents cross-patient or cross-institution document collisions and metadata leakage.
- Supports transactional rollback if downstream processing is interrupted mid-document.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import re
from typing import Dict, Optional, Set, Tuple

from PIL import Image, ImageOps

from dsa.multimodal.schema import DeduplicationInfo, DuplicateStatus


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_image_sha256(image: Image.Image) -> str:
    return hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()


def compute_dhash(image: Image.Image, hash_size: int = 8) -> int:
    gray = ImageOps.grayscale(image).resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    px = gray.tobytes()
    stride = hash_size + 1
    value = 0
    for y in range(hash_size):
        row = y * stride
        for x in range(hash_size):
            value = (value << 1) | (1 if px[row + x + 1] > px[row + x] else 0)
    return value


def _dct_1d(vec: list[float], out_len: int) -> list[float]:
    n = len(vec)
    factor = math.pi / float(n)
    res = []
    for k in range(out_len):
        s = 0.0
        for i, v in enumerate(vec):
            s += v * math.cos((i + 0.5) * k * factor)
        res.append(s)
    return res


def compute_phash(image: Image.Image, hash_size: int = 8, highfreq_factor: int = 4) -> int:
    """Pure-Python 64-bit 2D-DCT perceptual hash using Pillow only."""
    img_size = hash_size * highfreq_factor
    gray = ImageOps.grayscale(image).resize((img_size, img_size), Image.Resampling.BILINEAR)
    px = gray.tobytes()
    rows_dct = [
        _dct_1d([float(px[r * img_size + c]) for c in range(img_size)], hash_size)
        for r in range(img_size)
    ]
    low_vals: list[float] = []
    for c in range(hash_size):
        col = [rows_dct[r][c] for r in range(img_size)]
        col_dct = _dct_1d(col, hash_size)
        low_vals.extend(col_dct)

    ac = sorted(low_vals[1:])
    median = ac[len(ac) // 2] if ac else 0.0
    value = 0
    for v in low_vals:
        value = (value << 1) | (1 if v > median else 0)
    return value


def hamming_distance_64(h1: int, h2: int) -> int:
    return (h1 ^ h2).bit_count()


def rotated_phashes(image: Image.Image) -> Tuple[int, int, int, int]:
    return (
        compute_phash(image),
        compute_phash(image.transpose(Image.Transpose.ROTATE_90)),
        compute_phash(image.transpose(Image.Transpose.ROTATE_180)),
        compute_phash(image.transpose(Image.Transpose.ROTATE_270)),
    )


def text_shingles(text: str, k: int = 3) -> Set[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        return set()
    if len(tokens) < k:
        return {" ".join(tokens)}
    return {" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def jaccard_similarity(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return float(len(a & b) / union) if union > 0 else 0.0


@dataclass
class IndexedDocumentFingerprint:
    institution_id: str
    encounter_id: str
    document_id: str
    sha256: str
    phash_hex: str
    phash_int: int
    dhash_int: int
    shingles: Set[str] = field(default_factory=set)


class DocumentDeduplicator:
    """Context-isolated deduplicator keyed strictly by (institution_id, encounter_id)."""

    def __init__(
        self,
        phash_near_dup_max_hamming: int = 12,
        text_near_dup_jaccard: float = 0.72,
        text_partial_overlap_jaccard: float = 0.35,
    ) -> None:
        self.phash_near_dup_max_hamming = phash_near_dup_max_hamming
        self.text_near_dup_jaccard = text_near_dup_jaccard
        self.text_partial_overlap_jaccard = text_partial_overlap_jaccard
        self._scoped_records: Dict[Tuple[str, str], Dict[str, IndexedDocumentFingerprint]] = {}

    def _scope_key(self, institution_id: str, encounter_id: str) -> Tuple[str, str]:
        if not isinstance(institution_id, str) or not institution_id.strip():
            raise ValueError("institution_id required for deduplication scope")
        if not isinstance(encounter_id, str) or not encounter_id.strip():
            raise ValueError("encounter_id required for deduplication scope")
        return (institution_id.strip(), encounter_id.strip())

    def check_and_register(
        self,
        *,
        institution_id: str,
        encounter_id: str,
        document_id: str,
        image: Image.Image,
        extracted_text: str = "",
        raw_bytes: Optional[bytes] = None,
        register: bool = True,
    ) -> DeduplicationInfo:
        scope = self._scope_key(institution_id, encounter_id)
        records = self._scoped_records.setdefault(scope, {})

        sha = compute_sha256_bytes(raw_bytes) if raw_bytes is not None else compute_image_sha256(image)
        rot_p = rotated_phashes(image)
        p0, d0 = rot_p[0], compute_dhash(image)
        p_hex = f"{p0:016x}"
        shingles = text_shingles(extracted_text)

        best_status = DuplicateStatus.UNIQUE
        best_sim = 0.0
        matched_id: Optional[str] = None

        for existing_id, rec in records.items():
            if existing_id == document_id:
                continue
            if rec.sha256 == sha:
                best_status, best_sim, matched_id = DuplicateStatus.EXACT_DUPLICATE, 1.0, existing_id
                break

            min_p_dist = min(hamming_distance_64(rp, rec.phash_int) for rp in rot_p)
            d_dist = hamming_distance_64(d0, rec.dhash_int)
            visual_sim = max(1.0 - (min_p_dist / 64.0), 1.0 - (d_dist / 64.0))
            txt_sim = jaccard_similarity(shingles, rec.shingles) if (shingles and rec.shingles) else 0.0
            combined_sim = max(visual_sim, txt_sim)

            if min_p_dist <= self.phash_near_dup_max_hamming or txt_sim >= self.text_near_dup_jaccard:
                if combined_sim > best_sim:
                    best_status, best_sim, matched_id = DuplicateStatus.NEAR_DUPLICATE_REPHOTO, combined_sim, existing_id
            elif txt_sim >= self.text_partial_overlap_jaccard and best_status == DuplicateStatus.UNIQUE:
                if txt_sim > best_sim:
                    best_status, best_sim, matched_id = DuplicateStatus.PARTIAL_OVERLAP, txt_sim, existing_id

        if register and best_status != DuplicateStatus.EXACT_DUPLICATE:
            records[document_id] = IndexedDocumentFingerprint(
                institution_id=scope[0],
                encounter_id=scope[1],
                document_id=document_id,
                sha256=sha,
                phash_hex=p_hex,
                phash_int=p0,
                dhash_int=d0,
                shingles=shingles,
            )

        return DeduplicationInfo(
            institution_id=scope[0],
            encounter_id=scope[1],
            status=best_status,
            similarity_score=round(float(best_sim), 4),
            matched_document_id=matched_id,
            perceptual_hash=p_hex,
        )

    def update_text_fingerprint(self, *, institution_id: str, encounter_id: str, document_id: str, extracted_text: str) -> None:
        scope = self._scope_key(institution_id, encounter_id)
        records = self._scoped_records.get(scope)
        if records and document_id in records:
            records[document_id].shingles = text_shingles(extracted_text)

    def unregister(self, *, institution_id: str, encounter_id: str, document_id: str) -> None:
        """Remove an uncommitted document fingerprint on interrupted/failed pipeline runs."""
        scope = self._scope_key(institution_id, encounter_id)
        records = self._scoped_records.get(scope)
        if records:
            records.pop(document_id, None)
