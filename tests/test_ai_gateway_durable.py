"""Durable AI gateway accounting tests. Synthetic only; the provider is a local stub, no network."""
import os
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

from contracts.ai_gateway_v1 import AIRequest, Scope
from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import (AIGateway, GatewayConfig, Limits, NotDispatched, QuotaExceeded, Route, UsageStore)

INST, ENC, SHA = "synthetic-hospital", "fictional-encounter", "a" * 64
ROUTE = Route("basic-default", "mock", "mock-v1", per_page=10, per_1k_tokens=100, max_pages=10, max_tokens=1000,
              approved=True)


def config(inst_day=Limits(5, 3000, 3000), user_day=Limits(5, 3000, 3000), month=None, tz="UTC"):
    month = month or Limits(50, 30000, 3000)
    return GatewayConfig(routes={"basic-default": ROUTE},
                         institution_limits={(INST, "day"): inst_day, (INST, "month"): month},
                         user_limits={(INST, "res-1", "day"): user_day, (INST, "res-1", "month"): month,
                                      (INST, "res-2", "day"): user_day, (INST, "res-2", "month"): month},
                         timezone=tz)


def good_result(request, model, tokens=200):
    return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": tokens,
            "export_allowed": False, "evidence": {"version": 2, "extraction": {
                "source_sha256": request.source_sha256, "encounter_id": request.scope.encounter, "candidates": [
                    {"field": "observation", "transcription": "fictional", "region": "page", "date_as_written": None,
                     "status": "UNVERIFIED"}]},
                "anchors": [[{"page": 1, "bbox": [0, 0, 1, 1], "source_sha256": request.source_sha256}]]}}


def _reserve_in_process(args):
    path, i = args
    store = UsageStore(path)
    req = AIRequest(Scope(INST, ENC), f"job-{i}", SHA, 1, 1000, f"key-{i}")
    try:
        return store.reserve(req, user_id="res-1", route=ROUTE, cost=ROUTE.cost(1, 1000), config=config())[1]
    except QuotaExceeded:
        return False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usage.sqlite3")
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        self.store = UsageStore(self.path, clock=lambda: self.now)
        self.reg = SessionRegistry()
        self.rec = EncounterRecord(ENC, INST, {"res-1", "res-2", "ops-1"})
        self.res = self.reg.start("res-1", INST, {"resident"})
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def gateway(self, provider=None, cfg=None, full=False):
        def default(request, model):
            self.calls.append(request.job_id)
            return good_result(request, model, request.max_tokens if full else 200)
        return AIGateway(self.store, cfg or config(), self.reg, provider or default, availability=lambda r: True)

    def extract(self, gw, n, who=None, tokens=1000, pages=1):
        return gw.extract(who or self.res, self.rec, job_id=f"job-{n}", idempotency_key=f"key-{n}",
                          source_sha256=SHA, pages=pages, max_tokens=tokens)


class GatewayFlowTests(Base):
    def test_success_settles_from_trusted_rates(self):
        out = self.extract(self.gateway(), 1)
        self.assertEqual(out["state"], "COMPLETED")
        self.assertEqual(out["result"]["evidence"]["extraction"]["candidates"][0]["status"], "UNVERIFIED")
        row = self.store.get(INST, "key-1")
        self.assertEqual((row["state"], row["actual_tokens"], row["actual_cost"]), ("SETTLED", 200, 10 + 20))
        self.assertEqual([e["to_state"] for e in self.store.events(INST, "key-1")], ["RESERVED", "DISPATCHED", "SETTLED"])

    def test_replay_never_dispatches_twice(self):
        gw = self.gateway()
        self.extract(gw, 1)
        again = self.extract(gw, 1)
        self.assertTrue(again["replay"])
        self.assertEqual(self.calls, ["job-1"])

    def test_idempotency_conflict_and_duplicate_job(self):
        gw = self.gateway()
        self.extract(gw, 1)
        with self.assertRaises(ValueError):
            gw.extract(self.res, self.rec, job_id="job-1", idempotency_key="key-1", source_sha256="b" * 64, pages=1, max_tokens=1000)
        with self.assertRaises(ValueError):
            gw.extract(self.res, self.rec, job_id="job-1", idempotency_key="key-9", source_sha256=SHA, pages=1, max_tokens=1000)

    def test_zero_defaults_block_dispatch(self):
        cfg = GatewayConfig(routes={"basic-default": ROUTE})
        with self.assertRaises(QuotaExceeded):
            self.extract(self.gateway(cfg=cfg), 1)
        self.assertEqual(self.calls, [])

    def test_route_allowlist_and_premium_disabled(self):
        with self.assertRaises(PermissionError):
            self.gateway().extract(self.res, self.rec, job_id="j", idempotency_key="k", source_sha256=SHA, pages=1,
                                   max_tokens=10, route="premium-strong")
        with self.assertRaises(ValueError):
            Route("p", "mock", "big", 1, 1, 1, 1, plan="premium")

    def test_authorization_before_any_call(self):
        outsider = self.reg.start("doc-9", "other-hospital", {"treating_clinician"})
        auditor = self.reg.start("aud-1", INST, {"auditor"})
        self.rec.assigned_users.add("aud-1")
        for who in (outsider, auditor):
            with self.assertRaises(PermissionError):
                self.extract(self.gateway(), 1, who=who)
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.store.get(INST, "key-1"))


