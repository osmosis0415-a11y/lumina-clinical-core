"""Server-side AI gateway with durable usage accounting (B02 increment, Claude).

Builds on GPT's contracts (contracts/ai_gateway_v1.py, contracts/usage_v1.py):
- durable, transactional accounting in SQLite (WAL, BEGIN IMMEDIATE): safe across
  worker processes and restarts;
- limits per user AND per institution, per day AND per month, all checked in one
  transaction before any provider call; every limit defaults to zero (no dispatch);
- dispatch state is recorded BEFORE the provider is called, so a crash can never
  release usage that may have been spent; uncertain outcomes stay counted (UNKNOWN)
  until an operator reconciles them;
- routes, models and rates come only from trusted server configuration; actual cost
  is computed from those rates, never taken from the provider or the client;
- scope (institution, encounter) and requester come from the authenticated session.

Synthetic BUILD reference: no provider is configured or called here; the provider is
an injected callable. Usage rows hold identifiers, hashes and numbers only - never
clinical text, transcriptions or file names. Not production billing.
"""
import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from contracts.ai_gateway_v1 import AIRequest, Scope, validate_result, _id
from dsa.access_control import require

STATES = ("RESERVED", "DISPATCHED", "SETTLED", "CANCELLED", "UNKNOWN")
# Monotonic state machine enforced by the store itself; SETTLED and CANCELLED are terminal.
LEGAL = {"RESERVED": {"DISPATCHED", "CANCELLED"}, "DISPATCHED": {"SETTLED", "UNKNOWN", "CANCELLED"},
         "UNKNOWN": {"SETTLED", "CANCELLED"}}
UNITS = ("pages", "tokens", "spend")
PERIODS = ("day", "month")
SCHEMA = """
CREATE TABLE IF NOT EXISTS reservations (
  idem TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL, request_digest TEXT NOT NULL,
  institution TEXT NOT NULL, encounter TEXT NOT NULL, user_id TEXT NOT NULL, route TEXT NOT NULL,
  model TEXT NOT NULL, pages INTEGER NOT NULL, max_tokens INTEGER NOT NULL, cost INTEGER NOT NULL,
  state TEXT NOT NULL, actual_tokens INTEGER, actual_cost INTEGER, error TEXT,
  day TEXT NOT NULL, month TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS r_inst ON reservations(institution, day, month);
CREATE INDEX IF NOT EXISTS r_user ON reservations(institution, user_id, day, month);
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, idem TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,
  actor TEXT NOT NULL, at TEXT NOT NULL);
"""


class QuotaExceeded(ValueError):
    pass


class NotDispatched(Exception):
    """Raised by a provider adapter only when it can prove nothing was sent."""


@dataclass(frozen=True)
class Route:
    """Trusted server configuration for one allowlisted Basic route. Rates in integer microunits."""
    name: str
    provider: str
    model: str
    per_page: int
    per_1k_tokens: int
    max_pages: int
    max_tokens: int
    plan: str = "basic"

    def __post_init__(self):
        for v in (self.name, self.provider, self.model):
            _id(v)
        for v in (self.per_page, self.per_1k_tokens, self.max_pages, self.max_tokens):
            if type(v) is not int or v < 0:
                raise ValueError("Route numbers must be non-negative integers")
        if self.plan != "basic":
            raise ValueError("Only Basic routes may be configured; Premium is disabled")

    def cost(self, pages, tokens):
        return pages * self.per_page + math.ceil(tokens * self.per_1k_tokens / 1000)


@dataclass(frozen=True)
class Limits:
    """Per-period caps for one scope. Zero means nothing is allowed (default)."""
    pages: int = 0
    tokens: int = 0
    spend: int = 0

    def __post_init__(self):
        for v in (self.pages, self.tokens, self.spend):
            if type(v) is not int or v < 0:
                raise ValueError("Limits must be non-negative integers")


@dataclass(frozen=True)
class GatewayConfig:
    """Loaded from server configuration only; never from a client or provider."""
    routes: dict
    institution_limits: dict = field(default_factory=dict)  # {(institution, period): Limits}
    user_limits: dict = field(default_factory=dict)         # {(institution, user_id, period): Limits}
    timezone: str = "UTC"

    def route(self, name):
        r = self.routes.get(name)
        if not isinstance(r, Route):
            raise PermissionError("ROUTE_NOT_ALLOWLISTED")
        return r

    def limits(self, institution, user_id):
        out = {}
        for p in PERIODS:
            out[("institution", p)] = self.institution_limits.get((institution, p), Limits())
            out[("user", p)] = self.user_limits.get((institution, user_id, p), Limits())
        return out


