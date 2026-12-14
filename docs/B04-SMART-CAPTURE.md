# B04.24–25 Smart Capture (experimental)
PR #64 merged at 8e54fb6bed43200aa135616406e0c60fbde697b3; all five CI categories passed, foundation run 49193860188: 403 tests, 402 passed, one conditional skip.

The supplied ten hospital-format photographs informed the requirements visually. No original photographs, identifiers or patient content are committed. The new tests use invented image geometry only.

## Implemented
- inspect_capture validates the authorized prepared photographic Source, derivative hash and dimensions, then proposes four normalized corners for a bright paper region against a darker background. The bounded 256-pixel thumbnail heuristic abstains on clipped, blank, weakly rectangular or undersized regions. It does not guarantee a single physical page or distinguish overlapping sheets.
- preview_capture requires explicit corner attestation. Four ordered convex corners and a minimum area, stable homography and pixel/byte bounds are enforced. Pillow bicubic perspective sampling creates a separate PNG preview. The original image and established OCR derivative remain immutable. No automatic cropping or route changes.
- Optional shadow preview uses a local blurred-background subtraction. It may alter faint marks, so is for side-by-side review, not replacement of original evidence. It is not validated shadow removal or reverse-side writing suppression.
- original_polygon maps a preview box through the confirmed quadrilateral and existing EXIF orientation back into encoded-original coordinates for review. No production anchor or clinical fact is created; the caller must retain the exact preview/corners pairing. Existing clinical evidence remains on the original source coordinate contract.
- Authorized encounter and derivative binding checks, explicit no-promotion/no-export states. No network, model call, paid dependency, or actual patient data.

## Tests and limitations
Eight new synthetic regression methods cover corner mapping, invalid geometry, conservative suggestion/abstention, explicit confirmation, preservation of original source bytes, optional shadow preview, EXIF orientation mapping, source scope/hash tampering and revoked sessions. Actual inference and capture-quality measurements on the uploaded photographs have not been executed. No new accuracy claim.

Page curvature/dewarping, reliable adjacent-page separation, bleed-through suppression, multi-page preview provenance and integration of alternative image transformations into the OCR/evidence pipeline remain outstanding. Next B04.26 investigation table review; B04.27 abbreviation and symbol review; B04.28 specialty extraction. Independent handwriting validation remains mandatory; B04 acceptance and B05 onward remain locked. Founder retains merge authority.