class LimitTests(Base):
    def test_user_and_institution_daily_limits(self):
        gw = self.gateway(cfg=config(user_day=Limits(5, 2000, 3000)), full=True)
        self.extract(gw, 1)
        self.extract(gw, 2)
        with self.assertRaisesRegex(QuotaExceeded, "user:day:tokens"):
            self.extract(gw, 3)
        res2 = self.reg.start("res-2", INST, {"resident"})
        self.extract(gw, 4, who=res2)            # institution still has room
        with self.assertRaisesRegex(QuotaExceeded, "institution:day:tokens"):
            self.extract(gw, 5, who=res2)

    def test_settlement_frees_unused_tokens(self):
        gw = self.gateway(cfg=config(inst_day=Limits(5, 1200, 300), user_day=Limits(5, 1200, 300)))
        self.extract(gw, 1)                      # reserved 1000, settled at 200
        self.extract(gw, 2)                      # 200 + 1000 fits within 1200

    def test_day_and_month_periods_in_institution_timezone(self):
        cfg = config(inst_day=Limits(5, 1000, 300), user_day=Limits(5, 1000, 300),
                     month=Limits(50, 2000, 3000), tz="Asia/Kolkata")
        gw = self.gateway(cfg=cfg, full=True)
        self.now = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)   # 23:30 IST, 14 Dec
        self.extract(gw, 1)
        with self.assertRaises(QuotaExceeded):
            self.extract(gw, 2)                  # same IST day
        self.now += timedelta(hours=1)           # 00:30 IST, 15 Dec: new day, same month
        self.extract(gw, 3)
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(QuotaExceeded, "month"):
            self.extract(gw, 4)                  # monthly token cap reached
        self.now = datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc)      # 05:30 IST, new month
        self.extract(gw, 5)

    def test_request_above_route_maximum(self):
        with self.assertRaises(QuotaExceeded):
            self.extract(self.gateway(), 1, tokens=5000)


class FailureTests(Base):
    def test_provider_crash_keeps_usage_counted_until_reconciled(self):
        def crash(request, model):
            raise TimeoutError("provider timeout")
        gw = self.gateway(provider=crash)
        self.assertEqual(self.extract(gw, 1)["state"], "UNKNOWN")
        day = self.store.usage(INST, period="day", key="2026-12-14")
        self.assertEqual(day["tokens"], 1000)
        self.assertEqual(self.store.unresolved(INST)[0]["idem"], "key-1")
        ops = self.reg.start("ops-1", INST, {"usage_operator"})
        with self.assertRaises(PermissionError):    # residents cannot reconcile
            gw.reconcile(self.res, self.rec, "key-1", actual_tokens=10, outcome="used")
        row = gw.reconcile(ops, self.rec, "key-1", actual_tokens=300, outcome="used")
        self.assertEqual((row["state"], row["actual_cost"]), ("SETTLED", 10 + 30))
        self.assertEqual(self.store.unresolved(INST), [])

    def test_provably_not_dispatched_is_released(self):
        def refuse(request, model):
            raise NotDispatched()
        gw = self.gateway(provider=refuse)
        self.assertEqual(self.extract(gw, 1)["state"], "RETRY_PENDING")   # attempt 1 of 2, still reserved
        self.assertEqual(self.extract(gw, 1)["state"], "CANCELLED")       # attempt 2: exhausted, released
        self.assertEqual(self.store.usage(INST, period="day", key="2026-12-14")["tokens"], 0)

    def test_invalid_provider_result_is_not_returned_and_stays_counted(self):
        def bad(request, model):
            r = good_result(request, model)
            r["export_allowed"] = True
            return r
        out = self.extract(self.gateway(provider=bad), 1)
        self.assertEqual((out["state"], out["result"]), ("UNKNOWN", None))
        self.assertEqual(self.store.get(INST, "key-1")["error"], "INVALID_RESULT")

    def test_illegal_transitions(self):
        self.extract(self.gateway(), 1)  # SETTLED (terminal)
        for to in ("RESERVED", "DISPATCHED", "CANCELLED", "UNKNOWN"):
            with self.subTest(to=to), self.assertRaises(ValueError):
                self.store.transition(INST, "key-1", to, "x", allowed_from=("SETTLED",))
        self.assertEqual(self.store.get(INST, "key-1")["state"], "SETTLED")

    def test_no_clinical_text_in_ledger(self):
        self.extract(self.gateway(), 1)
        with open(self.path, "rb") as fh:
            blob = fh.read()
        for wal in (self.path + "-wal",):
            if os.path.exists(wal):
                with open(wal, "rb") as fh:
                    blob += fh.read()
        self.assertNotIn(b"fictional\x00", blob.replace(b"fictional-encounter", b""))
        self.assertNotIn(b"observation", blob)


class DurabilityTests(Base):
    def test_restart_keeps_totals_and_idempotency(self):
        gw = self.gateway()
        self.extract(gw, 1)
        restarted = AIGateway(UsageStore(self.path, clock=lambda: self.now), config(), self.reg, gw.provider,
                              availability=lambda r: True)
        self.assertTrue(self.extract(restarted, 1)["replay"])
        self.assertEqual(self.store.usage(INST, period="day", key="2026-12-14")["tokens"], 200)

    def test_parallel_processes_cannot_overspend(self):
        # Institution and user allow 3000 tokens/day; each request reserves 1000 -> exactly 3 succeed.
        with ProcessPoolExecutor(max_workers=6) as pool:
            granted = sum(pool.map(_reserve_in_process, [(self.path, i) for i in range(12)]))
        self.assertEqual(granted, 3)
        store = UsageStore(self.path)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.assertEqual(store.usage(INST, period="day", key=today)["tokens"], 3000)
