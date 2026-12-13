"""Server-side AI gateway with durable usage accounting (B02 / B02.5, Claude).

Builds on GPT's contracts (contracts/ai_gateway_v1.py, contracts/usage_v1.py and,
when present, contracts/model_router_v1.py):
- durable, transactional accounting in SQLite (WAL, BEGIN IMMEDIATE): safe across
  worker processes and restarts;
- limits per user AND per institution, per day AND per month, all checked in one
  transaction before any provider call; every limit defaults to zero (no dispatch);
- routing before reservation: allowlisted route, approved model, provider available,
  media and size within capability, Basic plan only; GPT's select_basic is applied
  in addition when installed;
- dispatch state is recorded BEFORE the provider is called, so a crash can never
  release usage that may have been spent; uncertain outcomes stay counted (UNKNOWN)
  until an operator reconciles them; only a provable no-send returns the job to
  RESERVED for a bounded retry;
- provenance (provider, model, revision, result digest) recorded per job;
- actual cost from trusted configured rates only; never from provider or client;
- scope (institution, encounter) and requester come from the authenticated session;
- extraction jobs and narrative draft jobs share the same accounting path.

Synthetic BUILD reference: no provider is configured or called here; providers are
injected callables. Ledger rows and metering records hold identifiers, digests and
numbers only - never clinical text, transcriptions, file names, and metering omits
encounter ids. Not production billing.
"""
import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from contracts.ai_gateway_v1 import AIRequest, Scope, validate_result, _id
from dsa.access_control import require, authorize
from dsa.reconciliation import reconcile

try:  # GPT B02.3 router (PR #20). Absent -> the gateway's own checks below still apply.
    from contracts.model_router_v1 import ModelManifest, select_basic
except ImportError:  # depends on merge order
    ModelManifest = select_basic = None

STATES = ("RESERVED", "DISPATCHED", "SETTLED", "CANCELLED", "UNKNOWN")
# Monotonic state machine enforced by the store itself; SETTLED and CANCELLED are terminal.
# DISPATCHED -> RESERVED is allowed only for a provable no-send (bounded retry).
LEGAL = {"RESERVED": {"DISPATCHED", "CANCELLED"}, "DISPATCHED": {"SETTLED", "UNKNOWN", "CANCELLED", "RESERVED"},
         "UNKNOWN": {"SETTLED", "CANCELLED"}}
UNITS = ("pages", "tokens", "spend")
PERIODS = ("day", "month")
MAX_ATTEMPTS = 3
COLUMNS = {
    "idem": "TEXT PRIMARY KEY", "job_id": "TEXT UNIQUE NOT NULL", "kind": "TEXT NOT NULL DEFAULT 'extract'",
    "request_digest": "TEXT NOT NULL", "institution": "TEXT NOT NULL", "encounter": "TEXT NOT NULL",
    "user_id": "TEXT NOT NULL", "route": "TEXT NOT NULL", "provider": "TEXT NOT NULL DEFAULT ''",
    "model": "TEXT NOT NULL", "revision": "TEXT NOT NULL DEFAULT ''", "pages": "INTEGER NOT NULL",
    "max_tokens": "INTEGER NOT NULL", "cost": "INTEGER NOT NULL", "state": "TEXT NOT NULL",
    "attempts": "INTEGER NOT NULL DEFAULT 0", "max_attempts": "INTEGER NOT NULL DEFAULT 1",
    "actual_tokens": "INTEGER", "actual_cost": "INTEGER", "result_state": "TEXT", "result_digest": "TEXT",
    "error": "TEXT", "day": "TEXT NOT NULL", "month": "TEXT NOT NULL", "created_at": "TEXT NOT NULL",
    "updated_at": "TEXT NOT NULL",
}
SCHEMA = ("CREATE TABLE IF NOT EXISTS reservations (" + ", ".join(f"{k} {v}" for k, v in COLUMNS.items()) + ");"
          """
CREATE INDEX IF NOT EXISTS r_inst ON reservations(institution, day, month);
CREATE INDEX IF NOT EXISTS r_user ON reservations(institution, user_id, day, month);
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, idem TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,
  actor TEXT NOT NULL, at TEXT NOT NULL);
""")
METERING_FIELDS = ("job_id", "kind", "institution", "user_id", "route", "provider", "model", "revision", "pages",
                   "max_tokens", "actual_tokens", "cost", "actual_cost", "state", "attempts", "day", "month")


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
    revision: str = "unversioned"
    media: tuple = ("image", "pdf")
    approved: bool = False          # model approval for this route; default closed

    def __post_init__(self):
        for v in (self.name, self.provider, self.model, self.revision):
            _id(v)
        for v in (self.per_page, self.per_1k_tokens, self.max_pages, self.max_tokens):
            if type(v) is not int or v < 0:
                raise ValueError("Route numbers must be non-negative integers")
        if self.plan != "basic":
            raise ValueError("Only Basic routes may be configured; Premium is disabled")
        if type(self.media) is not tuple or not self.media or not set(self.media) <= {"image", "pdf", "text"}:
            raise ValueError("Invalid route media")
        if type(self.approved) is not bool:
            raise ValueError("Invalid approval flag")

    def cost(self, pages, tokens):
        return pages * self.per_page + math.ceil(tokens * self.per_1k_tokens / 1000)

    def manifest(self):
        if ModelManifest is None:
            return None
        return ModelManifest(self.provider, self.model, self.revision, self.media, max(1, self.max_pages),
                             max(1, self.max_tokens), self.approved)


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
    plans: dict = field(default_factory=dict)               # {institution: "basic"}; absent -> "basic"
    synthetic_only: bool = True                            # BUILD: fictional data only
    max_attempts: int = 2

    def route(self, name):
        r = self.routes.get(name)
        if not isinstance(r, Route):
            raise PermissionError("ROUTE_NOT_ALLOWLISTED")
        return r

    def plan(self, institution):
        return self.plans.get(institution, "basic")

    def limits(self, institution, user_id):
        out = {}
        for p in PERIODS:
            out[("institution", p)] = self.institution_limits.get((institution, p), Limits())
            out[("user", p)] = self.user_limits.get((institution, user_id, p), Limits())
        return out