def _utc_now():
    return datetime.now(timezone.utc)


class UsageStore:
    """Durable ledger. One SQLite file per deployment; safe for several worker processes."""

    def __init__(self, path, *, clock=_utc_now):
        self.path, self.clock = path, clock
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=30000")
        db.row_factory = sqlite3.Row
        return db

    def _periods(self, tz):
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("Clock must be timezone-aware")
        local = now.astimezone(ZoneInfo(tz))
        return now.isoformat(), local.strftime("%Y-%m-%d"), local.strftime("%Y-%m")

    @staticmethod
    def _usage(db, where, args):
        row = db.execute(f"""SELECT COALESCE(SUM(pages),0) p,
            COALESCE(SUM(CASE WHEN state='SETTLED' THEN actual_tokens ELSE max_tokens END),0) t,
            COALESCE(SUM(CASE WHEN state='SETTLED' THEN actual_cost ELSE cost END),0) s
            FROM reservations WHERE state!='CANCELLED' AND {where}""", args).fetchone()
        return {"pages": row["p"], "tokens": row["t"], "spend": row["s"]}

    def reserve(self, request, *, user_id, route, cost, config):
        """Atomically check all four limits and record a reservation. Returns (row, created)."""
        digest = _digest(request, route.name, cost)
        now, day, month = self._periods(config.timezone)
        inst = request.scope.institution
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                old = db.execute("SELECT * FROM reservations WHERE idem=?", (request.idempotency_key,)).fetchone()
                if old is not None:
                    if old["request_digest"] != digest or old["user_id"] != user_id:
                        raise ValueError("Idempotency conflict")
                    db.execute("COMMIT")
                    return dict(old), False
                if db.execute("SELECT 1 FROM reservations WHERE job_id=?", (request.job_id,)).fetchone():
                    raise ValueError("Duplicate job")
                need = {"pages": request.pages, "tokens": request.max_tokens, "spend": cost}
                for (kind, period), lim in config.limits(inst, user_id).items():
                    key = day if period == "day" else month
                    col = "day" if period == "day" else "month"
                    where, args = f"institution=? AND {col}=?", [inst, key]
                    if kind == "user":
                        where, args = where + " AND user_id=?", args + [user_id]
                    used = self._usage(db, where, args)
                    for u in UNITS:
                        if used[u] + need[u] > getattr(lim, u):
                            raise QuotaExceeded(f"QUOTA_EXCEEDED:{kind}:{period}:{u}")
                db.execute("""INSERT INTO reservations(idem, job_id, request_digest, institution, encounter, user_id,
                    route, model, pages, max_tokens, cost, state, day, month, created_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,'RESERVED',?,?,?,?)""",
                           (request.idempotency_key, request.job_id, digest, inst, request.scope.encounter, user_id,
                            route.name, route.model, request.pages, request.max_tokens, cost, day, month, now, now))
                self._event(db, request.idempotency_key, None, "RESERVED", user_id, now)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
            return dict(db.execute("SELECT * FROM reservations WHERE idem=?", (request.idempotency_key,)).fetchone()), True

    def transition(self, idem, to_state, actor, *, allowed_from, actual_tokens=None, actual_cost=None, error=None):
        now = self.clock().isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT * FROM reservations WHERE idem=?", (idem,)).fetchone()
                if row is None:
                    raise ValueError("Unknown reservation")
                if row["state"] not in allowed_from or to_state not in LEGAL.get(row["state"], ()):
                    raise ValueError(f"Illegal transition {row['state']} -> {to_state}")
                if to_state == "SETTLED":
                    if actual_tokens > row["max_tokens"] or actual_cost > row["cost"]:
                        raise ValueError("Settlement exceeds reservation; retained for reconciliation")
                db.execute("""UPDATE reservations SET state=?, actual_tokens=COALESCE(?, actual_tokens),
                    actual_cost=COALESCE(?, actual_cost), error=COALESCE(?, error), updated_at=? WHERE idem=?""",
                           (to_state, actual_tokens, actual_cost, error, now, idem))
                self._event(db, idem, row["state"], to_state, actor, now)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
            return dict(db.execute("SELECT * FROM reservations WHERE idem=?", (idem,)).fetchone())

    @staticmethod
    def _event(db, idem, frm, to, actor, at):
        db.execute("INSERT INTO events(idem, from_state, to_state, actor, at) VALUES (?,?,?,?,?)", (idem, frm, to, actor, at))

    def get(self, idem):
        with self._connect() as db:
            row = db.execute("SELECT * FROM reservations WHERE idem=?", (idem,)).fetchone()
            return dict(row) if row else None

    def usage(self, institution, *, period, key, user_id=None):
        col = "day" if period == "day" else "month"
        where, args = f"institution=? AND {col}=?", [institution, key]
        if user_id is not None:
            where, args = where + " AND user_id=?", args + [user_id]
        with self._connect() as db:
            return self._usage(db, where, args)

    def events(self, idem):
        with self._connect() as db:
            return [dict(r) for r in db.execute("SELECT from_state, to_state, actor FROM events WHERE idem=? ORDER BY seq", (idem,))]

    def unresolved(self, institution):
        with self._connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT idem, job_id, state, updated_at FROM reservations WHERE institution=? AND state IN ('DISPATCHED','UNKNOWN')",
                (institution,))]


