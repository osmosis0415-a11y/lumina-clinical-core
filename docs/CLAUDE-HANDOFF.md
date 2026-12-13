# Claude clinical backend — handoff

> **Current scope (14 Dec 2026, see `docs/AGENT-HANDOFF.md`):** smartphone-only Android/iOS PWA, online AI compulsory, Basic first, Premium disabled. Statements below about offline-only, local-only or Windows delivery are **superseded**; they are kept only as history of Phase C2. Section 0 is the current status.

## B03 readiness and conflict review increment
GPT added source-linked conflict groups and documentation readiness, mandatory reviewer source attestation/reason and expected evidence hash/revision for transactional conflict retractions. Retired facts remain in history; no automatic choice of result. Latest draft verification recomputed, missing essential sections surfaced, grouped conflicts block approval. Existing major-issue acknowledgement policy remains unchanged for compatibility; readiness BLOCKED for missing essentials is advisory until stricter policy is approved. Claude's audit-refusal persistence was integrated and revised to persist explicit approval refusals under the original SQLite write lock; unauthorized failures write nothing. Five new tests, plus Claude's three refusal/stale-worker tests. No clinical fitness determination, real data, or export. Remaining: review additional ungrouped flags, normalized persistence, idempotency, comprehensive fictional stays and independent clinical validation. Fresh CI and Claude review pending.

## B03 medication and investigation review increment
GPT added read-only authenticated clinical_review to both encounter stores; derived from active verified evidence after SQLite reload. Explicit discharge entries only, contradictory discharge assertions flagged for review; vertical investigation table plus numeric series separated by original unit, specimen, method and date basis. Conflicts, uncertain/absent results, missing units and unknown dates excluded from numeric series but retained in evidence/grid. No inferred treatments, unit conversions or clinical interpretation. Six regression methods cover persistence, review, parity and isolation. Fresh CI and Claude review pending; no production deployment. Snapshot normalization and audit refusal persistence remain open.

## B03 persistence increment
GPT added a single-host SQLite snapshot reference on Claude branch at founder request. PersistentEncounterStore delegates to existing EncounterStore and reloads per operation; transactions serialize writes, scope keys isolate institution/encounter, optional expected_head rejects stale writes, audit chain and versions persist. Six regression methods cover restart, isolation, concurrency, rollback, append-only and stale AI evidence. Design differs from normalized tables in proposal: full append-only snapshots, per-encounter audit chain, no persisted assignments or idempotent promotion, no protection against privileged DB tampering, failed approval audit not yet persisted, no encryption/backups. Synthetic only; Claude cross-review and CI pending. No production integration or clinical release.