def _utc_now():
    return datetime.now(timezone.utc)


def _canon_digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class UsageStore:
    """Durable ledger. One SQLite file per deployment; safe for several worker processes on one host."""

    def __init__(self, path, *, clock=_utc_now):
        self.path, self.clock = path, clock
        with self._connect() as db:
            db.executescript(SCHEMA)
            have = {r["name"] for r in db.execute("PRAGMA table_info(reservations)")}
            for col, decl in COLUMNS.items():   # forward-only migration of older ledgers
                if col not in have:
                    db.execute(f"ALTER TABLE reservations ADD COLUMN {col} {decl.replace('UNIQUE ', '')}")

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

    def reserve(self, request, *, user_id, route, cost, config, kind="extract"):
        """Atomically check all four limits and record a reservation. Returns (row, created)."""
        digest = _digest(request, route.name, cost, kind)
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
                for (scope_kind, period), lim in config.limits(inst, user_id).items():
                    key = day if period == "day" else month
                    col = "day" if period == "day" else "month"
                    where, args = f"institution=? AND {col}=?", [inst, key]
                    if scope_kind == "user":
                        where, args = where + " AND user_id=?", args + [user_id]
                    used = self._usage(db, where, args)
                    for u in UNITS:
                        if used[u] + need[u] > getattr(lim, u):
                            raise QuotaExceeded(f"QUOTA_EXCEEDED:{scope_kind}:{period}:{u}")
                db.execute("""INSERT INTO reservations(idem, job_id, kind, request_digest, institution, encounter,
                    user_id, route, provider, model, revision, pages, max_tokens, cost, state, attempts, max_attempts,
                    day, month, created_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'RESERVED',0,?,?,?,?,?)""",
                           (request.idempotency_key, request.job_id, kind, digest, inst, request.scope.encounter,
                            user_id, route.name, route.provider, route.model, route.revision, request.pages,
                            request.max_tokens, cost, max(1, min(config.max_attempts, MAX_ATTEMPTS)), day, month,
                            now, now))
                self._event(db, request.idempotency_key, None, "RESERVED", user_id, now)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
            return dict(db.execute("SELECT * FROM reservations WHERE idem=?", (request.idempotency_key,)).fetchone()), True

    def transition(self, idem, to_state, actor, *, allowed_from, actual_tokens=None, actual_cost=None, error=None,
                   result_state=None, result_digest=None):
        now = self.clock().isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT * FROM reservations WHERE idem=?", (idem,)).fetchone()
                if row is None:
                    raise ValueError("Unknown reservation")
                if row["state"] not in allowed_from or to_state not in LEGAL.get(row["state"], ()):
                    raise ValueError(f"Illegal transition {row['state']} -> {to_state}")
                if to_state == "DISPATCHED" and row["attempts"] >= row["max_attempts"]:
                    raise ValueError("Attempt limit reached")
                if to_state == "RESERVED" and error != "NOT_DISPATCHED":
                    raise ValueError("Only a provable no-send may return a job to RESERVED")
                if to_state == "SETTLED":
                    if actual_tokens > row["max_tokens"] or actual_cost > row["cost"]:
                        raise ValueError("Settlement exceeds reservation; retained for reconciliation")
                attempts = row["attempts"] + (1 if to_state == "DISPATCHED" else 0)
                db.execute("""UPDATE reservations SET state=?, attempts=?, actual_tokens=COALESCE(?, actual_tokens),
                    actual_cost=COALESCE(?, actual_cost), error=COALESCE(?, error),
                    result_state=COALESCE(?, result_state), result_digest=COALESCE(?, result_digest), updated_at=?
                    WHERE idem=?""",
                           (to_state, attempts, actual_tokens, actual_cost, error, result_state, result_digest, now, idem))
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

    def metering(self, institution, *, month):
        """Billing/metering export: identifiers and numbers only. No encounter ids, no clinical text."""
        cols = ", ".join(METERING_FIELDS)
        with self._connect() as db:
            return [dict(r) for r in db.execute(
                f"SELECT {cols} FROM reservations WHERE institution=? AND month=? ORDER BY created_at, job_id",
                (institution, month))]


