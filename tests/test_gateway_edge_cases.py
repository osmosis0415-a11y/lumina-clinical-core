"""Durable accounting edge cases (pre-B03 verification). Synthetic only; providers are local stubs."""
import os
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from contracts.ai_gateway_v1 import AIRequest, Scope
from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import AIGateway, GatewayConfig, Limits, QuotaExceeded, Route, UsageStore

A, B, ENC, SHA = "hospital-a", "hospital-b", "case-1", "a" * 64
ROUTE = Route("basic-default", "mock", "mock-v1", per_page=10, per_1k_tokens=100, max_pages=10, max_tokens=1000,
              revision="r1", approved=True)
BIG = Limits(100, 100000, 100000)


def cfg(route=ROUTE, inst=BIG, user=BIG, **kw):
    return GatewayConfig(routes={"basic-default": route},
                         institution_limits={(i, p): inst for i in (A, B) for p in ("day", "month")},
                         user_limits={(i, u, p): user for i in (A, B) for u in ("res-a", "res-b", "res-a2")
                                      for p in ("day", "month")}, **kw)


def result(request, model, tokens=200):
    return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": tokens,
            "export_allowed": False, "evidence": {"version": 2, "extraction": {
                "source_sha256": request.source_sha256, "encounter_id": request.scope.encounter, "candidates": [
                    {"field": "observation", "transcription": "fictional", "region": "page", "date_as_written": None,
                     "status": "UNVERIFIED"}]},
                "anchors": [[{"page": 1, "bbox": [0, 0, 1, 1], "source_sha256": request.source_sha256}]]}}


def _claim_in_process(args):
    path, = args
    store = UsageStore(path)
    try:
        store.transition(A, "key-1", "DISPATCHED", "worker", allowed_from=("RESERVED",))
        return True
    except ValueError:
        return False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usage.sqlite3")
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        self.store = UsageStore(self.path, clock=lambda: self.now)
        self.reg = SessionRegistry()
        self.rec_a = EncounterRecord(ENC, A, {"res-a", "res-a2", "ops-a"})
        self.rec_b = EncounterRecord(ENC, B, {"res-b", "ops-b"})
        self.res_a = self.reg.start("res-a", A, {"resident"})
        self.res_b = self.reg.start("res-b", B, {"resident"})
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def gw(self, config=None, tokens=200):
        def provider(request, model):
            self.calls.append((request.scope.institution, request.job_id))
            return result(request, model, tokens)
        return AIGateway(self.store, config or cfg(), self.reg, provider, availability=lambda r: True)

    def run_job(self, g, who, rec, n=1, **kw):
        args = dict(job_id=f"job-{n}", idempotency_key=f"key-{n}", source_sha256=SHA, pages=1, max_tokens=1000)
        args.update(kw)
        return g.extract(who, rec, **args)


class NamespaceTests(Base):
    def test_same_keys_in_two_hospitals_are_independent(self):
        g = self.gw()
        self.assertEqual(self.run_job(g, self.res_a, self.rec_a)["state"], "COMPLETED")
        self.assertEqual(self.run_job(g, self.res_b, self.rec_b, source_sha256="b" * 64)["state"], "COMPLETED")
        self.assertEqual(sorted(self.calls), [(A, "job-1"), (B, "job-1")])
        self.assertIsNotNone(self.store.get(B, "key-1"))
        self.assertNotEqual(self.store.get(A, "key-1")["request_digest"], self.store.get(B, "key-1")["request_digest"])

    def test_other_hospital_cannot_reconcile_or_see(self):
        def crash(request, model):
            raise TimeoutError()
        g = AIGateway(self.store, cfg(), self.reg, crash, availability=lambda r: True)
        self.run_job(g, self.res_a, self.rec_a)
        ops_b = self.reg.start("ops-b", B, {"usage_operator"})
        with self.assertRaises(PermissionError):
            g.reconcile(ops_b, self.rec_b, "key-1", actual_tokens=1, outcome="used")
        self.assertEqual(g.metering(ops_b, self.rec_b, month="2026-12"), [])
        self.assertEqual(self.store.get(A, "key-1")["state"], "UNKNOWN")

    def test_same_key_other_user_same_hospital_conflicts(self):
        g = self.gw()
        self.run_job(g, self.res_a, self.rec_a)
        res_a2 = self.reg.start("res-a2", A, {"resident"})
        with self.assertRaises(ValueError):
            self.run_job(g, res_a2, self.rec_a)


