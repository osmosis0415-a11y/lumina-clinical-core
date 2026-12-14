# Lumina MVP — delivery and assignments

Tracking issue #92. BUILD only. See SYSTEM-DESIGN.md, VALIDATION.md and BUILD-GATE-REGISTER.md. Existing gate order and founder merge authority unchanged. GPT uses authorized architecture/coordination branches only; inactive branches remain deferred. Do not infer new co-founder agent permissions from this plan. Coordinate through issues and PRs before each change.

## One vertical delivery sequence

| Gate | Smallest eligible increment |
|---|---|
| B01–B03 | Accepted synthetic foundations; reuse, do not rewrite |
| B04 active | Stabilize primary OCR, selective reread/abstention; independent handwriting evidence as required |
| B05 locked | Secure, scalable single-host SQLite persistence and authorization, key lifecycle, recovery |
| B06 locked | Thin server facade over existing engine, durable jobs, transactional replay |
| B07 locked | Four mobile views: Patients, Capture, Review, Discharge |
| B08 locked | One approved department template, source-linked PDF and approval-bound export |
| B09 locked | Reproducible local fictional demo and Android/iOS PWA packaging; approved HTTPS backend |
| B10 locked | Independent device and clinical evaluation with frozen cases and adverse tests |
| B11 locked | Founder acceptance of fictional-only internal alpha |

Do not implement locked gates just to accelerate the demo. Use the existing local CLI benchmark as the current vertical proof harness.

## Immediate task

Owner GPT/founder, issue #83. Archive and analyze dual-pass benchmark failure; test conservative numeric-region selection and abstention without reference-label leakage. Preserve primary candidates, cap work, report harmful alternatives and useful ones separately. Compare frozen 57-page synthetic fixtures. Do not promote alternatives automatically or claim real handwriting performance. Obtain required independent evaluation before B04 acceptance. Then tackle B05; no parallel competing backend.

## Working definition of done

Every increment: current main, assigned issue, authorized branch, bounded change, positive/negative regression tests, actual CI evidence, reviewer/limitations and rollback reference; founder merges after applicable checks. No invented test results. No paid activation or real patient data. Defer advanced features rather than weaken validation.
