"""Security hardening tests for loopback enforcement, single-session auth, Firebase claims, and audit log."""
from pathlib import Path
import sys
import time
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import integration as _int_pkg
_int_dir = str(_REPO_ROOT / "integration")
if _int_dir not in getattr(_int_pkg, "__path__", []):
    _int_pkg.__path__.append(_int_dir)

from integration.api_client import LuminaApiClient
from integration.auth_session import (
    EncounterAssignment,
    HashChainedAuditLog,
    SingleSessionStore,
    authorize_action,
    validate_firebase_spark_claims,
)
from integration.local_server import LuminaHTTPServer, create_synthetic_demo_app
from integration.security_headers import (
    build_security_headers,
    ensure_loopback_host,
    ensure_loopback_url,
    is_allowed_origin,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class SecurityBoundaryTests(unittest.TestCase):
    def test_loopback_host_enforcement(self):
        for ok in ("127.0.0.1", "localhost", "::1"):
            self.assertEqual(ensure_loopback_host(ok), ok)
        for bad in ("0.0.0.0", "192.168.1.10", "10.0.0.5", "example.com", ""):
            with self.assertRaises(ValueError):
                ensure_loopback_host(bad)

    def test_server_refuses_non_loopback_bind(self):
        app = create_synthetic_demo_app()
        with self.assertRaises(ValueError):
            LuminaHTTPServer(("0.0.0.0", 0), app)

    def test_client_refuses_external_or_cloud_urls(self):
        for bad in (
            "https://api.openai.com/v1",
            "https://api.anthropic.com",
            "http://192.168.1.2:8765",
            "http://user:pass@127.0.0.1:8765",
            "file:///etc/passwd",
        ):
            with self.assertRaises(ValueError):
                ensure_loopback_url(bad)
            with self.assertRaises(ValueError):
                LuminaApiClient(bad)

    def test_single_session_revokes_previous_and_expires(self):
        now = [1000.0]
        store = SingleSessionStore(ttl_seconds=300, clock=lambda: now[0])

        s1, rev1 = store.start_session(user_id="res_1", institution="HOSP_A", roles={"resident"})
        self.assertFalse(rev1)
        self.assertIsNotNone(store.authenticate(s1.token))

        # Second login for same user must immediately invalidate s1
        s2, rev2 = store.start_session(user_id="res_1", institution="HOSP_A", roles={"resident"})
        self.assertTrue(rev2)
        self.assertIsNone(store.authenticate(s1.token))
        self.assertIsNotNone(store.authenticate(s2.token))
        self.assertEqual(store.active_session_count(), 1)

        # Advance clock past TTL
        now[0] += 301
        self.assertIsNone(store.authenticate(s2.token))
        self.assertEqual(store.active_session_count(), 0)

    def test_deny_by_default_rbac_and_tenant_isolation(self):
        store = SingleSessionStore()
        res_a, _ = store.start_session(user_id="res_a", institution="HOSP_A", roles={"resident"})
        res_b, _ = store.start_session(user_id="res_b", institution="HOSP_B", roles={"resident"})
        aud_a, _ = store.start_session(user_id="aud_a", institution="HOSP_A", roles={"auditor"})

        enc = EncounterAssignment("SYNTH-1", "HOSP_A", assigned_users={"res_a"})
        enc_unassigned = EncounterAssignment("SYNTH-2", "HOSP_A", assigned_users={"other_res"})

        self.assertEqual(authorize_action(res_a, "verify_fact", store, enc), (True, "OK"))
        self.assertEqual(authorize_action(res_a, "approve", store, enc), (False, "ROLE_NOT_PERMITTED"))
        self.assertEqual(authorize_action(res_a, "view_audit", store), (False, "ROLE_NOT_PERMITTED"))
        self.assertEqual(authorize_action(res_a, "view", store, enc_unassigned), (False, "NOT_ASSIGNED"))
        self.assertEqual(authorize_action(res_b, "view", store, enc), (False, "WRONG_INSTITUTION"))
        self.assertEqual(authorize_action(aud_a, "view_audit", store), (True, "OK"))
        self.assertEqual(authorize_action(aud_a, "verify_fact", store, enc), (False, "ROLE_NOT_PERMITTED"))

    def test_firebase_spark_claim_validation_blocks_clinical_data_and_wrong_project(self):
        now = time.time()
        valid = {
            "aud": "lumina-pilot-spark",
            "iss": "https://securetoken.google.com/lumina-pilot-spark",
            "sub": "uid_res_01",
            "email_verified": True,
            "iat": now - 10,
            "exp": now + 600,
            "institution": "HOSP_A",
            "roles": ["resident"],
        }
        identity = validate_firebase_spark_claims(valid, expected_project_id="lumina-pilot-spark", now=now)
        self.assertEqual(identity["user_id"], "uid_res_01")
        self.assertEqual(identity["auth_provider"], "firebase_spark:lumina-pilot-spark")

        # Wrong project rejected
        with self.assertRaises(ValueError):
            validate_firebase_spark_claims(valid, expected_project_id="other-project", now=now)

        # Unverified email rejected
        unverified = dict(valid, email_verified=False)
        with self.assertRaises(ValueError):
            validate_firebase_spark_claims(unverified, expected_project_id="lumina-pilot-spark", now=now)

        # Clinical data inside Firebase claims MUST be rejected
        with_phi = dict(valid, patient="synthetic-name")
        with self.assertRaises(ValueError):
            validate_firebase_spark_claims(with_phi, expected_project_id="lumina-pilot-spark", now=now)

    def test_audit_log_hash_chain_and_phi_key_rejection(self):
        audit = HashChainedAuditLog()
        audit.append("res_1", "fact_verified", "SYNTH-1", fact_id="f1", source_sha256="a" * 64)
        audit.append("res_1", "draft_generated", "SYNTH-1", evidence_hash="b" * 64)
        self.assertTrue(audit.verify_chain())

        # Reject any non-allowlisted clinical detail key
        with self.assertRaises(ValueError):
            audit.append("res_1", "fact_verified", "SYNTH-1", clinical_value="Hb 9.2")

        # Detect tampering
        tampered = audit.entries()
        tampered[0]["actor"] = "attacker"
        with self.assertRaises(ValueError):
            HashChainedAuditLog(tampered)

    def test_origin_csrf_and_security_headers(self):
        self.assertTrue(is_allowed_origin(None, 8765))
        self.assertTrue(is_allowed_origin("http://127.0.0.1:8765", 8765))
        self.assertTrue(is_allowed_origin("http://localhost:8765", 8765))
        self.assertFalse(is_allowed_origin("http://127.0.0.1:9999", 8765))
        self.assertFalse(is_allowed_origin("https://evil.example", 8765))

        headers = build_security_headers("application/json")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("no-store", headers["Cache-Control"])

    def test_integration_modules_contain_no_paid_cloud_ai_endpoints(self):
        forbidden = (
            "api.openai.com",
            "api.anthropic.com",
            "generativelanguage.googleapis.com",
            "bedrock-runtime",
        )
        targets = list((REPO_ROOT / "integration").glob("*.py")) + [
            REPO_ROOT / "benchmark-dashboard.html",
            REPO_ROOT / "clinical-workbench.html",
        ]
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for host in forbidden:
                self.assertNotIn(host, text, f"Forbidden paid cloud AI host {host} found in {path.name}")


if __name__ == "__main__":
    unittest.main()