def _digest(request, route_name, cost):
    body = {"scope": [request.scope.institution, request.scope.encounter], "job_id": request.job_id,
            "source": request.source_sha256, "pages": request.pages, "max_tokens": request.max_tokens,
            "route": route_name, "cost": cost}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class AIGateway:
    """The only path from a resident's action to an AI provider call."""

    def __init__(self, store, config, registry, provider):
        if not isinstance(config, GatewayConfig):
            raise ValueError("GatewayConfig required")
        self.store, self.config, self.registry, self.provider = store, config, registry, provider

    def extract(self, principal, record, *, job_id, idempotency_key, source_sha256, pages, max_tokens, route="basic-default"):
        """Authorize, reserve, dispatch once, validate. Scope and requester come from the session/record."""
        require(principal, "ai_request", record, self.registry)
        r = self.config.route(route)
        if pages > r.max_pages or max_tokens > r.max_tokens:
            raise QuotaExceeded("QUOTA_EXCEEDED:route:request")
        request = AIRequest(Scope(record.institution, record.encounter), job_id, source_sha256, pages, max_tokens,
                            idempotency_key)
        cost = r.cost(pages, max_tokens)
        row, created = self.store.reserve(request, user_id=principal.user_id, route=r, cost=cost, config=self.config)
        if not created:
            # Replay: never dispatch again; report the recorded state.
            return {"job_id": job_id, "state": row["state"], "replay": True, "result": None}
        self.store.transition(idempotency_key, "DISPATCHED", "gateway", allowed_from=("RESERVED",))
        try:
            raw = self.provider(request, r.model)
        except NotDispatched:
            self.store.transition(idempotency_key, "CANCELLED", "gateway", allowed_from=("DISPATCHED",),
                                  error="NOT_DISPATCHED")
            return {"job_id": job_id, "state": "CANCELLED", "replay": False, "result": None}
        except Exception as exc:  # timeout, connection reset, crash: usage may have occurred
            self.store.transition(idempotency_key, "UNKNOWN", "gateway", allowed_from=("DISPATCHED",),
                                  error=type(exc).__name__[:64])
            return {"job_id": job_id, "state": "UNKNOWN", "replay": False, "result": None}
        try:
            result = validate_result(request, raw, authorized_scope=request.scope, approved_model=r.model)
        except ValueError:
            # Provider answered (so usage happened) but the answer is unusable: keep it counted.
            self.store.transition(idempotency_key, "UNKNOWN", "gateway", allowed_from=("DISPATCHED",),
                                  error="INVALID_RESULT")
            return {"job_id": job_id, "state": "UNKNOWN", "replay": False, "result": None}
        actual_cost = r.cost(pages, result["tokens"])
        self.store.transition(idempotency_key, "SETTLED", "gateway", allowed_from=("DISPATCHED",),
                              actual_tokens=result["tokens"], actual_cost=actual_cost)
        return {"job_id": job_id, "state": result["state"], "replay": False, "result": result}

    def reconcile(self, principal, record, idempotency_key, *, actual_tokens, outcome):
        """Operator resolves an UNKNOWN job from the provider's own usage report."""
        require(principal, "reconcile_usage", record, self.registry)
        row = self.store.get(idempotency_key)
        if row is None or row["institution"] != record.institution:
            raise PermissionError("WRONG_INSTITUTION")
        if outcome == "not_dispatched":
            return self.store.transition(idempotency_key, "CANCELLED", principal.user_id, allowed_from=("UNKNOWN",),
                                         error="RECONCILED_NOT_DISPATCHED")
        if outcome != "used" or type(actual_tokens) is not int or actual_tokens < 0:
            raise ValueError("Reconcile with outcome 'used' and integer tokens, or 'not_dispatched'")
        r = self.config.route(row["route"])
        return self.store.transition(idempotency_key, "SETTLED", principal.user_id, allowed_from=("UNKNOWN",),
                                     actual_tokens=actual_tokens, actual_cost=r.cost(row["pages"], actual_tokens))