def _digest(request, route_name, cost, kind="extract"):
    body = {"scope": [request.scope.institution, request.scope.encounter], "job_id": request.job_id,
            "source": request.source_sha256, "pages": request.pages, "max_tokens": request.max_tokens,
            "route": route_name, "cost": cost, "kind": kind}
    return _canon_digest(body)


def validate_draft_result(request, result, *, approved_model, sections):
    """Backend check for a narrative draft job result (proposed draft-result-v1; GPT to codify).

    Shape: {"version":1,"job_id","model","state":"COMPLETED"|"ABSTAINED"|"FAILED",
            "claims":{section:[{"text","evidence_ids","kind"}]} or null,"tokens","export_allowed":false}.
    The claims are still untrusted: dsa.claim_verifier checks every one afterwards.
    """
    keys = {"version", "job_id", "model", "state", "claims", "tokens", "export_allowed"}
    if not isinstance(result, dict) or set(result) != keys:
        raise ValueError("Invalid draft result envelope")
    if type(result["version"]) is not int or result["version"] != 1 or result["job_id"] != request.job_id:
        raise ValueError("Job mismatch")
    if result["model"] != approved_model or result["export_allowed"] is not False:
        raise ValueError("Unapproved model or export")
    if type(result["tokens"]) is not int or not 0 <= result["tokens"] <= request.max_tokens:
        raise ValueError("Invalid token count")
    if result["state"] not in ("COMPLETED", "ABSTAINED", "FAILED"):
        raise ValueError("Invalid terminal state")
    if result["state"] != "COMPLETED":
        if result["claims"] is not None:
            raise ValueError("Non-success cannot supply claims")
        return result
    claims = result["claims"]
    if not isinstance(claims, dict) or not set(claims) <= set(sections):
        raise ValueError("Claims must be keyed by known sections")
    for items in claims.values():
        if not isinstance(items, list) or len(items) > 200:
            raise ValueError("Invalid section claims")
        for c in items:
            if not isinstance(c, dict) or set(c) - {"text", "evidence_ids", "kind"} or c.get("kind", "fact") not in ("fact", "uncertain"):
                raise ValueError("Invalid claim; drafts may hold only fact/uncertain claims")
    return result


