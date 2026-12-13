"""B02.5 tests: routing before reservation, provenance, bounded retries, draft jobs, metering. Synthetic only."""
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone

from dsa import ai_gateway
from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import AIGateway, GatewayConfig, Limits, NotDispatched, QuotaExceeded, Route, UsageStore
from dsa.audit_log import AuditLog
from dsa.evidence_ledger import Fact
from dsa.reconciliation import reconcile
from dsa.records import EncounterStore

INST, ENC, SHA = "synthetic-hospital", "fictional-encounter", "a" * 64
ROUTE = Route("basic-default", "mock", "mock-v1", per_page=10, per_1k_tokens=100, max_pages=10, max_tokens=2000,
              revision="r2026-12", media=("image", "pdf", "text"), approved=True)
BIG = Limits(50, 50000, 50000)


def cfg(**kw):
    base = dict(routes={"basic-default": ROUTE}, institution_limits={(INST, "day"): BIG, (INST, "month"): BIG},
                user_limits={(INST, u, p): BIG for u in ("res-1", "doc-1") for p in ("day", "month")})
    base.update(kw)
    return GatewayConfig(**base)


def extraction_result(request, model, tokens=100):
    return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": tokens,
            "export_allowed": False, "evidence": {"version": 2, "extraction": {
                "source_sha256": request.source_sha256, "encounter_id": request.scope.encounter, "candidates": [
                    {"field": "observation", "transcription": "fictional", "region": "page", "date_as_written": None,
                     "status": "UNVERIFIED"}]},
                "anchors": [[{"page": 1, "bbox": [0, 0, 1, 1], "source_sha256": request.source_sha256}]]}}


def F(id, field, value, day="2026-12-01", assertion="present"):
    return Fact(id, ENC, field, value, "synthetic-page", 1, "r", day, "x", assertion, INST)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usage.sqlite3")
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        self.store = UsageStore(self.path, clock=lambda: self.now)
        self.reg = SessionRegistry()
        self.rec = EncounterRecord(ENC, INST, {"res-1", "doc-1", "ops-1", "aud-1"})
        self.res = self.reg.start("res-1", INST, {"resident"})
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def gw(self, provider=None, config=None, available=True, draft_provider=None):
        def default(request, model):
            self.calls.append(request.job_id)
            return extraction_result(request, model)
        return AIGateway(self.store, config or cfg(), self.reg, provider or default,
                         availability=lambda r: available, draft_provider=draft_provider)

    def extract(self, g, n=1, **kw):
        args = dict(job_id=f"job-{n}", idempotency_key=f"key-{n}", source_sha256=SHA, pages=1, max_tokens=500)
        args.update(kw)
        return g.extract(self.res, self.rec, **args)


class RoutingTests(Base):
    def test_unavailable_reserves_nothing(self):
        for g, reason in [(self.gw(available=False), "PROVIDER_UNAVAILABLE"),
                          (self.gw(config=cfg(routes={"basic-default": replace(ROUTE, approved=False)})), "NO_APPROVED_MODEL")]:
            out = self.extract(g)
            self.assertEqual((out["state"], out["reason"]), ("UNAVAILABLE", reason))
        self.assertIsNone(self.store.get(INST, "key-1"))
        self.assertEqual(self.calls, [])

    def test_default_availability_is_closed(self):
        g = AIGateway(self.store, cfg(), self.reg, lambda r, m: self.fail("must not call"))
        self.assertEqual(self.extract(g)["reason"], "PROVIDER_UNAVAILABLE")

    def test_refusals_before_reservation(self):
        with self.assertRaises(PermissionError):
            self.extract(self.gw(config=cfg(plans={INST: "premium"})))
        with self.assertRaises(PermissionError):
            self.extract(self.gw(config=cfg(synthetic_only=False)))
        with self.assertRaises(QuotaExceeded):
            self.extract(self.gw(config=cfg(routes={"basic-default": replace(ROUTE, media=("pdf",))})), media="image")
        with self.assertRaises(QuotaExceeded):
            self.extract(self.gw(), pages=11)
        self.assertIsNone(self.store.get(INST, "key-1"))

    @unittest.skipIf(ai_gateway.select_basic is None, "GPT router (PR #20) not merged yet")
    def test_gpt_router_is_consulted(self):
        seen = []
        original = ai_gateway.select_basic

        def spy(*a, **k):
            seen.append(k["manifest"])
            return original(*a, **k)
        ai_gateway.select_basic = spy
        try:
            self.extract(self.gw())
        finally:
            ai_gateway.select_basic = original
        self.assertEqual((seen[0].provider, seen[0].model, seen[0].revision), ("mock", "mock-v1", "r2026-12"))


