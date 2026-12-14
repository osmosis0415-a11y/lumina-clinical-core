# Lumina MVP — validation index

Tracking issue #92. This index supplements, not replaces, BUILD-GATE-REGISTER.md, ENGINEERING-CHARTER.md and RELEASE-GATES.md.

## Recorded synthetic benchmark baseline

Primary control: https://github.com/osmosis0415-a11y/lumina-clinical-core/actions/runs/49210863007
Dual-pass experiment: https://github.com/osmosis0415-a11y/lumina-clinical-core/actions/runs/49212213507
Earlier fresh benchmark: https://github.com/osmosis0415-a11y/lumina-clinical-core/actions/runs/49204785217 and docs/benchmarks/B04-49204785217.md.

Previously reported results: 57 fictional pages across 7/14/30-day admissions, 283/342 grounded exact rows (82.75%), 47 spatial numerical errors, zero detected critical draft issues and blocked unauthorized export. Blind secondary substitutions: 210/342 grounded exact rows and 120 numerical errors, a regression, not an actual clinical replacement. These numbers are prior engineering evidence, not newly rerun in this planning increment. Archive and verify detailed experiment evidence under issue #83. No claim of clinical LCQI, real handwriting accuracy or time savings.

## Validation matrix for vertical MVP

- B04: reproducible recognition, source hashes and anchors, abstention, no unauthorized promotion; assess secondary alternatives against primary and held-out references.
- B05: scoped authorization, encrypted storage and backups, recovery, tamper resistance, retention, scalability and threat review.
- B06: repeat requests, interrupted jobs, concurrent writes, replay, tenant isolation and conflict adjudication.
- B07: smartphone capture, offline interruption and recovery, clear review state, no hidden data loss.
- B08: approved template fidelity, dates and numbers preserved, evidence-linked draft, exact-version approval, blocked unapproved export.
- B09–B11: reproducible package, independent Android/iOS and clinical tests, frozen fixtures, failure report, founder signoff for fictional alpha only.

## Evidence discipline

Record exact commit, model/digest, configuration, fixtures, commands, results, latency, reviewer, limitations and gate decision. Distinguish committed, CI-tested, model-inference-tested and independently verified. No new gate acceptance from planning. Clinical release requires additional hospital authorization and independent validation per release gates; no real records during BUILD.
