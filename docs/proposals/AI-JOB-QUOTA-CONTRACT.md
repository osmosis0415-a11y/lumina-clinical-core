# Proposal: provider-neutral AI job, quota, usage and entitlement contracts (B02 input)

Status: PROPOSED by Claude as B02 preparation, for GPT to author as versioned contracts in `contracts/`. Not accepted; the gate register does not yet record B02 as unlocked. No provider is selected or activated by this document. Fictional data only.

Why Claude writes this: Claude owns the server-side AI gateway and persistent jobs (docs/COORDINATION.md). These are the fields and rules the backend needs in order to enforce quotas atomically, keep clinical text out of billing records and treat every provider output as an untrusted candidate.

## 1. `ai-job-request` v1 (created server-side only)
| Field | Type | Rule |
|---|---|---|
| `version` | `1` | required |
| `job_id` | string, 16–64 chars `[A-Za-z0-9_-]` | idempotency key; same id + same body = same job, different body = reject |
| `kind` | `extract` \| `draft` | `extract` → extraction-v1/evidence-v2 candidates; `draft` → narrative claims |
| `institution_id`, `encounter_id` | non-empty strings | from the authenticated session/record, never from the client body |
| `requested_by` | user id | from the session |
| `plan` | `basic` \| `premium` | from server-side entitlement; `premium` refused while disabled |
| `route` | string | server-side allowlisted route name (e.g. `basic-default`); never a raw provider/model chosen by the client |
| `inputs` | `{"sources":[{"sha256","pages","bytes","media_type"}]}` for extract; `{"fact_ids":[...]}` for draft | sources must already be stored server-side; hashes, not content |
| `limits` | `{"max_pages","max_input_tokens","max_output_tokens","max_attempts"}` | positive integers, each ≤ plan maximum; `max_attempts` ≤ 3 |
| `created_at` | RFC 3339 UTC | server clock |

## 2. Job states
`queued → reserved → running → completed | failed | cancelled`, plus `unavailable` (provider or route down; job stays queued for retry, never fabricated) and `rejected` (validation, entitlement or quota). Transitions are monotonic; `completed`, `failed`, `cancelled`, `rejected` are terminal. A job reaches `running` only after a successful reservation.

## 3. `ai-job-result` v1
| Field | Rule |
|---|---|
| `job_id`, `state` | as above |
| `provenance` | `{"provider","model","model_version","route","request_digest","response_digest"}` — digests of the exact payloads, not the payloads |
| `output` | `extract`: an evidence-v2 envelope (all candidates `UNVERIFIED`); `draft`: `{"claims":[{"section","text","evidence_ids","kind":"fact"|"uncertain"}]}` — `conflict`/`missing` kinds forbidden |
| `abstentions` | list of `{"ref","reason"}` where the model declined (illegible, out of scope, unsure); never dropped silently |
| `error` | `{"code","retryable":bool}` with codes `PROVIDER_UNAVAILABLE`, `TIMEOUT`, `INVALID_OUTPUT`, `QUOTA_EXCEEDED`, `ENTITLEMENT_DENIED`, `INPUT_REJECTED`, `CANCELLED` |
| `usage` | see §5 |
Every result is validated again by the backend: extraction output through extraction-v1/evidence-v2, draft output through `dsa.claim_verifier`. A result never promotes facts, approves documents or enables export.

## 4. Quota reservation and settlement
`quota-reservation` v1: `{"reservation_id","job_id","scopes":[{"type":"user"|"institution","id"}],"units":{"jobs","pages","input_tokens","output_tokens","spend_minor"},"state":"reserved"|"settled"|"released"|"expired","expires_at"}`.
Rules:
- Reserve **before** dispatch, atomically across all scopes (one transaction); if any scope lacks headroom → job `rejected` with `QUOTA_EXCEEDED` or left `queued`, never escalated to another route or plan.
- Settle with actual usage; settled ≤ reserved per unit, otherwise flag `USAGE_OVER_RESERVATION` and cap.
- Release on `failed` before dispatch, `cancelled` or `rejected`; expired reservations are released by the server.
- Retries reuse the same `job_id` and reservation; no double charge.

## 5. `usage-record` v1 (billing/metering log)
`{"job_id","reservation_id","institution_id","user_id","plan","route","provider","model","pages","input_tokens","output_tokens","attempts","spend_minor","currency","recorded_at"}`. **No clinical text, transcriptions, file names, patient identifiers or encounter content.** `encounter_id` only as an opaque server-generated id if needed for reconciliation. Prices come from server configuration at record time; no hardcoded prices.

## 6. `entitlement` v1
`{"scope":{"type","id"},"plan":"basic"|"premium","enabled":bool,"limits":{"daily":{...units},"monthly":{...units}},"spend_cap_minor":{"daily","monthly"},"allowed_routes":[...]}`. Defaults: `plan="basic"`, `premium.enabled=false`, `spend_cap_minor=0` until the founder sets one. A spend cap of 0 means no paid dispatch at all. Changes are audited.

## 7. Fixtures B02 should include (positive and negative)
Positive: valid extract job; valid draft job; reservation → settle; reservation → release on cancel; retry with same `job_id`; result with abstentions; `unavailable` then later `completed`.
Negative: client-supplied `institution_id`/`encounter_id`/`requested_by`/`route` overriding the session; `premium` while disabled; spend cap 0 with a paid route; limits above plan maximum; same `job_id` with a different body; result with `VERIFIED` candidates; draft result with `conflict` or `missing` kinds; usage record containing a transcription or file name; settlement above reservation; state going backwards; result for a job never reserved.

## 8. Backend follow-up after acceptance (Claude, B05/B06)
Gateway that creates requests from session context, reserves atomically, dispatches through one allowlisted route, validates results, writes usage records, and feeds `narrative.draft` and `EncounterStore.promote_candidate_evidence` only with validated, unverified candidates.
