# B04.22 — volunteer handwriting collection
No real patient material. This is an offline model-development and validation preparation tool, not a clinical pilot. No live data, hospital identifiers, real signatures, stamps or patient photographs. Consent must be obtained by a human coordinator; software cannot prove consent or independent review. Keep completed images, annotations and participant identity mapping outside GitHub, connected cloud folders and external inference services. Use protected local storage.

## Fixed cohort
12 volunteer writers, 6 pages each: 72 total. W01–W02: 12 development pages. W03–W12: 60 held-out pages from 10 writers. Each writer contributes 2 natural cursive, 1 mixed typed/handwritten, 1 table, 1 mildly degraded, and 1 blank page. This is a proposed coverage floor, not a statistical power or release threshold. The prompts are fictional documentation examples, not clinical recommendations. Allow natural abbreviations and wording; label only what is visible. Do not use the prompt as the reference.

## Generate assignment plan
From the local repository (existing Pillow and JSON schema dependencies), run:
    python -m dsa.handwriting_collection plan /private/location/collection-plan.json
Share only each writer's assigned prompts. Keep held-out images and labels inaccessible to model developers until the frozen evaluation; do not train/tune on them. Preserve the assignment IDs. Photograph/scan each fictional page, normalize orientation, save PNG under the assigned filename, maximum 12 MiB and 24 MP. Blank pages must be independently captured, not copies. Put files in a private collection directory outside any Git worktree.

## Independent transcriptions
Two separate annotators independently inspect the image (not the assignment prompt or model output). Use separate role-specific pseudonyms, and keep writers out of reviewer pools. For each PNG, produce S01-01.a.json and S01-01.b.json with the following exact shape (illustrative):
    {"version":1,"sample_id":"S01-01","image_sha256":"<actual image SHA256>","annotator":"R-A","role":"transcriber_a","fictional_only":true,"rows":[{"text":"Hb 8.4 g/dL","bbox":[0.1,0.2,0.5,0.3]}]}
The B file uses a different pseudonym and role transcriber_b. Coordinates are normalized [left,top,right,bottom] on the original normalized PNG. Retain visible spelling, punctuation, decimals and units. No guessing illegible words; explicitly mark unreadable spans following the validation protocol. Completely blank pages use rows: []. Each annotation is frozen before sharing it with the adjudicator. Use sha256sum on Linux or an equivalent local hashing utility.

## Adjudicate
A third independent reviewer compares both transcriptions to the original PNG. The S01-01.adjudicated.json file uses the same fields with role adjudicator and another pseudonym, plus annotation_a_sha256 and annotation_b_sha256 (the exact SHA256 of each independently completed JSON file) and resolution_note. Require a note if either annotation differs from the final rows. Keep the original files. Reviewer pseudonyms cannot overlap across roles or with any writer in the cohort. These checks enforce declared role separation, not actual identity or independence.

## Freeze and evaluate
    python -m dsa.handwriting_collection assemble /private/collection --attest-fictional-consent
Only a coordinator who actually confirmed consent and fictional-only content should use this flag. Assembly refuses missing files, altered image/annotation bindings, duplicated images, role overlap and existing freeze outputs. It creates manifest.json and collection-audit.json locally and prints manifest SHA256/coverage. The audit retains annotation hashes, not participant names. Keep the exact original annotations, consent records and frozen digest separately. Do not publish them. If assembly is interrupted after a freeze file is created, retain the incomplete directory for review and use a new private directory for a separately documented freeze; do not overwrite a completed dataset.

Then follow docs/B04-HANDWRITING-VALIDATION.md freeze -> blind recognition -> scoring. The evaluator receives only assigned PNGs and blind plan, never the references. No real patient data or external inference. Actual human collection, independent scoring/review, and model evaluation remain outstanding. B04 and later gates cannot be unlocked by this tooling or by generated test fixtures.