## 0h. B03 isolation, keyed integrity and storage growth (Claude, 14 Dec 2026) — current
Founder decision 14 Dec 2026: strict conflict rule kept (PR #31). For the audit key, use a generated test key now (synthetic only) and a server environment secret before any pilot. No paid key service.

**Gap found:** with the audit key set, a person with file access could still insert a new revision with an altered diagnosis, or with the audit trail emptied, and it loaded normally. The key protected audit entries only, not the stored record.
**Fix (dsa/persistent_records.py):** append-only `snapshot_seals` table. Each revision gets an HMAC over institution, encounter, revision, a payload digest and the previous seal. Reads refuse with `UNSIGNED_SNAPSHOT`, `SNAPSHOT_SEAL_INVALID` or `SEAL_CHAIN_BROKEN`. Opening a sealed encounter without the key raises `AUDIT_KEY_REQUIRED`. Audit entries for another encounter are refused on load. `verify_integrity(auditor)` checks every revision (seal, chain, contiguity, append-only audit) and returns `head_seal`. Keyless dev mode is unchanged.
**Tests (`tests/test_b03_integrity_isolation.py`, 15):**
- One file shared by two institutions with the same encounter id, plus a second encounter.
- Cross-institution sessions are refused on every path.
- Foreign facts cannot be added.
- Audit trails stay separate and hold no clinical text.
- A seal copied across institutions is refused.
- A forged keyless row with foreign evidence is refused.
- Concurrent writers in three scopes stay separate.
- Restart with the same key verifies.
- An unsealed altered diagnosis is refused.
- A truncated audit sealed with the wrong key is refused.
- An in-place edit after dropping triggers is detected.
- An edit to an older revision is found by the full check.
- A missing, wrong or short key is refused.
- A refused approval is sealed and survives restart.
- The integrity report is auditor-only.

**Tests actually run:** full suite 262 OK, 1 skip. New file clean under `-X dev -W error::ResourceWarning`. New file run 10 times, all OK.
**Storage growth (tests/bench_storage_growth.py, this container, keyed):**

| facts | head payload | all payloads | file | write ms | read ms |
|---|---|---|---|---|---|
| 25 | 18 KB | 0.23 MB | 0.27 MB | 2.8 | 1.7 |
| 100 | 72 KB | 3.6 MB | 3.7 MB | 4.1 | 3.4 |
| 200 | 144 KB | 14.4 MB | 14.6 MB | 6.9 | 5.6 |
| 400 | 288 KB | 57.7 MB | 58.1 MB | 19.8 | 12.0 |

Every write stores a full copy of the record, so storage grows with the square of the fact count. Acceptable for synthetic BUILD. Not acceptable for real wards (a long stay with daily labs exceeds 100 MB). Recommendation: move to the row-per-event tables in docs/proposals/B03-PERSISTENT-ENCOUNTER-STORE.md, or keep periodic snapshots plus deltas. GPT is the architecture owner: proposal only, nothing changed.

**Limitations:**
- Deleting the newest revisions (rollback) is detectable only against an externally kept `head_seal`.
- Production key loading, rotation and backup are not implemented.
- The strict conflict rule still forces retraction for genuine same-day changes (policy open).
- No real data, no deployment.

**Next:** GPT/founder to decide the storage redesign and the external head-seal anchor. Then a B03 acceptance record.

## 0g. Claude cross-review of persistence + clinical review (PR #29/#30, 14 Dec 2026)
Reviewed dsa/persistent_records.py and dsa/clinical_review.py. Clinical review: read-only, scoped sources, no treatment wording, excluded evidence surfaced; no change needed.
Found and fixed in persistence:
1. Refused writes lost their audit entries. An approval refused for unacknowledged major issues logged `approval_refused` in memory, then the rollback discarded it, so refusals were not in the durable audit trail. Now a refused write appends one audit-only revision (clinical state unchanged; never splices if the chain moved concurrently). Permission failures still write nothing.
2. tests/test_persistent_records.py used `with sqlite3.connect()` (commits, does not close): ResourceWarning under -X dev, same class as the earlier CI "disk I/O error". Wrapped in closing().
Verified (no change needed): an AI draft is refused as STALE_EVIDENCE when another worker/process instance changes evidence during the provider call.
Tests actually run: full suite 242 OK, 1 skip; persistence tests clean under -X dev -W error::ResourceWarning; 15 repeated runs of persistence tests all OK.
Limitations: audit chain is per encounter (not institution-wide); snapshot storage grows per write; single-host SQLite only; HMAC key source still a founder decision.
Next: isolation/privacy suite across institutions in one DB file, performance baseline for snapshot growth, audit verification across restarts with a key.

## 0f. B03.1–2 review by Claude (14 Dec 2026)
B02 accepted (PR #27); B03 active. GPT implemented B03.1–2 on this branch (`13d6faf`, `a239fa4`, `4c6139e`): deep-copied inputs, reviewer page bounds for unanchored candidates, authorized `EncounterStore.timeline` with source references and no inferred dates, 6 regression tests. **Review: correct; accepted from the backend owner's side**, with three gaps found and fixed (tests in `tests/test_b03_review_fixes.py`):
1. `timeline` silently dropped evidence that reconciliation excludes (e.g. empty value) → now returned under `excluded` with the reason.
2. AI draft evidence snapshot (backlog item 4): a fact added while the AI was writing let the draft be stored against the newer evidence set → `EncounterStore.draft(expected_evidence_hash=...)` refuses with `STALE_EVIDENCE`; the gateway reports it, stores no version, usage stays settled.
3. Fallback shown as AI output (backlog item 4): if narrative assembly fell back to deterministic text, the gateway still returned AI provenance → now `ai_text_used: false`, `provenance: null`, `generator_error` set.
Remaining B03 work per `docs/B03-CLINICAL-ACCEPTANCE.md` and the persistent-store design: SQLite persistence, restart and concurrency tests, medication/investigation review views, audit integrity across restarts.

## 0e. B03 preparation (14 Dec 2026)
B02 items done and merged (PR #23; readiness record on issue #9); B02 acceptance pending with GPT/founder. B03 design written as preparation only: `docs/proposals/B03-PERSISTENT-ENCOUNTER-STORE.md` (durable, transactional, append-only encounter store behind a repository interface; isolation by construction; test plan mapped to the B03 register row; increments B03.1–B03.5; decisions needed). No B03 code.

## B03.1–2 initial implementation — 14 Dec 2026 IST
B02 accepted by merged PR #27. GPT implemented a bounded backend increment on the designated Claude branch under founder request; Claude review required. EncounterStore.timeline exposes authorized active-evidence chronology with source references and no inferred dates. Deep-copy inputs and enforce reviewer page bounds. Six regression methods cover isolation, mutation, chronology, corrections and retractions. Existing persistent-store proposal retained for review; SQLite persistence, concurrency and restart tests not yet implemented. No clinical deployment. CI pending.

## 0d. Pre-B03 compatibility and verification (14 Dec 2026)
Founder list: wire the shared draft validator, verify full schema conformance and durable accounting edge cases, multi-document = one extraction job per source then encounter-level synthesis (batch orchestration is B06).

- **Update after PR #22 merged (`c3fb0a8`):** the interim local draft validator and the "if installed" fallbacks for the router and draft contract were removed; `contracts.draft_result_v1` is the only draft validator and `select_basic` is always applied. 216 tests OK; the conformance test now also covers draft-result-v1.
- **Shared draft validator:** `dsa.ai_gateway.check_draft_result` uses GPT's `contracts.draft_result_v1.validate_draft_result` whenever installed (PR #22); the interim local validator is kept only until #22 is on `main`, and was tightened to the same rules (non-empty text, 1–64 unique opaque evidence ids, 1–500 claims). Draft provenance records which validator ran. Fact ids are checked against the opaque id syntax at `EncounterStore.add_fact`, so every id can travel through draft-result-v1. Dry-run with PR #22: 216/216, shared validator in use.
- **Ledger review items from `docs/B02-COMPATIBILITY.md`:** idempotency keys and job ids are now **namespaced per institution** (primary key `(institution, idem)`, unique `(institution, job_id)`; older ledgers are rebuilt on open). Provider, model, revision and both rates are **bound at reservation**; settlement and reconciliation use the bound rates; a RESERVED job whose route changed is cancelled (`ROUTE_CHANGED`), never resumed on another model or price. Route numbers bounded (rates ≤ 1e9, pages ≤ 100, tokens ≤ 100 000).
- **Edge cases (`tests/test_gateway_edge_cases.py`, 13):** same key in two hospitals independent; other hospital cannot reconcile or see metering; same key by another user conflicts; rate change after reservation; route change before resume; settlement at exact reservation and zero tokens; settlement type checks (bool/negative/float/None/over); exact limit boundary; usage counted in the period it was reserved (Dec reservation settled in Jan stays in Dec); naive clock writes nothing; unbounded routes refused; reconcile only UNKNOWN; 6-process race to claim one RESERVED job → exactly one wins.
- **Multiple documents (`tests/test_multi_document_flow.py`, 4):** one extraction job per source → reviewer promotion with server page counts → one encounter draft citing facts from both documents; anchor from another document refused; page beyond the stored document refused; new evidence requires a new draft job (old key conflicts).
- **Defect found by CI (fixed):** `UsageStore` used `with sqlite3.connect(...)`, which commits but does not close; leaked handles were inherited by forked worker processes and SQLite failed with "disk I/O error" (Python 3.11: 23 of 25 local runs failed). Connections are now always closed and WAL is set once per file; 0 failures in 40 runs on 3.11 and 20 on 3.13; no ResourceWarning under `-X dev`. Earlier green CI for `db84875`/`156f6a5` passed by timing luck.
- **Schema conformance (`tests/test_schema_conformance.py`; now GPT-owned and required in foundation CI with jsonschema since PR #26, which also closed the reported gaps):** all 7 schemas valid 2020-12; across ~70 inputs the schema is **never stricter** than the Python validator; 16 inputs are accepted by schema but rejected by Python, each listed with a reason: CONTEXT (needs the request/scope; not expressible standalone), REPR (JSON `1.0` counts as integer), REGEX (Python-based validators let `"id\n"` match `^...$`), GAP (expressible; for GPT): draft-result COMPLETED with `{}` or all-empty sections, ai-result COMPLETED with an empty anchor group.

## 0c. B02.5: backend reconciliation of GPT's B02.3–4 open items (14 Dec 2026)
Source of the list: `docs/B02-ROUTER-HANDOFF.md` (PR #20) — "draft jobs, multiple sources, per-user daily/monthly durable reservations, provider/model/revision result provenance, retry states and clinical-text-free metering remain to reconcile before B02 acceptance".

| Item | Backend status (`dsa/ai_gateway.py`) |
|---|---|
| Routing before reservation | Allowlisted Basic route, `approved` model flag (default closed), provider availability (default closed), media/pages/tokens within route capability, institution plan must be Basic, `synthetic_only` must be true. GPT's `select_basic` is applied additionally when installed (dry-run with PR #20: consulted with the route's manifest). UNAVAILABLE reserves nothing. |
| Draft jobs | `AIGateway.draft`: same reservation/dispatch/settlement path (`kind="draft"`, `media="text"`, 1 page). The request's `source_sha256` is the encounter's **evidence hash**, so a draft is bound to one evidence set (changed evidence + same key = idempotency conflict). Output validated by `validate_draft_result` (proposed **draft-result-v1**, below), then every claim goes through `claim_verifier`; the version stored in `EncounterStore` carries provenance. AI text for sections without verified evidence is never used and is reported as `ignored_sections`. |
| Multiple sources | Not added: one extraction job per source (contract `AIRequest` has one `source_sha256`); drafts span all sources through the evidence hash. A multi-source request needs a contract change (GPT). |
| Per-user daily/monthly durable reservations | Done in B02 (`db84875`). |
| Provider/model/revision provenance | Ledger records provider, model, revision, result state and a digest of the validated result; extraction responses and draft versions carry `provenance`. |
| Retry states | Bounded attempts (`max_attempts`, default 2, max 3). Provable no-send (`NotDispatched`) → back to RESERVED (`RETRY_PENDING`); attempts exhausted → CANCELLED (released). Timeouts/crashes/invalid output → UNKNOWN, **never retried automatically** (would risk double spend). A job left RESERVED by a crash is resumed exactly once by a replay. |
| Clinical-text-free metering | `UsageStore.metering` / `AIGateway.metering`: fixed field list (ids, route, provider/model/revision, numbers, state, period); no encounter id, source digest or text; restricted to `usage_operator` and `auditor`. |
| Older ledgers | Forward-only column migration on open. |

**Proposed draft-result-v1 (for GPT to codify in `contracts/`):** `{"version":1,"job_id","model","state":"COMPLETED"|"ABSTAINED"|"FAILED","claims":{section:[{"text","evidence_ids","kind":"fact"|"uncertain"}]} | null,"tokens","export_allowed":false}`; non-COMPLETED must have `claims: null`; sections must be from the department profile. Request: same `ai-request-v1` with `source_sha256` = evidence hash and `pages` = 1 (a dedicated draft request type would be cleaner).

Tests: `tests/test_b025_gateway.py` (18). Not done: real provider adapter and health checks (B04), production database/encryption (B05), queue worker and alerting for stale DISPATCHED/UNKNOWN (B06).

## 0b. B02 increment: durable AI gateway accounting (14 Dec 2026)
Assigned by `docs/B02-USAGE-HANDOFF.md` (founder authorized B02 development; acceptance still pending). Module `dsa/ai_gateway.py`, building on GPT's `contracts/ai_gateway_v1.py` (`AIRequest`, `Scope`, `validate_result`):
- **Durable, transactional ledger** (`UsageStore`): SQLite WAL + `BEGIN IMMEDIATE`; safe across worker processes and restarts. Idempotent `reserve` (same key + same request digest = replay, never re-dispatch; different body = conflict; duplicate `job_id` refused).
- **Limits:** per user and per institution, per day and per month (pages, tokens, spend in integer microunits), all four checked in one transaction before dispatch. Periods use the institution's configured time zone. **Every limit defaults to zero**, so nothing dispatches until configured.
- **Dispatch state:** `RESERVED → DISPATCHED → SETTLED | UNKNOWN | CANCELLED`, `UNKNOWN → SETTLED | CANCELLED`; enforced by the store (monotonic, terminal states final) with an event log. DISPATCHED is written **before** the provider call; timeouts, crashes and invalid results become `UNKNOWN` and stay counted; only `NotDispatched` (provable no-send) releases usage. Settlement ≤ reservation.
- **Reconciliation:** `usage_operator` role (no clinical permissions) resolves `UNKNOWN` jobs from the provider's own usage report; `unresolved()` lists them.
- **Trusted configuration:** `Route` allowlist (provider, model, per-page and per-1k-token rates, request maxima); Premium routes refused; actual cost computed from configured rates × validated token count, never from provider or client.
- **Authorization before any external call:** `ai_request` permission (resident, treating clinician); scope and requester from the session/record; outsiders and auditors refused with no ledger row and no provider call.
- **No clinical text in the ledger:** IDs, digests and numbers only (tested on the database file).
- Tests: `tests/test_ai_gateway_durable.py` (17), including a 6-process race (12 requests, exactly the allowed number granted; stable over 10 repeated runs) and restart.
- Not done (later gates): real provider adapter (B04), production storage/encryption/backups (B05), job queue and retries (B06), per-encounter draft jobs, alerting on stale `DISPATCHED`/`UNKNOWN` rows. Contract gaps for GPT: `AIRequest` has no requester or route field; the gateway records them alongside.

## 0a. B02 preparation (14 Dec 2026)
Ownership now: GPT authors `contracts/`, Claude reviews B02 and owns the clinical backend, server-side AI gateway and persistent jobs. The gate register still records B01 pending and B02 not unlocked, so this is preparation, not acceptance.
- `Fact.anchors`: evidence-v2-shaped `{"page","bbox","source_sha256"}` anchors (max 32), validated at the backend boundary; empty = location unknown; fact page must be an anchored page; anchors enter the evidence hash.
- `EncounterStore.promote_candidate_evidence`: promotes from an evidence-v2 envelope using GPT's `contracts.evidence_v2` (fails closed if absent), checks anchors against the server's own page count, keeps session-bound reviewer and quarantine checks.
- `docs/proposals/AI-JOB-QUOTA-CONTRACT.md`: backend requirements for the job request/result, states, quota reservation/settlement, usage record (no clinical text) and entitlement contracts, with positive/negative fixture list, for GPT to author.
- Tests: `tests/test_b02_evidence_backend.py`. Store tests skip without PR #11; a local dry-run merge with PR #11 runs them (136/136).

## 0. M0 synchronisation with the mobile Basic AI direction (14 Dec, earlier)

**Gates.** B01 pending founder acceptance; B02–B11 locked. Claude's gates: B02 (review with GPT/Neon), B03 clinical backend, B05 security (with GPT). Nothing on this branch is gate acceptance. No new B03/B05 features were started in M0; only review defects were fixed.

**What still fits the new direction.** The backend is provider-neutral: `dsa` makes no network calls, never holds API keys and treats every AI output as an untrusted candidate. Evidence linking, reconciliation, timeline, verification, clinician approval bound to the document hash and export-disabled state apply unchanged to online Basic AI.

**Compatibility problems and dependencies (not fixed here; need the named gate):**

| # | Problem | Needs | Owner |
|---|---|---|---|
| 1 | `narrative.draft(generator=...)` is a synchronous callable. Online Basic AI needs queued jobs with model provenance, abstention, errors, quota reservation/settlement and idempotency. The draft must record provider/model identity instead of `"local"`. | B02 job request/result + usage contracts, then B06 orchestration | GPT (B02), Antigravity (B06), Claude adapts backend |
| 2 | `dsa/local_generator.py` (loopback Ollama) is not the V1 path. It stays as a dev-only option; the V1 provider adapter must be server-side, keyed server-side, quota-checked. I will not build a competing provider adapter. | B04/B05/B06 | Neon / Claude+GPT / Antigravity |
| 3 | ~~Multi-anchor facts not representable~~ — backend side prepared in §0a (`Fact.anchors`); adoption needs B02 acceptance of evidence v2. | B02 acceptance | GPT + Claude |
| 4 | `EncounterStore`, sessions and audit are in memory. B03 requires a persistent timeline; B05 requires encryption, key lifecycle, recovery, deletion. Storage provider not chosen. | Founder storage decision, B03/B05 | Founder, Claude/GPT |
| 5 | Two auth/audit implementations (`dsa/access_control.py` + `dsa/audit_log.py` vs Antigravity `integration/auth_session.py`). | Single implementation decision | Founder/GPT |
| 6 | `dsa/vision_adapter.py` is the backend's intake boundary check; Neon's B04 adapter produces candidates. To avoid competing implementations it must consume the shared contract validator once PR #11 is accepted (bounds now identical: 11/11 edge cases agree). | B02 acceptance | GPT, Claude |
| 7 | Quotas, entitlements and spend caps do not exist in `dsa`. Audit log already stores IDs/hashes only, usable for usage metadata without clinical text. | B02 contracts, B05 enforcement | GPT, Claude |
| 8 | PR #10 (this branch into `feature/windows-alpha`) is out of V1 scope after the Windows deferral. | Founder decision to close or keep as history | Founder |

**M0 changes (defects from GPT's G2 review, PR #11):**
- `fact_intake`: digest check used `match` with `$` and accepted a trailing newline; now `fullmatch`. Encounter/field bounds aligned with the proposed shared validator.
- `fact_intake.promote`: `assertion` is now a required keyword (no silent `present`); unreadable candidates need `reviewer_read_source=True`.
- `vision_adapter`: duplicate-candidate comparison stripped decimals, minus signs and spaces ("1.4" = "14", "-2" = "2"); now compares case and spacing only. Identity comparison stays punctuation-insensitive.
- `records.EncounterStore.promote_candidate`: the only supported promotion path; reviewer, institution and encounter come from the session/record, and quarantined sources or candidates are refused.
- Tests: `tests/test_m0_review_fixes.py` (10 tests).

**Known limitation kept:** `EncounterStore.add_fact` still accepts a `Fact` whose `assertion` may be the dataclass default; the PWA must send an explicit assertion. Removing the default would break the shared `Fact` API and needs B02 agreement.

**Next bounded task (after B01 acceptance and when B02 opens):** with GPT, agree the AI job request/result, usage and evidence-v2 contracts, then adapt `narrative.draft` and `Fact` to consume provider results with provenance and multi-anchor evidence, with positive/negative fixtures. No provider integration or paid activation by Claude.

---

# Phase C2 record (historical)

Owner: Claude · Branch: `feature/claude-clinical-engine` · Draft PR: #1 · Stage: **BUILD — clinical release blocked**
Engine version: `claude-clinical-engine/0.3.0-synthetic`

> Synthetic data only. Every score below is a fixture engineering result, **not** clinical accuracy.
> LCQI, real-case critical errors, documentation time saved and review time: **NOT MEASURED**.

## 1. Current implementation status

| Module | Purpose | Status |
|---|---|---|
| `dsa/evidence_ledger.py` | Typed verified `Fact`; scope, duplicate, conflict, negation flags | Done, reviewed |
| `dsa/fact_intake.py` | extraction-v1 validation; reviewer-gated promotion | Done |
| `dsa/vision_adapter.py` | Versioned intake for any vision engine; quarantine | **New C2** |
| `dsa/dates.py` | Date-as-written interpretation (suggestion only) | **New C2** |
| `dsa/medication.py` | Status model, components, safety flags, discharge list | **New C2** |
| `dsa/investigations.py` | Names × dates grid, no interpretation | **New C2** |
| `dsa/reconciliation.py` | Observations + medications + investigations | Reworked C2 |
| `dsa/chronology.py` | Events, ICU episodes, referrals, date conflicts | Reworked C2 |
| `dsa/narrative.py` | GM/OBG section profiles, missing-essential flags | Reworked C2 |
| `dsa/claim_verifier.py` | Field-level verifier, severity tiers, recomputes truth | Reworked C2 |
| `dsa/access_control.py` | One session per user; roles bound server-side | Fixed C2 |
| `dsa/audit_log.py` | Hash chain, optional server key (HMAC) | Fixed C2 |
| `dsa/approval.py` | Recomputes verification; acknowledgement of majors | Fixed C2 |
| `dsa/records.py` | Encounter store: correction + version history, only path to approval | **New C2** |
| `dsa/local_generator.py` | Loopback-only local model, injection guard | Updated C2 |
| `dsa/clinical_engine.py` | Pipeline entry point | Updated C2 |
| `dsa/perf_bench.py` | Synthetic performance benchmark | **New C2** |

## 2. Defects found in review and corrected (C2)

| # | Defect | Severity | Fix |
|---|---|---|---|
| 1 | `approval.approve` trusted a caller-supplied verification dict — verification bypass by direct call | Critical (security) | Approval recomputes verification from facts; signature now takes facts |
| 2 | `authorize` used roles from the caller's `Principal` — a resident could hand-build a clinician principal with their own session id | Critical (security) | Roles/institution bound to the session server-side; mismatch → `SESSION_MISMATCH` |
| 3 | Verifier trusted the drafter's reconciliation (conflicts could be hidden) | Critical | Verifier recomputes reconciliation and timeline from facts |
| 4 | Discharge entry documented as *not* given rendered as a positive discharge medicine | Critical (clinical) | Rendered "No X at discharge (documented)" |
| 5 | Legacy action "started" re-worded as "ordered" — wording not in source | Major | Narrative uses status as written; verifier caught it |
| 6 | Non-ISO admission/discharge values compared as strings — wrong chronology | Major | ISO validation; non-ISO flagged and not used |
| 7 | Same-value merge kept only first wording (data loss) | Minor | `originals` list keeps every wording + verbatim |
| 8 | Malformed documents crashed the verifier | Major | `MALFORMED_DOCUMENT` critical result |
| 9 | Drug named inside the cited evidence ("diabetes on metformin") flagged as uncited | Major (false block) | Allowed when present in cited text |
| 10 | Label digits ("Icu in 1") flagged as unsupported numbers | Major (false block) | Numbers from rendered labels allowed |
| 11 | "(not confirmed)" on suspected diagnoses read as introduced negation | Major (false block) | Hedge allowed only when cited fact is uncertain |
| 12 | Long stays: one investigation sentence > 2000 chars failed own verifier | Major | Rows split into 10-date chunks |
| 13 | Verifier compiled a regex per date form per fact (1.3 s at 30 days) | Performance | Cached patterns: 0.23 s |
| 14 | Free-text correction reasons would enter the audit log (PHI risk) | Major (privacy) | Reasons stay in clinical history only |

Defects 9–13 were found by the synthetic cases and performance runs, not by review alone.

## 3. Installation

```sh
git clone https://github.com/osmosis0415-a11y/lumina-clinical-core && cd lumina-clinical-core
git checkout feature/claude-clinical-engine
python3 -m pip install 'Pillow>=13'        # only the image-preparation tests need Pillow
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m dsa.perf_bench 7 30 90          # optional
```
Python 3.11+. No other dependencies. The `dsa` backend itself makes no network calls; online AI belongs to the server-side provider adapter (B04–B06). `local_generator` (loopback Ollama) is dev-only.

## 4. Test commands and actual results (run 2026-12-13, this workspace: 2 CPU, Python 3.13.18)

| Command | Result |
|---|---|
| `python3 -m unittest discover -s tests -p 'test_*.py'` | **105/105 OK** (Pillow 13.0.0) |
| same on Python 3.11 (no Pillow installed) | 101 backend tests OK; `test_image_preparation` import error (Pillow missing only) |
| Local dry-run merge with `feature/antigravity-integration` | **129/129 OK**, no file conflicts |
| `python3 -m unittest discover -s tests -p 'test_synthetic_cases.py'` | 5/5 OK; fixture engineering score **57/57** |

## 5. Synthetic validation (fictional cases, `tests/synthetic_cases.py`)

| Case | Scope | Facts | Claims | Critical | Major (need ack) | Conflicts surfaced | Checks |
|---|---|---|---|---|---|---|---|
| A | 7-day General Medicine | 41 | 34 | 0 | 4 | 1 (potassium) | 19/19 |
| B | 14-day OBG | 42 | 40 | 0 | 9 | 0 (+ LSCS date conflict) | 19/19 |
| C | 30-day multispecialty, ICU ×2 | 70 | 61 | 0 | 15 | 1 (potassium) | 19/19 |

Covered: duplicate records, missing documentation (Case B advice/follow-up flagged, never generated), unreadable transcription and ambiguous date (adapter notes), negated and suspected diagnoses, conflicting labs, discontinuation, order vs administration, high-alert drugs, wrong-patient sheet (quarantined), unsupported generated claims (caught in all three cases), unauthorized approval (resident, other institution, unassigned clinician all refused; conflict blocks approval until a reviewer retracts the misread value).

The expectations were written by hand from the case narratives; they are engineering fixtures, not adjudicated references.

## 6. Performance (synthetic, `python3 -m dsa.perf_bench`, same machine)

| Stay | Facts | Reconcile | Chronology | Narrative | Verify | Peak memory |
|---|---|---|---|---|---|---|
| 7 d | 122 | 26 ms | 1 ms | 5 ms | 69 ms | 0.7 MB |
| 30 d | 490 | 69 ms | 4 ms | 19 ms | 226 ms | 2.6 MB |
| 90 d | 1450 | 210 ms | 12 ms | 55 ms | 736 ms | 7.4 MB |
| 180 d | 2890 | 406 ms | 26 ms | 107 ms | 1432 ms | 14.2 MB |

Intake promotion: ~0.03 ms per candidate. Work is per encounter and stateless apart from the store, so it scales by encounter across processes; nothing here needs new infrastructure for a 5–15 resident pilot.

## 7. API and data contracts

### 7.1 Verified fact (`dsa.evidence_ledger.Fact`)
`Fact(id, encounter, field, value, source, page, region, clinical_date, verified_by="", assertion="present", institution="", verbatim="")`
- `clinical_date`: ISO `YYYY-MM-DD` **or `None`** (unknown — never inferred).
- `assertion`: `present` | `absent` (documented negative) | `uncertain` (suspected/query).
- `verbatim`: original transcription for audit.

### 7.2 Field conventions (proposal, issue #4)
| Namespace | Value |
|---|---|
| `patient.*`, `encounter.admission_date/discharge_date` | text; dates as ISO text |
| `complaint.*`, `hpi.*`, `past_history.*`, `obstetric.*`, `exam.*`, `diagnosis.*` | text as written |
| `lab.*`, `coag.*`, `urine.*`, `micro.*`, `serology.*`, `histopath.*`, `radiology.*` | scalar/text or `{"value","unit","reference_range","specimen","collected","reported","flag_as_written","method"}` |
| `procedure.*`, `operative.*`, `delivery.*`, `neonate.*` | text |
| `progress.*`, `course.*`, `condition.*` | text |
| `transfer.*` | `{"from","to"}` (ICU detected from text "ICU" in from/to) |
| `referral.*` | text |
| `medication.<drug>` | `{"name","status","strength","dose","unit","route","frequency","duration","prn","stat"}`; `status` ∈ prescribed, ordered, administered, withheld, discontinued, discharge |
| `discharge_condition.*`, `advice.*`, `followup.*` | text as written by clinicians only |

### 7.3 Vision intake (`dsa.vision_adapter.ingest`)
`ingest(payload, expected_encounter=..., known_identity={"patient.uhid": ...})` → `{adapter_version, document_status: ACCEPTED|QUARANTINED, document_reasons, accepted[], quarantined[]}`. Input must be **extraction-v1** exactly. Quarantine reasons: `MALFORMED_RESPONSE`, `MISSING_ENCOUNTER_ID`, `WRONG_ENCOUNTER`, `WRONG_PATIENT`, `INVALID_EVIDENCE_REGION`, `PROMPT_INJECTION_SUSPECTED`, `MODEL_INFERENCE_NOT_TRANSCRIPTION`, `CONFLICTING_CANDIDATES_ON_PAGE`, `EMPTY_TRANSCRIPTION`. Accepted candidates remain `UNVERIFIED`.

### 7.4 Server-side record (`dsa.records.EncounterStore`) — the integration surface
```python
store = EncounterStore(EncounterRecord(enc, institution, assigned_users), registry, audit)
store.add_fact(principal, fact)                 # verified_by := session user
store.correct_fact(principal, old_id, new_fact, reason)
store.retract_fact(principal, fact_id, reason)
v = store.draft(principal, department="general_medicine" | "obg", generator=None)
store.approve(clinician, v["version"], acknowledged=v["verification"]["major_issue_keys"], attest_reviewed_sources=True)
store.history(p); store.versions(p); store.approvals(p)
```
Verification output: `critical_count`, `major_count`, `minor_count`, `major_issue_keys`, `unresolved_conflicts`, `issues[{type, ref, severity, key}]`, `ready_for_clinician_review`, `release_blocked: true`, `final_export_allowed: false`.

Approval requires: treating-clinician role, assigned, same institution, latest version, unchanged evidence, zero critical issues, zero unresolved conflicts, every major issue acknowledged, source-review attestation. Export stays disabled in BUILD.

## 8. Integration requirements and instructions for Antigravity

1. **Call only `EncounterStore`** from the local server for facts, drafts and approvals. Do not call `draft`/`verify`/`approve` piecemeal from HTTP handlers; the store is what makes verification non-bypassable.
2. **One auth/audit implementation.** `integration/auth_session.py` and `dsa/access_control.py` overlap; pick one (proposal: keep Antigravity's session + Firebase claim validation, and pass its verified user/roles into `SessionRegistry.start`, or adapt the store to Antigravity's registry). Same for the two audit chains. Needs founder/GPT decision.
3. **Unknown dates:** `contract_bridge.promote_candidate` requires an ISO `clinical_date`; the backend accepts `None` for unknown. Please allow `None` so reviewers are not pushed to guess.
4. **Keep the transcription:** pass `verbatim=candidate["transcription"]` into `Fact` (currently dropped).
5. **Use `dsa.vision_adapter.ingest`** (or keep your validator but surface the same quarantine reasons) before promotion; pass `known_identity` from the encounter record so wrong-patient sheets quarantine.
6. **Show** `major_issue_keys` as a checklist the clinician ticks; send ticked keys as `acknowledged`.
7. **Departments:** send `department="general_medicine"` or `"obg"`; render sections from `document["claims"]`; profiles are provisional, not hospital templates.
8. **Signature change:** `dsa.approval.approve(document, facts, principal, record, registry, audit, attest, acknowledged)` — it no longer accepts a verification dict.

## 9. Proposed contract changes (for GPT; not applied)
- extraction-v1: optional `page_number` and machine-readable `bbox` for regions (current `region` is free text, so `INVALID_EVIDENCE_REGION` is heuristic).
- A `fact-v1` schema matching §7.1–7.2.
- Benchmark (#2): add precision/unsupported-claim rate; fixture scores reported separately from LCQI.

## 10. Remaining clinical risks
- Verifier is lexical: catches unsupported words, numbers, dates, negation/uncertainty flips, uncited drugs, section misuse; it cannot judge meaning built from evidence words (e.g. reordered causality). No local entailment model is connected.
- Deterministic prose is accurate but not yet resident-quality; a local model is needed for fluent prose and has not been benchmarked.
- High-alert and abbreviation lists are partial (ISMP-derived); no dose-range checking (by design).
- Panel mapping covers common analytes only; unknown analytes go to "other".
- Field conventions are not yet agreed (#4); vision output does not yet produce these fields.
- Only two section profiles; no authorized department templates.

## 11. Remaining security risks
- Sessions, store and audit are in memory; persistence, encrypted storage, backups and key management are not implemented (founder decision).
- Identity-token verification happens outside this module (Antigravity's Firebase validation does not yet verify JWKS signatures).
- In-process Python callers can still mutate objects; enforcement is real only behind a server boundary that exposes the store alone.
- Prompt-injection detection is pattern-based.
- CI installs Pillow 12.3.0 (`<13` pin), which has 42 known advisories fixed in 13.0.0 (reported on PR #7).

## 12. Release blockers
Frozen Medicine/OBG evaluation in the authorized vault; clinician-adjudicated references; LCQI ≥95 and zero critical errors on unseen cases; a meaning-level verifier; persistent encrypted storage and audited access; independent security and clinical review; hospital authorization; founder approval. None are met yet.
