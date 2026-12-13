"""Persistence hardening (Claude): refused writes keep their audit entries; cross-worker stale AI drafts refused."""
import os
import tempfile
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import AIGateway, GatewayConfig, Limits, Route, UsageStore
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore

ROUTE = Route("basic-default", "mock", "mock-v1", 1, 1, 10, 4000, media=("image", "pdf", "text"), approved=True)
BIG = Limits(100, 100000, 100000)


def F(i, field, value):
    return Fact(i, "case", field, value, "synthetic", 1, "r", "2026-12-01", "x", "present", "hosp")


class PersistentAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "records.sqlite3")
        self.reg = SessionRegistry()
        self.rec = EncounterRecord("case", "hosp", {"res", "doc", "aud"})
        self.res = self.reg.start("res", "hosp", {"resident"})
        self.doc = self.reg.start("doc", "hosp", {"treating_clinician"})
        self.aud = self.reg.start("aud", "hosp", {"auditor"})
        self.store = PersistentEncounterStore(self.path, self.rec, self.reg, audit_key=b"k" * 32)
        self.store.add_fact(self.res, F("d1", "diagnosis.primary", "Fictional pneumonia"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_refused_approval_is_audited_and_survives_restart(self):
        v = self.store.draft(self.res)
        facts_before, head_before = self.store.facts(self.res), self.store.head(self.res)
        with self.assertRaises(ValueError):
            self.store.approve(self.doc, v["version"], (), True)       # major issues not acknowledged
        reopened = PersistentEncounterStore(self.path, self.rec, self.reg, audit_key=b"k" * 32)
        actions = [e["action"] for e in reopened.audit_entries(self.aud)]
        self.assertEqual(actions[-1], "approval_refused")
        self.assertEqual(reopened.facts(self.res), facts_before)        # clinical state unchanged
        self.assertEqual(reopened.approvals(self.res), [])
        self.assertEqual(reopened.head(self.res), head_before + 1)      # one audit-only revision

    def test_permission_failures_write_nothing(self):
        head = self.store.head(self.res)
        with self.assertRaises(PermissionError):
            self.store.approve(self.res, 1, (), True)                    # resident cannot approve
        self.assertEqual(self.store.head(self.res), head)

    def test_ai_draft_refused_when_another_worker_changes_evidence(self):
        other_worker = PersistentEncounterStore(self.path, self.rec, self.reg, audit_key=b"k" * 32)
        cfg = GatewayConfig(routes={"basic-default": ROUTE},
                            institution_limits={("hosp", p): BIG for p in ("day", "month")},
                            user_limits={("hosp", "res", p): BIG for p in ("day", "month")})

        def provider(request, model, items):
            other_worker.add_fact(self.res, F("d2", "diagnosis.secondary", "Fictional anaemia"))
            return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": 10,
                    "export_allowed": False, "claims": {s: [dict(c) for c in cs] for s, cs in items.items()}}
        g = AIGateway(UsageStore(os.path.join(self.tmp.name, "u.sqlite3")), cfg, self.reg, None,
                      availability=lambda r: True, draft_provider=provider)
        out = g.draft(self.res, self.rec, self.store, job_id="j1", idempotency_key="k1", max_tokens=500)
        self.assertEqual(out["state"], "STALE_EVIDENCE")
        self.assertEqual(self.store.versions(self.res), [])
