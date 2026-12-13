"""B03 review fixes (Claude): excluded evidence visible, stale-evidence drafts refused, fallback not shown as AI."""
import os
import tempfile
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.ai_gateway import AIGateway, GatewayConfig, Limits, Route, UsageStore
from dsa.audit_log import AuditLog
from dsa.evidence_ledger import Fact
from dsa.records import EncounterStore

ROUTE = Route("basic-default", "mock", "mock-v1", 1, 1, 10, 4000, media=("image", "pdf", "text"), approved=True)
BIG = Limits(100, 100000, 100000)


def F(i, field, value, day="2026-12-01"):
    return Fact(i, "case", field, value, "synthetic", 1, "r", day, "x", "present", "hosp")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = SessionRegistry()
        self.rec = EncounterRecord("case", "hosp", {"res"})
        self.u = self.reg.start("res", "hosp", {"resident"})
        self.es = EncounterStore(self.rec, self.reg, AuditLog())
        self.es.add_fact(self.u, F("d1", "diagnosis.primary", "Fictional pneumonia"))
        self.cfg = GatewayConfig(routes={"basic-default": ROUTE},
                                 institution_limits={("hosp", p): BIG for p in ("day", "month")},
                                 user_limits={("hosp", "res", p): BIG for p in ("day", "month")})

    def tearDown(self):
        self.tmp.cleanup()

    def gateway(self, provider):
        return AIGateway(UsageStore(os.path.join(self.tmp.name, "u.sqlite3")), self.cfg, self.reg, None,
                         availability=lambda r: True, draft_provider=provider)

    @staticmethod
    def reply(request, model, claims):
        return {"version": 1, "job_id": request.job_id, "model": model, "state": "COMPLETED", "tokens": 10,
                "export_allowed": False, "claims": claims}


class TimelineExclusionTests(Base):
    def test_unusable_evidence_is_listed_not_dropped(self):
        self.es.add_fact(self.u, F("e1", "lab.hemoglobin", ""))
        t = self.es.timeline(self.u)
        self.assertEqual(sorted(t["sources"]), ["d1"])
        self.assertEqual(t["excluded"], [{"id": "e1", "reason": "MISSING_VALUE"}])


class StaleEvidenceTests(Base):
    def test_edit_during_ai_draft_stores_nothing(self):
        def provider(request, model, items):
            self.es.add_fact(self.u, F("d2", "diagnosis.secondary", "Fictional anaemia"))   # concurrent edit
            return self.reply(request, model, {s: [dict(c) for c in cs] for s, cs in items.items()})
        g = self.gateway(provider)
        out = g.draft(self.u, self.rec, self.es, job_id="j1", idempotency_key="k1", max_tokens=500)
        self.assertEqual((out["state"], out["ai_text_used"]), ("STALE_EVIDENCE", False))
        self.assertEqual(self.es.versions(self.u), [])
        self.assertEqual(g.store.get("hosp", "k1")["state"], "SETTLED")   # usage still accounted

    def test_unchanged_evidence_is_stored(self):
        g = self.gateway(lambda r, m, items: self.reply(r, m, {s: [dict(c) for c in cs] for s, cs in items.items()}))
        out = g.draft(self.u, self.rec, self.es, job_id="j1", idempotency_key="k1", max_tokens=500)
        self.assertTrue(out["ai_text_used"])
        self.assertEqual(out["provenance"]["model"], "mock-v1")
        self.assertEqual(len(self.es.versions(self.u)), 1)

    def test_store_refuses_mismatched_expected_hash(self):
        with self.assertRaises(ValueError):
            self.es.draft(self.u, expected_evidence_hash="0" * 64)
        self.assertEqual(self.es.versions(self.u), [])


class FallbackLabelTests(Base):
    def test_fallback_text_is_not_reported_as_ai_output(self):
        def provider(request, model, items):
            # Passes the shared envelope check but breaks narrative assembly -> deterministic fallback.
            claims = {s: [dict(c) for c in cs] for s, cs in items.items()}
            claims["diagnoses"] = [{"text": "Fictional pneumonia.", "evidence_ids": ["d1"], "kind": "fact"}]
            return self.reply(request, model, claims)
        g = self.gateway(provider)
        import dsa.narrative as narrative
        original = narrative._from_generator

        def broken(*a, **k):
            raise ValueError("simulated generator failure")
        narrative._from_generator = broken
        try:
            out = g.draft(self.u, self.rec, self.es, job_id="j1", idempotency_key="k1", max_tokens=500)
        finally:
            narrative._from_generator = original
        self.assertFalse(out["ai_text_used"])
        self.assertIsNone(out["provenance"])
        self.assertEqual(out["generator_error"], "ValueError")
        self.assertIsNone(self.es.versions(self.u)[-1]["provenance"])
