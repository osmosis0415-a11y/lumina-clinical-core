# B04 — Vision and extraction
Owner GPT; separate engineering verification pass and mandatory CI. Claude unavailable; no independent review claimed. Implementation starts only after B03 closure merges. Synthetic data only. Existing image preparation, quality gate, batch capture, local vision adapter, evidence-v2 contracts and gateway are the baseline: inspect and reuse before adding code.

## First increment
Audit existing adapters and identify missing camera/PDF ingestion boundaries. Add bounded source validation, source SHA-256 and page count, image orientation/quality checks, evidence anchor coordinate mapping and deterministic synthetic fixtures. Reject unsupported or excessive input; preserve original documents and distinguish transformed pixels from original-source anchors. No real patient material.

## Subsequent increments
Provider-neutral multimodal extraction adapter, strict schema validation, abstention for unreadable or ambiguous content, wrong-patient quarantine, multi-page laboratory PDF fixtures and source-linked clinician review. Model transport mocked until founder approves a provider, budget and data safeguards. No automatic provider fallback or paid escalation. Evaluate exact transcription and field-level evidence alignment against independently labeled synthetic fixtures; real handwriting accuracy NOT MEASURED. B04 acceptance requires reproducible inference with an approved provider or local model, positive/negative tests and recorded review; mock transport alone is not live inference evidence.