class BindingTests(Base):
    def test_rate_change_after_reservation_does_not_change_settlement(self):
        def crash(request, model):
            raise TimeoutError()
        g = AIGateway(self.store, cfg(), self.reg, crash, availability=lambda r: True)
        self.run_job(g, self.res_a, self.rec_a)                                   # UNKNOWN, rates bound
        dearer = AIGateway(self.store, cfg(route=replace(ROUTE, per_1k_tokens=900)), self.reg, crash,
                           availability=lambda r: True)
        ops = self.reg.start("ops-a", A, {"usage_operator"})
        row = dearer.reconcile(ops, self.rec_a, "key-1", actual_tokens=500, outcome="used")
        self.assertEqual(row["actual_cost"], 10 + 50)                             # reserved rates, not 450

    def test_route_change_before_resume_cancels_without_dispatch(self):
        req = AIRequest(Scope(A, ENC), "job-1", SHA, 1, 1000, "key-1")
        self.store.reserve(req, user_id="res-a", route=ROUTE, cost=ROUTE.cost(1, 1000), config=cfg())
        g = self.gw(config=cfg(route=replace(ROUTE, revision="r2")))
        out = self.run_job(g, self.res_a, self.rec_a)
        self.assertEqual((out["state"], out["reason"]), ("CANCELLED", "ROUTE_CHANGED"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.usage(A, period="day", key="2026-12-14")["tokens"], 0)

    def test_settlement_at_exact_reservation_and_zero_tokens(self):
        self.assertEqual(self.run_job(self.gw(tokens=1000), self.res_a, self.rec_a, n=1)["state"], "COMPLETED")
        self.assertEqual(self.store.get(A, "key-1")["actual_cost"], self.store.get(A, "key-1")["cost"])
        self.assertEqual(self.run_job(self.gw(tokens=0), self.res_a, self.rec_a, n=2)["state"], "COMPLETED")
        self.assertEqual(self.store.get(A, "key-2")["actual_cost"], 10)

    def test_settlement_type_checks(self):
        req = AIRequest(Scope(A, ENC), "job-9", SHA, 1, 1000, "key-9")
        self.store.reserve(req, user_id="res-a", route=ROUTE, cost=ROUTE.cost(1, 1000), config=cfg())
        self.store.transition(A, "key-9", "DISPATCHED", "t", allowed_from=("RESERVED",))
        for bad in (True, -1, 1.5, None, 1001):
            with self.subTest(bad=bad), self.assertRaises((ValueError, TypeError)):
                self.store.transition(A, "key-9", "SETTLED", "t", allowed_from=("DISPATCHED",), actual_tokens=bad)
        self.assertEqual(self.store.get(A, "key-9")["state"], "DISPATCHED")


class BoundaryTests(Base):
    def test_exact_limit_allowed_one_more_refused(self):
        exact = Limits(2, 2000, ROUTE.cost(1, 1000) * 2)
        g = self.gw(config=cfg(inst=exact), tokens=1000)
        self.run_job(g, self.res_a, self.rec_a, n=1)
        self.run_job(g, self.res_a, self.rec_a, n=2)
        with self.assertRaises(QuotaExceeded):
            self.run_job(g, self.res_a, self.rec_a, n=3, max_tokens=1)

    def test_usage_counts_in_the_period_it_was_reserved(self):
        def crash(request, model):
            raise TimeoutError()
        g = AIGateway(self.store, cfg(), self.reg, crash, availability=lambda r: True)
        self.now = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
        self.run_job(g, self.res_a, self.rec_a)
        self.now += timedelta(minutes=5)                                          # January
        ops = self.reg.start("ops-a", A, {"usage_operator"})
        g.reconcile(ops, self.rec_a, "key-1", actual_tokens=100, outcome="used")
        self.assertEqual(self.store.usage(A, period="month", key="2026-12")["tokens"], 100)
        self.assertEqual(self.store.usage(A, period="month", key="2027-01")["tokens"], 0)

    def test_naive_clock_writes_nothing(self):
        store = UsageStore(self.path, clock=lambda: datetime(2026, 12, 14, 10, 0))
        g = AIGateway(store, cfg(), self.reg, lambda r, m: self.fail("no call"), availability=lambda r: True)
        with self.assertRaises(ValueError):
            self.run_job(g, self.res_a, self.rec_a)
        self.assertIsNone(self.store.get(A, "key-1"))

    def test_unbounded_rates_refused(self):
        for changes in ({"per_page": 10**10}, {"max_tokens": 10**6}, {"max_pages": 101}, {"per_1k_tokens": True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(ROUTE, **changes)

    def test_reconcile_only_unknown(self):
        self.run_job(self.gw(), self.res_a, self.rec_a)
        ops = self.reg.start("ops-a", A, {"usage_operator"})
        with self.assertRaises(ValueError):
            self.gw().reconcile(ops, self.rec_a, "key-1", actual_tokens=1, outcome="used")


class ConcurrencyTests(Base):
    def test_only_one_process_can_claim_a_reserved_job(self):
        req = AIRequest(Scope(A, ENC), "job-1", SHA, 1, 1000, "key-1")
        self.store.reserve(req, user_id="res-a", route=ROUTE, cost=ROUTE.cost(1, 1000), config=cfg())
        with ProcessPoolExecutor(max_workers=6) as pool:
            wins = sum(pool.map(_claim_in_process, [(self.path,)] * 12))
        self.assertEqual(wins, 1)
        self.assertEqual(self.store.get(A, "key-1")["attempts"], 1)
