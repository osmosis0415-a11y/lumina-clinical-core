# B04.21 — permanent measured-output regression replay
PRs #60 and #61 merged and all five CI categories passed. Targeted reread workflow has not been dispatched as of creation of this change.

The full B04.17 synthetic development artifact from run 49190191330 was downloaded, and the archive SHA256 verified:
557958b513c294633405ece80d588a68a225d189c3d9c11c445986fcc87855dc.
Source commit 93f949cd81722f509808707eef1fb33f3217e963.
The original archive expires on 17 December 2026, 01:20:08 UTC.

The permanent fixture tests/fixtures/b04-e2e-49190191330.json.zlib.b64 contains a lossless projection of the three actual result files: all 57 source IDs and hashes, statuses, all 342 raw prediction texts and bounding boxes, original promotion/rejection counts and critical issue counts. References are regenerated from the existing synthetic fixture generator and original source hashes are checked before replay. No real patient data, credentials, model weights, or fabricated recognition results. Base64 encodes zlib-compressed canonical JSON (35,506 uncompressed bytes); verified Git blob e3f9d415d3518a5b9d11743f5596cae7661d41c1. Uncompressed SHA256 1aa3d85d33874fafe3eca42e198fe6bc148c2e62dcae716f2cfff5e2a157de86. This is a projection, not a complete artifact archive.

Use python -m unittest discover -s tests -p test_archived_discharge_replay.py -v. The normal clinical foundation CI also runs it. No model download, paid inference, extra hosted service, or manual Actions dispatch needed for replay. Generated source hashes bind the original predictions; the existing source review, deterministic dual extraction, scripted exact grounded oracle, persistent promotion/restarts, discharge drafting and claim verification run again. Replay does not exercise actual model inference, model token metering, or independent reviewer behavior.

Acceptance assertions: unchanged 283/342 exact and grounded; original 47 spatial numerical errors; original 45/9, 74/22, 164/28 promoted/rejected; zero critical draft findings after PR #59; persistent blocked readiness and no export/unauthorized approval in all three cases. The 30-day undated potassium discrepancy must still be visible. These assertions are requirements, not observed results until CI passes. The fixture may not be silently refreshed to make tests green. A new recognition benchmark must have separate provenance.

B04 remains blocked by actual handwriting validation, numerical recognition quality, and unresolved safety requirements. No B05 unlock, clinical release, or claims of real-world accuracy. Founder retains merge authority.
