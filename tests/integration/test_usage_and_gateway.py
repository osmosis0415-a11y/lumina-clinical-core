import unittest
from concurrent.futures import ThreadPoolExecutor
from contracts.test_ai_gateway_v1 import GatewayTests
from contracts.ai_gateway_v1 import AIRequest, BasicPolicy, Scope
from contracts.usage_v1 import UsageLedger

class UsageTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope("demo-hospital", "demo-case")
        self.ledger = UsageLedger("demo-hospital", BasicPolicy(2, 200, 100))

    def request(self, number):
        return AIRequest(self.scope, f"job-{number}", "a"*64, 1, 100, f"key-{number}")

    def test_replay(self):
        r = self.request(1)
        self.assertTrue(self.ledger.reserve(r, 60, scope=self.scope)[1])
        self.assertFalse(self.ledger.reserve(r, 60, scope=self.scope)[1])
        self.assertEqual(self.ledger.totals(), (1, 100, 60))
        with self.assertRaises(ValueError):
            self.ledger.reserve(r, 61, scope=self.scope)

    def test_race(self):
        def reserve(i):
            try:
                return self.ledger.reserve(self.request(i), 60, scope=self.scope)[1]
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, range(8))), 1)
        self.assertEqual(self.ledger.totals(), (1, 100, 60))

    def test_settlement(self):
        r = self.request(1)
        self.ledger.reserve(r, 60, scope=self.scope)
        with self.assertRaises(ValueError):
            self.ledger.settle(r, 61, 20, scope=self.scope)
        self.assertEqual(self.ledger.totals(), (1, 100, 60))
        row = self.ledger.settle(r, 30, 20, scope=self.scope)
        self.assertEqual(row, self.ledger.settle(r, 30, 20, scope=self.scope))
        self.assertEqual(self.ledger.totals(), (1, 20, 30))

    def test_cancel(self):
        r = self.request(1)
        self.ledger.reserve(r, 60, scope=self.scope)
        self.ledger.cancel_undispatched(r, scope=self.scope)
        self.assertEqual(self.ledger.totals(), (0, 0, 0))
        self.assertFalse(self.ledger.reserve(r, 60, scope=self.scope)[1])

    def test_tenant(self):
        with self.assertRaises(ValueError):
            self.ledger.reserve(self.request(1), 60, scope=Scope("other", "demo-case"))

    def test_zero_default(self):
        with self.assertRaises(ValueError):
            UsageLedger("demo-hospital", BasicPolicy()).reserve(self.request(1), 0, scope=self.scope)
