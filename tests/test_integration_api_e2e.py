"""End-to-end live loopback HTTP server + API client integration tests."""
from io import BytesIO
from pathlib import Path
import sys
import threading
import time
import unittest
import urllib.request

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import integration as _int_pkg
_int_dir = str(_REPO_ROOT / "integration")
if _int_dir not in getattr(_int_pkg, "__path__", []):
    _int_pkg.__path__.append(_int_dir)

from PIL import Image

from dsa.quality_gate import WEIGHTS
from integration.api_client import ApiError, LuminaApiClient
from integration.auth_session import EncounterAssignment
from integration.local_server import LuminaHTTPServer, LuminaLocalApp, PilotAccount


def make_png(size=(800, 900), color=100) -> bytes:
    buf = BytesIO()
    Image.new("L", size, color).save(buf, format="PNG")
    return buf.getvalue()


class LiveApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        def fake_vision(_raw_bytes):
            return {
                "document_type": "lab",
                "candidates": [
                    {
                        "field": "patient.sex",
                        "transcription": "female",
                        "region": "top right",
                        "date_as_written": "",
                        "status": "VERIFIED",  # Model attempts to self-verify; bridge must strip it
                    },
                    {
                        "field": "lab.creatinine",
                        "transcription": "3.2",
                        "region": "",  # Empty string must normalize to None
                        "date_as_written": "11/1",
                    },
                ],
            }

        self.app = LuminaLocalApp(
            accounts=[
                PilotAccount("res_01", "pass-res-01", "HOSP_A", frozenset({"resident"})),
                PilotAccount("res_other", "pass-res-other", "HOSP_B", frozenset({"resident"})),
                PilotAccount("aud_01", "pass-aud-01", "HOSP_A", frozenset({"auditor"})),
            ],
            encounters=[
                EncounterAssignment("SYNTH-ENC-1", "HOSP_A", assigned_users={"res_01"}),
            ],
            extractor=fake_vision,
            firebase_project_id="lumina-spark-pilot",
        )
        self.server = LuminaHTTPServer(("127.0.0.1", 0), self.app)
        self.port = self.server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_health_and_security_headers_and_static_uis(self):
        client = LuminaApiClient(self.base_url)
        status, headers, health = client._request("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["stage"], "BUILD_ONLY")
        self.assertTrue(health["offline_local_only"])
        self.assertFalse(health["final_export_allowed"])
        self.assertFalse(health["clinical_release_allowed"])
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertIn("no-store", headers["cache-control"])
        self.assertIn("default-src 'none'", headers["content-security-policy"])

        # Static UI pages served with strict CSP
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for route in ("/", "/dashboard"):
            with opener.open(f"{self.base_url}{route}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("text/html", resp.headers.get("Content-Type", ""))
                self.assertIn("default-src 'none'", resp.headers.get("Content-Security-Policy", ""))
                body = resp.read().decode("utf-8")
                self.assertIn("Lumina Clinical", body)

        # Mobile PWA static assets served cleanly at root scope and /frontend/ with correct content types
        for route, expected_ct in (
            ("/manifest.json", "application/manifest+json"),
            ("/sw.js", "application/javascript"),
            ("/icon.svg", "image/svg+xml"),
            ("/icon-192.png", "image/png"),
            ("/icon-512.png", "image/png"),
            ("/frontend/manifest.json", "application/manifest+json"),
            ("/frontend/sw.js", "application/javascript"),
            ("/frontend/icon.svg", "image/svg+xml"),
        ):
            with opener.open(f"{self.base_url}{route}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(expected_ct, resp.headers.get("Content-Type", ""))

    def test_single_session_kickout_and_cross_origin_csrf_rejection(self):
        c1 = LuminaApiClient(self.base_url)
        c2 = LuminaApiClient(self.base_url)

        # Unauthenticated request rejected
        with self.assertRaises(ApiError) as ctx:
            c1.list_encounters()
        self.assertEqual(ctx.exception.status, 401)

        # First login succeeds
        l1 = c1.login("res_01", "pass-res-01")
        self.assertFalse(l1["revoked_previous_session"])
        self.assertEqual(len(c1.list_encounters()["encounters"]), 1)

        # Second login for same user revokes c1 immediately
        l2 = c2.login("res_01", "pass-res-01")
        self.assertTrue(l2["revoked_previous_session"])
        with self.assertRaises(ApiError) as ctx2:
            c1.list_encounters()
        self.assertEqual(ctx2.exception.status, 401)

        # Cross-origin POST rejected
        with self.assertRaises(ApiError) as csrf_err:
            c2._request("POST", "/api/v1/encounters/SYNTH-ENC-1/export", {}, origin="https://evil.example")
        self.assertEqual(csrf_err.exception.status, 403)
        self.assertEqual(csrf_err.exception.payload["error"], "CROSS_ORIGIN_REFUSED")

        # Explicit logout revokes c2
        c2.logout()
        with self.assertRaises(ApiError) as ctx3:
            c2.list_encounters()
        self.assertEqual(ctx3.exception.status, 401)

    def test_firebase_spark_claims_login_end_to_end(self):
        c = LuminaApiClient(self.base_url)
        now = time.time()
        res = c.login_firebase_claims(
            {
                "aud": "lumina-spark-pilot",
                "iss": "https://securetoken.google.com/lumina-spark-pilot",
                "sub": "res_01",
                "email_verified": True,
                "iat": now - 5,
                "exp": now + 300,
                "institution": "HOSP_A",
                "roles": ["resident"],
            }
        )
        self.assertEqual(res["auth_provider"], "firebase_spark:lumina-spark-pilot")
        self.assertEqual(len(c.list_encounters()["encounters"]), 1)

    def test_full_capture_verify_quarantine_conflict_export_block_and_audit(self):
        res = LuminaApiClient(self.base_url)
        res.login("res_01", "pass-res-01")

        other = LuminaApiClient(self.base_url)
        other.login("res_other", "pass-res-other")

        # Cross-institution resident blocked from encounter
        with self.assertRaises(ApiError) as iso_err:
            other.get_pages("SYNTH-ENC-1")
        self.assertEqual(iso_err.exception.status, 403)
        self.assertEqual(iso_err.exception.payload["error"], "WRONG_INSTITUTION")

        # Submit page 1
        img = make_png((400, 400), color=25)
        page1 = res.submit_page("SYNTH-ENC-1", img)
        self.assertEqual(page1["status"], "IDENTITY_REVIEW_REQUIRED")
        self.assertIn("LOW_RESOLUTION", page1["warnings"])
        self.assertEqual(page1["extraction"]["candidates"][0]["status"], "UNVERIFIED")
        self.assertIsNone(page1["extraction"]["candidates"][0]["date_as_written"])
        self.assertIsNone(page1["extraction"]["candidates"][1]["region"])

        # Re-submitting identical bytes returns EXACT_DUPLICATE
        dup = res.submit_page("SYNTH-ENC-1", img)
        self.assertEqual(dup["status"], "EXACT_DUPLICATE")

        # Verify candidate 0 -> admitted into ledger with session user_id
        v0 = res.verify_candidate(
            "SYNTH-ENC-1",
            source_sha256=page1["source_sha256"],
            candidate_index=0,
            fact_id="f-sex-1",
            confirmed_encounter="SYNTH-ENC-1",
            page=1,
            field="patient.sex",
            value="female",
            clinical_date="2026-01-11",
        )
        self.assertEqual(v0["status"], "VERIFIED")
        self.assertEqual(v0["fact"]["verified_by"], "res_01")

        # Candidate 1 has null region -> omitting region must fail with 400
        with self.assertRaises(ApiError) as reg_err:
            res.verify_candidate(
                "SYNTH-ENC-1",
                source_sha256=page1["source_sha256"],
                candidate_index=1,
                fact_id="f-cr-1",
                confirmed_encounter="SYNTH-ENC-1",
                page=1,
                field="lab.creatinine",
                value=3.2,
                clinical_date="2026-01-11",
            )
        self.assertEqual(reg_err.exception.status, 400)

        # Wrong patient confirmation quarantines candidate 1
        q1 = res.verify_candidate(
            "SYNTH-ENC-1",
            source_sha256=page1["source_sha256"],
            candidate_index=1,
            fact_id="f-cr-q",
            confirmed_encounter="WRONG-ENC-999",
            page=1,
            field="lab.creatinine",
            value=3.2,
            clinical_date="2026-01-11",
            region="row 2",
        )
        self.assertEqual(q1["status"], "QUARANTINED_IDENTITY_MISMATCH")

        # Verify a conflicting sex fact -> draft flags CONFLICT and blocks review readiness
        res.verify_candidate(
            "SYNTH-ENC-1",
            source_sha256=page1["source_sha256"],
            candidate_index=0,
            fact_id="f-sex-2",
            confirmed_encounter="SYNTH-ENC-1",
            page=1,
            field="patient.sex",
            value="male",
            clinical_date="2026-01-11",
        )
        draft = res.get_draft("SYNTH-ENC-1")
        self.assertEqual(draft["status"], "DRAFT_ONLY")
        self.assertFalse(draft["final_export_allowed"])
        self.assertFalse(draft["ready_for_clinician_review"])
        self.assertIn({"code": "CONFLICT", "target": "patient.sex"}, draft["blocking_flags"])

        # Export is ALWAYS blocked (HTTP 403)
        with self.assertRaises(ApiError) as exp_err:
            res.attempt_export("SYNTH-ENC-1")
        self.assertEqual(exp_err.exception.status, 403)
        self.assertFalse(exp_err.exception.payload["final_export_allowed"])

        # Benchmark + LCQI endpoints
        ref = {
            "review_status": "clinician_approved",
            "facts": [{"case": "c1", "id": "a", "category": "lab", "value": 3.2, "critical": True}],
        }
        metrics = res.score_benchmark(ref, {"facts": [{"case": "c1", "id": "a", "value": 3.2}]}, "V-test")
        self.assertEqual(metrics["accuracy"], 1.0)
        self.assertFalse(metrics["clinical_release_allowed"])

        gate = res.assess_quality_gate(
            scores=dict.fromkeys(WEIGHTS, 0.98),
            critical_errors=0,
            unseen_evaluated=True,
            reference_reviewed=True,
        )
        self.assertTrue(gate["engineering_target_met"])
        self.assertFalse(gate["clinical_release_allowed"])

        # Resident cannot read audit log
        with self.assertRaises(ApiError) as aud_denied:
            res.get_audit()
        self.assertEqual(aud_denied.exception.status, 403)

        # Auditor reads hash-chained audit log and verifies chain integrity
        aud = LuminaApiClient(self.base_url)
        aud.login("aud_01", "pass-aud-01")
        audit_report = aud.get_audit()
        self.assertTrue(audit_report["chain_valid"])
        actions = [e["action"] for e in audit_report["entries"]]
        self.assertIn("page_captured", actions)
        self.assertIn("fact_verified", actions)
        self.assertIn("candidate_quarantined", actions)
        self.assertIn("export_blocked", actions)


if __name__ == "__main__":
    unittest.main()
