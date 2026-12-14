# B04.26 — laboratory table intelligence (review layer)
PR #65 merged at aa7bdd3297b42005b2e88073fc1411fe6982eb18 and all five CI categories passed. Ten additional user-supplied investigation-chart photos were visually inspected as structural development references. No images, identifiers, exact values or dates from those photographs are committed. Actual OCR on the photos is not measured.
 
Observed formats: complete haemogram, RFT, LFT, coagulation, thyroid, cardiac, urine and ABG charts; repeated dates, time rows, printed reference ranges, overwritten and circled values, unfilled cells, marginal writing, curved grids, and partially occluded charts/overlaid printouts.

## API
dsa.lab_table_review.review_table requires the existing authorized principal and encounter, server-owned prepared Sources and corresponding evidence, a selected source/page/derivative hash, reviewer-attested normalized rectangular grid edges, panel type, optional reference range column and time row, and optional occlusion boxes. It rebuilds the existing transcript and enforces its quarantine/missing-result state. Coordinates are in displayed source space; original evidence remains unchanged. Grid dimensions and occlusion count are bounded. 
- Every OCR candidate is assigned only to a single containing cell; boundary-crossing rows are retained as unassigned. No splitting a merged OCR line into guessed values.
- Date/time strings and test labels are retained as written. Repeated date columns remain distinct. Missing years, malformed dates and ambiguous dates must be reviewed; no date normalization or calendar inference.
- Reference ranges are separate from result cells; no unit inference, numerical conversion, normal-range interpretation or automatically corrected decimals. Exact lexical numeric strings are hints, not clinical values. Qualitative entries remain text.
- Multiple candidates, occluded cells and flagged rows receive distinct review states. No recognized text does not mean a confirmed blank, zero or normal result.
- The transcript digest and candidate row IDs permit lookup of the original source anchors. This module never promotes evidence or creates verified facts, and never authorizes final export.

## Tests and gaps
Nine new regression methods cover date/range separation, empty cells, occlusions, merged lines, competing readings, ambiguous decimals, ABG time rows, qualitative text, invalid geometry/derivative, cross-patient quarantine, missing results, and revoked sessions. CI pending. The current rectangular grid requires explicit reviewer-confirmed boundaries, not automatic detection. It does not handle curved tables reliably, automatically identify crossed-out values or detect physical occlusions from pixels. It is not wired into the OCR transport or final discharge template. Automatic grid geometry, actual recognition and structural accuracy benchmarks, and clinician review remain required.
B04.27 abbreviation/symbol review and B04.28 specialty extraction are next. B04 remains blocked; B05–B11 locked. No paid services, new provider or clinical release.
