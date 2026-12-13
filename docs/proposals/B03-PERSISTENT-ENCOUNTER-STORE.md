# B03 design: persistent encounter store (PREPARATION — not gate work)

Status: design proposal by Claude, written while B02 acceptance is pending. B03 is locked in `docs/BUILD-GATE-REGISTER.md`; nothing here is implemented or accepted. Synthetic data only. For review by GPT (architecture) and the founder.

## 1. Goal and gate evidence
B03 register row: *synthetic encounter isolation, authenticated review, provenance, reconciliation and audit tests*. AGENT-HANDOFF row: *clinical backend, encounter isolation, persistent timeline, reconciliation*.

Today `dsa/records.EncounterStore` keeps facts, correction history, draft versions, approvals and the audit chain **in memory**; everything is lost on restart and nothing is shared between server workers. B03 makes that state durable and transactional without changing what the store enforces or its public methods.

Non-goals for B03 (later gates): encryption at rest, key management, backups, retention/deletion, HTTPS gateway (B05); job queue and batch orchestration (B06); PWA, offline drafts (B07); hospital templates and export (B08).

## 2. Approach
- **Same rules, durable storage.** `EncounterStore` keeps its methods and checks (session-bound reviewer, quarantine, explicit assertion, recomputed verification, hash-bound approval). Underneath it, a repository writes to storage instead of Python lists.
- **Reference backend: SQLite**, same pattern already proven in `dsa/ai_gateway.UsageStore` (WAL, `BEGIN IMMEDIATE`, one closed connection per operation, multi-process tests). The repository is a small interface so a server database (e.g. PostgreSQL) can replace it in B05 without touching clinical logic. Storage engine for the pilot is a founder decision (section 9).
- **Derived data is not stored.** Reconciliation, timeline, investigations grid and medication summary are recomputed from active facts on read (deterministic, already fast: 30-day stay ≈ 70 ms reconcile). Storing them would risk drift between facts and derived views. A cache keyed by `evidence_hash` may be added later if needed.

## 3. Data model (all keys include institution and encounter)
| Table | Key | Content | Mutability |
|---|---|---|---|
| `encounters` | (institution, encounter) | created_at, status (open/closed), opaque id only — no patient name | status only |
| `assignments` | (institution, encounter, user_id) | role at assignment, granted_by, granted_at, revoked_at | append (revocation = new row) |
| `facts` | (institution, encounter, fact_id) | full `Fact` as canonical JSON (incl. anchors, verbatim, source digest), state active/retired, added_by, added_at | insert; state active→retired only |
| `fact_events` | (institution, encounter, seq) | add / correct / retract, fact_id, supersedes, reason (clinical text: stays here, never in audit), actor, at | append-only |
| `versions` | (institution, encounter, version) | document JSON, document_hash, evidence_hash, verification JSON, provenance, generator_error, created_by, created_at | append-only |
| `approvals` | (institution, encounter, version) | document_hash, evidence_hash, approver, acknowledged major keys, attestation, audit_hash, at | append-only |
| `audit` | (institution, seq) | existing `AuditLog` entries (ids and hashes only), chained per institution, optional HMAC key | append-only |

Rules:
- **Isolation by construction.** Every repository method takes a `Scope(institution, encounter)` from the authenticated record; every SQL statement filters on both. There is no query that reads across encounters except the institution-scoped audit verify. Fact ids are unique per encounter, so the same id in another encounter or hospital never collides.
- **Append-only enforced by the database**, not only by code: SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers raise on `fact_events`, `versions`, `approvals`, `audit`; on `facts` the only allowed update is `state: active → retired`.
- **Concurrency.** Corrections and approvals carry the version/head the reviewer saw (`expected_head`); a stale head is refused instead of silently overwriting another reviewer's change. Client retries from the mobile PWA carry an idempotency key (namespaced per institution, as in the usage ledger) so a resubmitted promotion does not create a duplicate fact.
- **Provenance.** Facts keep source digest, anchors, verbatim and reviewer session; versions keep AI provenance (provider, model, revision, gateway `job_id`), linking to the usage ledger by id only, so no clinical text reaches billing records.

## 4. Behaviour that must not change
Reviewer identity from session; candidate quarantine; explicit assertion; unknown dates stay null; conflicts never auto-resolved; verification recomputed at approval; approval only on the latest version with unchanged evidence, zero critical issues, zero unresolved conflicts and every major issue acknowledged; export disabled. The existing 216 tests must pass unchanged against the persistent store.

## 5. Test plan (B03 acceptance evidence)
1. **Parity:** run the existing `EncounterStore` tests and synthetic cases A/B/C against both in-memory and persistent backends.
2. **Restart:** facts, history, versions, approvals and the audit chain identical after reopening; approval still refused on stale evidence after restart.
3. **Isolation:** reads, writes, corrections, drafts and approvals across encounter or institution refused; same fact/idempotency ids in two encounters/hospitals independent; a raw table scan shows every row tagged with its own scope.
4. **Append-only:** direct `UPDATE`/`DELETE` on protected tables fails at the database; audit chain tamper detected (also with HMAC key).
5. **Concurrency:** two processes correcting the same fact or approving the same version → exactly one succeeds; duplicate promotion with the same idempotency key → one fact.
6. **Privacy:** no clinical text in `audit` or usage ledger (byte scan of database files, as already done for the ledger).
7. **Multi-document:** two sources → facts with distinct source digests and anchors → one encounter draft; persisted and reloaded.
8. **Performance:** 7/30/90-day synthetic admissions — write, reload and draft latency recorded (not a target, a baseline).

## 6. Increments
- **B03.1** repository interface + SQLite schema + triggers; facts and fact events; parity tests.
- **B03.2** versions, approvals, persistent audit chain; restart and append-only tests.
- **B03.3** concurrency (`expected_head`, idempotent promotion) and multi-process tests.
- **B03.4** isolation and privacy test suite; synthetic cases A/B/C on the persistent store.
- **B03.5** performance baseline and handoff record for the gate register.

## 7. Dependencies
B02 acceptance (gate order). Uses `contracts.ai_gateway_v1._id` for opaque ids and existing B02 contracts unchanged. No new third-party dependency (SQLite is in the Python standard library).

## 8. Risks
SQLite is single-host: fine for a 5–15 resident pilot on one server, not for distributed scale; the repository boundary exists so B05 can swap it. File-level encryption and backups are absent until B05, so no real patient data may be stored (already prohibited). JSON documents grow with long stays (180-day synthetic: ~1,300 claims) — acceptable for BUILD; measured in B03.5.

## 9. Decisions needed
1. **Founder:** pilot storage engine — SQLite on the institution server for BUILD/alpha (recommended for simplicity) vs. PostgreSQL from the start.
2. **Founder/GPT:** audit HMAC key source (server configuration/secret store) — design only in B03, key management in B05.
3. **GPT:** whether `assignments` (who may access an encounter) is backend-owned (proposed) or comes from the identity layer.