class ProvenanceTests(Base):
    def test_ledger_and_result_provenance(self):
        out = self.extract(self.gw())
        self.assertEqual(out["provenance"], {"provider": "mock", "model": "mock-v1", "revision": "r2026-12"})
        row = self.store.get(INST, "key-1")
        self.assertEqual((row["provider"], row["model"], row["revision"], row["result_state"]),
                         ("mock", "mock-v1", "r2026-12", "COMPLETED"))
        digest = hashlib.sha256(json.dumps(out["result"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(row["result_digest"], digest)


class RetryTests(Base):
    def test_provable_no_send_then_success(self):
        attempts = []

        def flaky(request, model):
            attempts.append(1)
            if len(attempts) == 1:
                raise NotDispatched()
            return extraction_result(request, model)
        g = self.gw(provider=flaky)
        self.assertEqual(self.extract(g)["state"], "RETRY_PENDING")
        self.assertEqual(self.extract(g)["state"], "COMPLETED")
        self.assertEqual([e["to_state"] for e in self.store.events(INST, "key-1")],
                         ["RESERVED", "DISPATCHED", "RESERVED", "DISPATCHED", "SETTLED"])
        self.assertEqual(self.store.get(INST, "key-1")["attempts"], 2)

    def test_unknown_is_never_retried_automatically(self):
        def timeout(request, model):
            self.calls.append(1)
            raise TimeoutError()
        g = self.gw(provider=timeout)
        self.assertEqual(self.extract(g)["state"], "UNKNOWN")
        self.assertEqual(self.extract(g)["state"], "UNKNOWN")
        self.assertEqual(len(self.calls), 1)

    def test_resume_after_crash_between_reserve_and_dispatch(self):
        g = self.gw()
        from contracts.ai_gateway_v1 import AIRequest, Scope
        req = AIRequest(Scope(INST, ENC), "job-1", SHA, 1, 500, "key-1")
        self.store.reserve(req, user_id="res-1", route=ROUTE, cost=ROUTE.cost(1, 500), config=g.config)
        self.assertEqual(self.extract(g)["state"], "COMPLETED")   # resumed exactly once
        self.assertEqual(self.calls, ["job-1"])

    def test_only_no_send_may_return_to_reserved(self):
        def timeout(request, model):
            raise TimeoutError()
        self.extract(self.gw(provider=timeout))
        with self.assertRaises(ValueError):
            self.store.transition(INST, "key-1", "RESERVED", "x", allowed_from=("UNKNOWN",), error="NOT_DISPATCHED")


class DraftJobTests(Base):
    def setUp(self):
        super().setUp()
        self.es = EncounterStore(self.rec, self.reg, AuditLog())
        for f in [F("d1", "diagnosis.primary", "Fictional pneumonia"), F("c1", "complaint.fever", "fever for 3 days"),
                  F("x1", "exam.edema", "pedal edema", assertion="absent")]:
            self.es.add_fact(self.res, f)

    def draft(self, provider, n=1, **kw):
        g = self.gw(draft_provider=provider)
        return g.draft(self.res, self.rec, self.es, job_id=f"draft-{n}", idempotency_key=f"dkey-{n}", max_tokens=800, **kw)

    def echo(self, extra=None, state="COMPLETED", kind=None):
        def provider(request, model, items):
            claims = {s: [dict(c) for c in cs] for s, cs in items.items()}
            if extra:
                claims.setdefault("hospital_course", []).append(extra)
            if kind:
                for cs in claims.values():
                    for c in cs:
                        c["kind"] = kind
            return {"version": 1, "job_id": request.job_id, "model": model, "state": state,
                    "claims": claims if state == "COMPLETED" else None, "tokens": 300, "export_allowed": False}
        return provider

    def test_faithful_draft_creates_verified_version_with_provenance(self):
        out = self.draft(self.echo())
        self.assertEqual(out["state"], "COMPLETED")
        self.assertEqual(out["verification"]["critical_count"], 0, out["verification"]["issues"])
        v = self.es.versions(self.res)[-1]
        self.assertEqual(v["provenance"]["model"], "mock-v1")
        row = self.store.get(INST, "dkey-1")
        self.assertEqual((row["kind"], row["state"], row["pages"]), ("draft", "SETTLED", 1))
        evidence = reconcile(ENC, self.es.facts(self.res), INST)["evidence_hash"]
        self.assertNotIn(evidence, json.dumps(self.store.metering(INST, month="2026-12")))

    def test_text_for_sections_without_evidence_is_reported_not_used(self):
        out = self.draft(self.echo(extra={"text": "Patient underwent hemodialysis.", "evidence_ids": ["d1"]}))
        self.assertEqual(out["ignored_sections"], ["hospital_course"])
        self.assertEqual(out["verification"]["critical_count"], 0)

    def test_hallucinated_draft_is_caught_and_cannot_be_approved(self):
        def liar(request, model, items):
            claims = {s: [dict(c) for c in cs] for s, cs in items.items()}
            claims["diagnoses"].append({"text": "Patient underwent hemodialysis.", "evidence_ids": ["d1"]})
            return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "claims": claims,
                    "tokens": 300, "export_allowed": False}
        out = self.draft(liar)
        self.assertGreater(out["verification"]["critical_count"], 0)
        doc = self.reg.start("doc-1", INST, {"treating_clinician"})
        with self.assertRaises(ValueError):
            self.es.approve(doc, out["version"], out["verification"]["major_issue_keys"], True)

    def test_invalid_envelope_or_kinds_stay_counted_and_make_no_version(self):
        before = len(self.es.versions(self.res))
        out = self.draft(self.echo(kind="conflict"))
        self.assertEqual(out["state"], "UNKNOWN")
        self.assertEqual(self.store.get(INST, "dkey-1")["error"], "INVALID_RESULT")
        self.assertEqual(len(self.es.versions(self.res)), before)

    def test_abstained_draft_settles_without_version(self):
        out = self.draft(self.echo(state="ABSTAINED"))
        self.assertEqual(out["state"], "ABSTAINED")
        self.assertEqual(self.store.get(INST, "dkey-1")["state"], "SETTLED")
        self.assertEqual(self.es.versions(self.res), [])

    def test_draft_bound_to_evidence_set(self):
        self.draft(self.echo())
        self.es.add_fact(self.res, F("l1", "lab.creatinine", {"value": 1.1, "unit": "mg/dL"}))
        with self.assertRaises(ValueError):    # same idempotency key, different evidence -> conflict
            self.draft(self.echo())

    def test_no_draft_provider_reserves_nothing(self):
        g = self.gw()
        out = g.draft(self.res, self.rec, self.es, job_id="draft-1", idempotency_key="dkey-1", max_tokens=800)
        self.assertEqual(out["reason"], "NO_DRAFT_PROVIDER")
        self.assertIsNone(self.store.get(INST, "dkey-1"))


class MeteringTests(Base):
    def test_metering_has_no_clinical_or_encounter_data_and_is_restricted(self):
        g = self.gw()
        self.extract(g)
        with self.assertRaises(PermissionError):
            g.metering(self.res, self.rec, month="2026-12")
        ops = self.reg.start("ops-1", INST, {"usage_operator"})
        aud = self.reg.start("aud-1", INST, {"auditor"})
        rows = g.metering(ops, self.rec, month="2026-12")
        self.assertEqual(rows, g.metering(aud, self.rec, month="2026-12"))
        self.assertEqual(set(rows[0]), set(ai_gateway.METERING_FIELDS))
        blob = json.dumps(rows)
        for forbidden in (ENC, SHA, "fictional", "observation"):
            self.assertNotIn(forbidden, blob)


class MigrationTests(Base):
    def test_older_ledger_is_upgraded_in_place(self):
        old = os.path.join(self.tmp.name, "old.sqlite3")
        db = sqlite3.connect(old)
        db.execute("""CREATE TABLE reservations (idem TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL,
            request_digest TEXT NOT NULL, institution TEXT NOT NULL, encounter TEXT NOT NULL, user_id TEXT NOT NULL,
            route TEXT NOT NULL, model TEXT NOT NULL, pages INTEGER NOT NULL, max_tokens INTEGER NOT NULL,
            cost INTEGER NOT NULL, state TEXT NOT NULL, actual_tokens INTEGER, actual_cost INTEGER, error TEXT,
            day TEXT NOT NULL, month TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        db.execute("INSERT INTO reservations VALUES ('k0','j0','d','%s','%s','res-1','basic-default','mock-v1',1,100,20,"
                   "'SETTLED',50,15,NULL,'2026-12-14','2026-12','t','t')" % (INST, ENC))
        db.commit()
        db.close()
        store = UsageStore(old, clock=lambda: self.now)
        self.assertEqual(store.usage(INST, period="day", key="2026-12-14")["tokens"], 50)
        self.assertIn("revision", store.get(INST, "k0"))
