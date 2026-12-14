# B04.24 — investigation-chart review, development references

Ten supplied ward-style photographs were inspected as development references only.
Their original image files, names, identifiers, dates, exact clinical values,
hospital branding, and extracted patient histories are not committed or used in
remote inference. Treat the source photographs as potentially identifiable;
keep them local. No consent or independent annotation has been attested for this
batch. These are not a held-out evaluation cohort.

## Coverage derived from the observed layouts
- Older general-medicine booklet and newer investigation-chart template.
- Multi-date CBC, RFT, LFT, coagulation, electrolyte, urine, thyroid and other lab panels.
- Attached machine ABG slip, overlapping separate ABG chart, repeated same-day ABG sampling.
- Curved pages, shadows, partial occlusion, overwritten and circled values, marginal annotations.
- Repeated observations across different pages; different patient identities across batch.
- Empty cells, date headers with incomplete years, and printed normal ranges.
- JPEG-named uploads whose actual encoded format is WebP; exercise content sniffing
  and explicit unsupported-media errors or local normalization before OCR.

## Delivered in this branch
dsa.investigation_table_review.analyze_investigation_tables wraps the existing
authorized, source-bound transcript. The experimental helper associates isolated
OCR tokens with exact panel headings, explicit date labels, row-label geometry and
date-column geometry. It preserves raw strings and source row IDs, leaves blank
cells absent, retains competing cell values, separates repeated ABG date columns,
and refuses batch proposals on an identity quarantine. No value, date, year,
unit, specimen, identity or clinical diagnosis is verified. The helper does not
alter the existing workflow, automatically reconcile duplicates, or authorize exports.
Ten synthetic regression methods exercise these constraints.

## Local evaluation still required
1. Confirm fictional-only/consent status; do not place original images in a Git
   checkout or remote inference environment. For development only, use locally
   redacted copies with all identifiers, logos, and hidden EXIF removed.
2. Create independent cell-level references with panel, date/time as written,
   test label, value, unit as written, source page and bounding box. Label
   occluded/illegible/overwritten cells as uncertain instead of guessing.
3. Run the local recognition stack; measure exact cell value, date binding,
   panel binding, numeric error, abstention and false assignment rates separately.
   Include separate ABG sample identities and repeated observation conflicts.
4. Add independently generated, consented held-out images using B04.22; these
   development references cannot be counted as held-out samples.

Limitations: current geometry helper assumes separately localized OCR tokens,
one vertically separated panel at a time, and explicit date headers. Side-by-side
panels abstain when headings overlap; partially occluded panels, split or combined
tokens, printed slips, corrected values, perspective distortion and actual table
grid detection require further development. No raw-image recognition benchmark
was executed in this change. Existing B04/B05+ release gates remain unchanged.
No paid services or production inference are added.
