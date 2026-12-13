"""Synthetic reference ledger; not durable or suitable for production billing.
One ledger per institution/budget period; trusted server supplies all costs.
"""
from dataclasses import dataclass, replace
from threading import RLock
from contracts.ai_gateway_v1 import AIRequest, BasicPolicy, Scope, _count, _id

@dataclass(frozen=True)
class Reservation:
    request: AIRequest
    cost: int
    state: str = "RESERVED"
    actual_cost: int = 0
    actual_tokens: int = 0

class UsageLedger:
    def __init__(self, institution, policy):
        self.institution = _id(institution)
        if type(policy) is not BasicPolicy:
            raise ValueError("Basic policy required")
        self.policy = policy
        self._rows = {}
        self._lock = RLock()

    def _authorize(self, request, scope):
        if type(request) is not AIRequest or type(scope) is not Scope or request.scope != scope or scope.institution != self.institution:
            raise ValueError("Unauthorized scope")

    def reserve(self, request, cost, *, scope):
        self._authorize(request, scope)
        _count(cost)
        with self._lock:
            key = request.idempotency_key
            old = self._rows.get(key)
            if old is not None:
                if old.request != request or old.cost != cost:
                    raise ValueError("Idempotency conflict")
                return old, False
            if any(row.request.job_id == request.job_id for row in self._rows.values()):
                raise ValueError("Duplicate job")
            if not self.policy.permits(request, cost):
                raise ValueError("Basic policy denied")
            pages, tokens, money = self._totals()
            if pages + request.pages > self.policy.page_limit or tokens + request.max_tokens > self.policy.token_limit or money + cost > self.policy.budget_microunits:
                raise ValueError("Cumulative quota exceeded")
            row = Reservation(request, cost)
            self._rows[key] = row
            return row, True

    def settle(self, request, actual_cost, actual_tokens, *, scope):
        self._authorize(request, scope)
        _count(actual_cost)
        _count(actual_tokens)
        with self._lock:
            row = self._rows.get(request.idempotency_key)
            if row is None or row.request != request:
                raise ValueError("Unknown reservation")
            if row.state == "SETTLED" and (row.actual_cost, row.actual_tokens) == (actual_cost, actual_tokens):
                return row
            if row.state != "RESERVED" or actual_cost > row.cost or actual_tokens > request.max_tokens:
                raise ValueError("Invalid settlement; retain reservation for reconciliation")
            row = replace(row, state="SETTLED", actual_cost=actual_cost, actual_tokens=actual_tokens)
            self._rows[request.idempotency_key] = row
            return row

    def cancel_undispatched(self, request, *, scope):
        """Caller must establish no provider dispatch occurred; unknown usage stays reserved."""
        self._authorize(request, scope)
        with self._lock:
            row = self._rows.get(request.idempotency_key)
            if row is None or row.request != request or row.state not in ("RESERVED", "CANCELLED"):
                raise ValueError("Cannot cancel reservation")
            row = replace(row, state="CANCELLED")
            self._rows[request.idempotency_key] = row
            return row

    def _totals(self):
        pages = tokens = money = 0
        for row in self._rows.values():
            if row.state == "CANCELLED":
                continue
            pages += row.request.pages
            tokens += row.request.max_tokens if row.state == "RESERVED" else row.actual_tokens
            money += row.cost if row.state == "RESERVED" else row.actual_cost
        return pages, tokens, money

    def totals(self):
        with self._lock:
            return self._totals()
