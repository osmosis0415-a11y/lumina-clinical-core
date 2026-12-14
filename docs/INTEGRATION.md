# Lumina Clinical — Integration, Application & QA Layer

**Owner:** Antigravity · **Branch:** `feature/antigravity-integration` · **Baseline:** `main` · **Stage:** BUILD ONLY (clinical release permanently blocked)

> **Motto:** Photograph once. Understand accurately. Write professionally. Verify before release.

## Scope & Ownership Compliance
Per `docs/COORDINATION.md`, this branch strictly owns the dashboard, local workbench UI, API server/client, security boundary, and integration/UI test suites. No files owned by GPT (`dsa/benchmark.py`, `dsa/quality_gate.py`, `contracts/*`), Claude (`dsa/evidence_ledger.py`), or Gemini Neon (`dsa/local_vision.py`, `dsa/image_preparation.py`, `dsa/batch_capture.py`) were modified.

## Implemented Components

### 1. Contract Bridge (`integration/contract_bridge.py`)
- Loads and enforces `contracts/extraction-v1.schema.json` with zero external dependencies.
- Wraps `dsa.local_vision` outputs into contract-valid `extraction-v1` payloads, normalizing empty-string `region` / `date_as_written` to `null` (`None`) and unconditionally enforcing `status = "UNVERIFIED"` (bridges GitHub Issue #3 cleanly until Neon updates `dsa/local_vision.py`).
- Runs local `dsa.image_preparation.prepare` while preserving `original_sha256` and heuristic warnings (`LOW_RESOLUTION`, `DARK_IMAGE`, `LOW_CONTRAST`).
- Enforces mandatory human verification (`promote_candidate`): requires a named reviewer, explicit encounter identity confirmation, non-empty source region, and reviewer-confirmed ISO date (never auto-converts `date_as_written`). Mismatched encounters are quarantined (`QUARANTINED_IDENTITY_MISMATCH`) instead of admitted.
- Generates evidence-linked `DRAFT_ONLY` packets via `dsa.evidence_ledger.draft_packet` with `final_export_allowed = False` and `clinical_release_allowed = False`.

### 2. Single-Session Auth, Firebase Spark Adapter & Audit (`integration/auth_session.py`)
- **One active session per user:** starting a new session immediately revokes any prior session token; verified in constant time via `hmac.compare_digest` with configurable TTL.
- **Deny-by-default RBAC & tenant isolation:** checks active session, role permission (`resident`, `treating_clinician`, `auditor`), institution match, and encounter assignment.
- **Firebase Spark compatibility:** `validate_firebase_spark_claims` validates verified single-project Firebase ID token claims (`aud`, `iss`, `email_verified`, `exp`, `iat`, `sub`, `institution`, `roles`) and rejects any clinical/patient data keys inside Firebase claims. Firebase is identity-only, never clinical storage.
- **Hash-chained audit trail:** `HashChainedAuditLog` appends SHA-256 linked records containing only opaque actor/encounter IDs and hashes; rejects any clinical values or non-allowlisted detail keys.

### 3. Loopback-Only Local Server & API Client (`integration/local_server.py`, `integration/api_client.py`, `integration/security_headers.py`)
- **Loopback enforcement:** server refuses non-loopback bind hosts (`0.0.0.0`, LAN IPs); client refuses non-loopback URLs and disables HTTP proxies and HTTP redirects (`ProxyHandler({})`, `_NoRedirectHandler`).
- **Defensive HTTP headers:** `Content-Security-Policy: default-src 'none'; ...`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store, max-age=0`, `Permissions-Policy`.
- **CSRF protection:** rejects cross-origin `Origin` headers on state-changing requests.
- **Reviewer identity integrity:** `/api/v1/encounters/<id>/verify` derives `verified_by` strictly from the authenticated server-side session token.
- **Hard export block:** `POST /api/v1/encounters/<id>/export` unconditionally returns HTTP 403 `EXPORT_BLOCKED` and logs the refusal in the audit chain.

### 4. Responsive Offline-First Interfaces (`benchmark-dashboard.html`, `clinical-workbench.html`)
- Mobile, tablet, and desktop responsive layouts with zero external CDNs, zero external network requests, strict CSP meta tags, and zero `innerHTML` / `eval` / `localStorage` usage.
- `benchmark-dashboard.html`: validates `schema: 1` benchmark JSON runs locally, computes and surfaces **Estimated Precision** alongside **Exact Match** to highlight unexpected/fabricated predictions (Issue #2), warns on mismatched `reference_hash` groups, and provides a 9-dimension **Provisional LCQI Gate Calculator** matching `dsa/quality_gate.py`.
- `clinical-workbench.html`: end-to-end local verification workflow (single-session sign-in -> encounter selection -> photo capture/preparation with warnings -> side-by-side UNVERIFIED candidate promotion or wrong-patient quarantine -> evidence-linked `DRAFT_ONLY` view with disabled export).

## Run Locally (Synthetic Data Only)

```sh
# Run full unit, integration, security, E2E API, and UI test suite
python -m unittest discover -s tests -p 'test_*.py' -v

# Start local loopback-only workbench & dashboard server (synthetic demo accounts)
python -m integration.local_server --host 127.0.0.1 --port 8765
# Open http://127.0.0.1:8765/          (Clinical Verification Workbench)
# Open http://127.0.0.1:8765/dashboard (Offline Benchmark & LCQI Dashboard)
```

## Task Record

| ID | Owner | Branch | Scope & Acceptance Criteria | Dependencies | Actual Test Evidence | Blockers |
|---|---|---|---|---|---|---|
| AGI-1 | Antigravity | `feature/antigravity-integration` | Extraction-v1 contract validator, `local_vision` bridge (Issue #3), image prep + human promotion + identity quarantine | `contracts/extraction-v1.schema.json`, `dsa/image_preparation.py`, `dsa/evidence_ledger.py` | `tests/test_integration_contracts.py` (8/8 pass) | Awaiting Neon fix on Issue #3 and GPT/Claude/Neon agreement on Issue #4 |
| AGI-2 | Antigravity | `feature/antigravity-integration` | Single active session per user, deny-by-default RBAC/tenant isolation, Firebase Spark claim validator, hash-chained zero-PHI audit log | None | `tests/test_integration_security.py` (9/9 pass) | Cryptographic JWKS signature verification & persistent encrypted storage deferred to pilot hardening (founder decision) |
| AGI-3 | Antigravity | `feature/antigravity-integration` | Loopback-only HTTP server, security headers, CSRF checks, permanent export block, proxy/redirect-disabled Python API client | AGI-1, AGI-2 | `tests/test_integration_api_e2e.py` (4/4 live loopback E2E pass) | None |
| AGI-4 | Antigravity | `feature/antigravity-integration` | Responsive mobile/tablet/desktop offline `benchmark-dashboard.html` (with precision/hallucination visibility & LCQI gate) and `clinical-workbench.html` | AGI-3 | `tests/test_dashboard_ui.py` (3/3 pass, incl. Node.js logic parity against `dsa.benchmark` & `dsa.quality_gate`) | None |
| AGI-5 | Antigravity | `feature/antigravity-integration` | Full regression + cross-branch merge compatibility dry-run with Claude PR #1 (`feature/claude-clinical-engine`) | PR #1 | Baseline + Antigravity: **51/51 pass** (Python 3.12.10, Pillow); Dry-run merged with PR #1: **97/97 pass** (zero file conflicts) | None |
| AGI-6 | Antigravity | `feature/antigravity-integration` | Coordination documentation, honest limitation reporting, draft PR targeting `main` (no merge/deploy) | AGI-1..5 | `docs/INTEGRATION.md` | Founder review & approval required before merge |
| AGI-7 | Antigravity | `feature/antigravity-integration` | Phase A1 multimodal integration adapter (`integration/multimodal_adapter.py`), quarantine propagation, and strict Fixture CQI vs Clinical LCQI separation | `feature/neon-multimodal-intelligence` | `tests/test_integration_multimodal_adapter.py` (4/4 pass); 3-branch merge dry-run (`neon` + `claude` + `antigravity`) verified | Awaiting review & approval of Draft PRs #1, #5, and Phase A1 Neon PR |

## Cross-Branch Compatibility Notes
- **PR #1 (`feature/claude-clinical-engine`):** Zero overlapping files; dry-run merged suite passes 97/97 tests. After PR #1 merges, `integration/contract_bridge.py` can optionally invoke `dsa.clinical_engine.run` and `dsa.approval.approve` for multi-section drafting and treating-clinician document-hash sign-off.
- **Issue #2 (`dsa/benchmark.py`):** `benchmark-dashboard.html` already computes and surfaces estimated precision and unexpected-prediction badges so fabricated facts are visually flagged even before GPT updates the scorer schema.
- **Issue #3 (`dsa/local_vision.py`):** `integration/contract_bridge.wrap_vision_output` normalizes empty strings to `null` and wraps `source_sha256` + `encounter_id` cleanly; once Neon updates `dsa/local_vision.py`, both formats remain seamlessly supported.

## NOT MEASURED (Do Not Treat Synthetic CI as Clinical Validity)
- Frozen Medicine (10-page) and OBG (9-page) reference benchmark evaluation: **NOT MEASURED** (requires institution-authorized local vault and running local vision model).
- LCQI score, real-image critical error rate, documentation time reduction, and median manual review time: **NOT MEASURED**.
- External app integration (DischargeDesk, Surgery Ward Board, LuminaDox): **NOT AUTHORIZED / DEFERRED**.
- Clinical export and public deployment: **PERMANENTLY BLOCKED (BUILD STAGE)**.
