# B04.23 hospital-form layout review
Development requirements were derived from ten user-supplied photographs of hospital-format sheets, declared fictional by the user. No source images, patient/staff identifiers, actual numbers, exact dates, signatures, logos or extracted case narratives are stored in GitHub. Treat them as observed development references, never independent held-out validation. No Florence inference was performed on these photographs.

## Observed document types
- Printed admission record with separate registration/admission metadata, diagnosis and disposition boxes.
- Obstetric initial assessment, menstrual/obstetric history, general and local examination and provisional diagnosis sections.
- Operative report with indication, operation, operative findings and procedure narrative.
- Investigation chart with handwritten values, units, abbreviations, multiple columns and outside investigations.
- Daily progress record with date/time, progress and plan columns and marginal notes.
- General medicine assessment and continuation history.

Observed challenges: adjacent pages visible, sloping/curved sheets, bleed-through, shadows, mixed print/handwriting, abbreviation and sign notation, and apparent conflicting procedure statements. Printed form headings are not proof that a corresponding field is filled. Do not infer discharge status from unchecked boxes or assign an undated laboratory value to a nearby date. Do not merge pages on resemblance, name or layout alone.

## Implementation
dsa.form_layout.analyze_forms uses the existing authorized build_transcript and its source/encounter/geometry validation. It accepts only server-owned prepared Source and associated existing evidence. A closed vocabulary of five exact recognized header families provides unverified form hints; competing headers or missing results remain unknown. It marks recognized section headings and conservative overlapping preceding-section hints, maps original anchors to displayed orientation, and identifies a tentative separator between explicitly recognized progress and plan headers. Crossing rows remain ambiguous. This is geometry-based review assistance, not detected physical ruled-line segmentation, checkbox recognition or a new OCR model. Explicit bilateral tubectomy done/not-done phrases surface potential discrepancies without resolving occurrence, timing, intent or identity. Original transcription and evidence remain unchanged. Output contains no new clinical facts, approvals or exports. Source quality warnings are passed through, not new pixel-quality diagnoses.

Nine synthetic regression methods cover five header families, competing headers, column ambiguity, explicit contradictory statements, no inference from planned procedure, missing page, mixed-patient quarantine, unchanged evidence, and revoked access. The fixtures contain invented text and images, not the photographs. No tests on the actual ten photographs were executed. This is the first layout-aware proposal stage; perspective rectification with reversible transforms, physical page detection, bleed-through/lighting handling, complex laboratory tables and abbreviation review require separate development and measured validation. B04 remains blocked; B05–B11 locked. No paid services, production provider, auto-promotion or release.
