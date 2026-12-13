# B02.6 / B02.7 compatibility review

Baseline main 93df6c3002da381f0350c771446a5a365bcbd3b6 includes PRs #21, #20 and #1. B01 accepted for BUILD. Shared draft-result-v1 adds strict field, scope, token, evidence-reference and export checks. Claude must replace backend-local draft validation with this shared validator after review; ownership preserved. Optional kind defaults to fact to match existing fixtures. Evidence identifier syntax is bounded; verifier remains mandatory and must resolve actual references. This contract does not authorize promotion.

Multiple documents: one extraction job per source; encounter draft spans reviewed evidence across sources. Multi-source batch orchestration remains B06, not an implemented multi-source request. No live provider or paid activation.

B02 acceptance remains pending shared validator wiring, combined test results, full schema conformance (existing shape checks are insufficient), contract agreement with Claude, and review of durable ledger idempotency namespace and rate/version binding. SQLite is a synthetic reference. No clinical readiness claims.

## Closure update
PRs #23–26 merged; mandatory shared validators, schema dependency and conformance correction verified. PR #26 foundation CI ran 216 tests (215 passed, one conditional skip). Earlier pending items above are historical; see gate register for effective acceptance and remaining limitations.