class AIGateway:
    """The only path from a resident's action to an AI provider call."""

    def __init__(self, store, config, registry, provider, *, availability=None, draft_provider=None):
        if not isinstance(config, GatewayConfig):
            raise ValueError("GatewayConfig required")
        self.store, self.config, self.registry = store, config, registry
        self.provider, self.draft_provider = provider, draft_provider
        self.availability = availability or (lambda route: False)   # unknown health -> unavailable

    # -- routing ---------------------------------------------------------------
    def _route(self, request, route_name, media):
        """Return (route, None) when dispatch may proceed to reservation, else (None, decision)."""
        r = self.config.route(route_name)
        if self.config.plan(request.scope.institution) != "basic" or r.plan != "basic":
            raise PermissionError("ENTITLEMENT_DENIED")
        if self.config.synthetic_only is not True:
            raise PermissionError("SYNTHETIC_ONLY")   # BUILD: real-data dispatch is not authorized
        if not r.approved:
            return None, {"state": "UNAVAILABLE", "reason": "NO_APPROVED_MODEL"}
        if self.availability(r) is not True:
            return None, {"state": "UNAVAILABLE", "reason": "PROVIDER_UNAVAILABLE"}
        if media not in r.media or request.pages > r.max_pages or request.max_tokens > r.max_tokens:
            raise QuotaExceeded("CAPABILITY_LIMIT")
        if select_basic is not None:   # GPT's router as an additional, independent check
            decision = select_basic(request, authorized_scope=request.scope, plan="basic", media=media,
                                    manifest=r.manifest(), available=True, synthetic=True)
            if decision.state == "UNAVAILABLE":
                return None, {"state": "UNAVAILABLE", "reason": decision.reason}
            if decision.state != "READY":
                raise PermissionError(decision.reason)
        return r, None

    def _begin(self, principal, record, *, kind, job_id, idempotency_key, source_sha256, pages, max_tokens, route, media):
        require(principal, "ai_request", record, self.registry)
        request = AIRequest(Scope(record.institution, record.encounter), job_id, source_sha256, pages, max_tokens,
                            idempotency_key)
        r, unavailable = self._route(request, route, media)
        if unavailable:
            # Nothing reserved, nothing sent; the client may queue and retry later.
            return request, None, dict(unavailable, job_id=job_id, replay=False, result=None)
        row, created = self.store.reserve(request, user_id=principal.user_id, route=r, cost=r.cost(pages, max_tokens),
                                          config=self.config, kind=kind)
        if not created and row["state"] != "RESERVED":
            # Replay of a job already dispatched or finished: never dispatch again.
            return request, None, {"job_id": job_id, "state": row["state"], "replay": True, "result": None}
        try:   # RESERVED (new, or resumed after a crash / provable no-send): claim it atomically
            self.store.transition(idempotency_key, "DISPATCHED", "gateway", allowed_from=("RESERVED",))
        except ValueError as exc:
            state = self.store.get(idempotency_key)["state"]
            if "Attempt limit" in str(exc):
                self.store.transition(idempotency_key, "CANCELLED", "gateway", allowed_from=("RESERVED",),
                                      error="ATTEMPTS_EXHAUSTED")
                state = "CANCELLED"
            return request, None, {"job_id": job_id, "state": state, "replay": True, "result": None}
        return request, r, None

    def _call(self, request, fn, *args):
        """Run the provider once. Returns (raw, outcome); outcome is None when the provider answered."""
        key = request.idempotency_key
        try:
            return fn(*args), None
        except NotDispatched:
            row = self.store.get(key)
            if row["attempts"] < row["max_attempts"]:
                self.store.transition(key, "RESERVED", "gateway", allowed_from=("DISPATCHED",), error="NOT_DISPATCHED")
                return None, "RETRY_PENDING"
            self.store.transition(key, "CANCELLED", "gateway", allowed_from=("DISPATCHED",), error="NOT_DISPATCHED")
            return None, "CANCELLED"
        except Exception as exc:  # timeout, connection reset, crash: usage may have occurred
            self.store.transition(key, "UNKNOWN", "gateway", allowed_from=("DISPATCHED",), error=type(exc).__name__[:64])
            return None, "UNKNOWN"

    def _settle(self, request, r, result):
        self.store.transition(request.idempotency_key, "SETTLED", "gateway", allowed_from=("DISPATCHED",),
                              actual_tokens=result["tokens"], actual_cost=r.cost(request.pages, result["tokens"]),
                              result_state=result["state"], result_digest=_canon_digest(result))

    def _invalid(self, request):
        # Provider answered (so usage happened) but the answer is unusable: keep it counted.
        self.store.transition(request.idempotency_key, "UNKNOWN", "gateway", allowed_from=("DISPATCHED",),
                              error="INVALID_RESULT")
        return {"job_id": request.job_id, "state": "UNKNOWN", "replay": False, "result": None}

    # -- jobs -------------------------------------------------------------------
    def extract(self, principal, record, *, job_id, idempotency_key, source_sha256, pages, max_tokens,
                route="basic-default", media="image"):
        """Authorize, route, reserve, dispatch at most once per attempt, validate."""
        request, r, early = self._begin(principal, record, kind="extract", job_id=job_id,
                                        idempotency_key=idempotency_key, source_sha256=source_sha256, pages=pages,
                                        max_tokens=max_tokens, route=route, media=media)
        if early:
            return early
        raw, outcome = self._call(request, self.provider, request, r.model)
        if outcome:
            return {"job_id": job_id, "state": outcome, "replay": False, "result": None}
        try:
            result = validate_result(request, raw, authorized_scope=request.scope, approved_model=r.model)
        except ValueError:
            return self._invalid(request)
        self._settle(request, r, result)
        return {"job_id": job_id, "state": result["state"], "replay": False, "result": result,
                "provenance": {"provider": r.provider, "model": r.model, "revision": r.revision}}

    def draft(self, principal, record, encounter_store, *, job_id, idempotency_key, max_tokens,
              department="general_medicine", route="basic-default"):
        """Narrative draft job: the AI rewrites evidence-linked claims; every claim is then verified.

        The request is bound to the current evidence hash, so a draft cannot be produced for a
        different evidence set. Abstained or failed jobs produce no AI text.
        """
        require(principal, "draft", record, self.registry)
        if (encounter_store.record.encounter, encounter_store.record.institution) != (record.encounter, record.institution):
            raise PermissionError("WRONG_ENCOUNTER")
        if self.draft_provider is None:
            return {"job_id": job_id, "state": "UNAVAILABLE", "reason": "NO_DRAFT_PROVIDER", "replay": False, "result": None}
        from dsa.narrative import PROFILES
        if department not in PROFILES:
            raise ValueError("Unsupported department profile")
        facts = encounter_store.facts(principal)
        evidence_hash = reconcile(record.encounter, facts, record.institution)["evidence_hash"]
        request, r, early = self._begin(principal, record, kind="draft", job_id=job_id, idempotency_key=idempotency_key,
                                        source_sha256=evidence_hash, pages=1, max_tokens=max_tokens, route=route,
                                        media="text")
        if early:
            return early
        base = encounter_store.preview_claims(principal, department=department)
        items = {}
        for c in base:
            if c["kind"] in ("fact", "uncertain"):
                items.setdefault(c["section"], []).append({k: c[k] for k in ("text", "evidence_ids", "kind")})
        raw, outcome = self._call(request, self.draft_provider, request, r.model, items)
        if outcome:
            return {"job_id": job_id, "state": outcome, "replay": False, "result": None}
        try:
            result = validate_draft_result(request, raw, approved_model=r.model, sections=PROFILES[department]["sections"])
        except ValueError:
            return self._invalid(request)
        self._settle(request, r, result)
        provenance = {"provider": r.provider, "model": r.model, "revision": r.revision, "job_id": job_id,
                      "result_state": result["state"]}
        if result["state"] != "COMPLETED":
            return {"job_id": job_id, "state": result["state"], "replay": False, "provenance": provenance}
        proposed = result["claims"]
        # AI text for sections with no verified evidence is never used; report it instead of dropping it silently.
        ignored = sorted(s for s, cs in proposed.items() if cs and s not in items)

        def generator(section, section_items):
            return proposed.get(section, section_items)
        version = encounter_store.draft(principal, department=department, generator=generator, provenance=provenance)
        return {"job_id": job_id, "state": result["state"], "replay": False, "version": version["version"],
                "verification": version["verification"], "provenance": provenance,
                "generator_error": version.get("generator_error"), "ignored_sections": ignored}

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

    def metering(self, principal, record, *, month):
        """Clinical-text-free usage export for the institution (usage operators and auditors only)."""
        if not any(authorize(principal, a, record, self.registry)[0] for a in ("reconcile_usage", "view_audit")):
            raise PermissionError("ROLE_NOT_PERMITTED")
        return self.store.metering(record.institution, month=month)
