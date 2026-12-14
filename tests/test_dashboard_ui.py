"""Offline-first, responsive, XSS-hardened UI verification tests for dashboard & workbench."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from dsa.benchmark import evaluate as evaluate_benchmark
from dsa.quality_gate import WEIGHTS, assess_quality

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_FILES = (
    REPO_ROOT / "frontend" / "index.html",
    REPO_ROOT / "benchmark-dashboard.html",
    REPO_ROOT / "clinical-workbench.html",
)


class DashboardAndWorkbenchUITests(unittest.TestCase):
    def test_ui_files_exist_with_responsive_meta_and_strict_csp(self):
        for path in UI_FILES:
            html = path.read_text(encoding="utf-8")
            self.assertIn("<!doctype html>", html.lower(), f"{path.name} missing doctype")
            self.assertIn('name="viewport"', html, f"{path.name} missing responsive viewport meta")
            self.assertIn("Content-Security-Policy", html, f"{path.name} missing CSP meta")
            self.assertIn("default-src 'none'", html, f"{path.name} CSP not default-src 'none'")
            self.assertIn("@media", html, f"{path.name} missing responsive media queries")
            self.assertIn("BUILD STAGE ONLY", html, f"{path.name} missing BUILD-stage release block banner")

    def test_stitch_design_system_tokens_dark_mode_and_no_mock_patient_names(self):
        self.assertTrue((REPO_ROOT / "docs" / "DESIGN-SYSTEM.md").is_file())
        forbidden_mock_names = ("Raghavendra", "Deshmukh", "Narayanan", "Kulkarni", "Krishnan", "Irfan")
        for path in UI_FILES:
            html = path.read_text(encoding="utf-8")
            for token in ("#0F172A", "#0D9488", "#0B1120", "theme-toggle-btn", "prefers-reduced-motion", "app-sidebar"):
                self.assertIn(token, html, f"Expected Stitch design token/feature {token!r} missing in {path.name}")
            for name in forbidden_mock_names:
                self.assertNotIn(name, html, f"Realistic mock patient name {name!r} must not appear in {path.name}")

    def test_github_pages_relative_links_only(self):
        # Project GitHub Pages serves under /<repo>/; root-absolute href="/..." links break!
        for path in UI_FILES:
            html = path.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r'href="/', html),
                f"Root-absolute href found in {path.name}; use relative ./ links for GitHub Pages subpath safety",
            )

    def test_ui_files_have_no_external_urls_or_unsafe_dom_sinks(self):
        unsafe_patterns = (
            r"\.innerHTML\s*=",
            r"\.outerHTML\s*=",
            r"document\.write\s*\(",
            r"\beval\s*\(",
            r"\bnew\s+Function\s*\(",
            r"\blocalStorage\b",
            r"\bsessionStorage\b",
            r"https?://",
        )
        for path in UI_FILES:
            html = path.read_text(encoding="utf-8")
            for pattern in unsafe_patterns:
                self.assertIsNone(
                    re.search(pattern, html),
                    f"Unsafe/external pattern {pattern!r} found in {path.name}",
                )

    def test_dashboard_javascript_logic_matches_python_benchmark_and_quality_gate(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js not available in this environment")

        html = (REPO_ROOT / "benchmark-dashboard.html").read_text(encoding="utf-8")
        match = re.search(r"<script>([\s\S]*?)</script>", html)
        self.assertIsNotNone(match, "Script block missing in benchmark-dashboard.html")
        script_body = match.group(1)

        # Generate a genuine metrics run from dsa.benchmark.evaluate
        ref = {
            "review_status": "clinician_approved",
            "facts": [
                {"case": "synth-1", "id": "a", "category": "lab", "value": 3.2, "critical": True},
                {"case": "synth-1", "id": "b", "category": "medication", "value": "stopped", "critical": True},
            ],
        }
        preds_with_hallucinations = {
            "facts": [
                {"case": "synth-1", "id": "a", "value": 3.2},
                {"case": "synth-1", "id": "b", "value": "stopped"},
                {"case": "synth-1", "id": "fake1", "value": 1},
                {"case": "synth-1", "id": "fake2", "value": 2},
            ]
        }
        metrics = evaluate_benchmark(ref, preds_with_hallucinations, "synth-v1")
        py_gate = assess_quality(dict.fromkeys(WEIGHTS, 0.96), 0, True, True)

        harness = f"""
        const noop = () => ({{
          replaceChildren() {{}},
          append() {{}},
          addEventListener() {{}},
          setAttribute() {{}},
          value: "0",
          checked: false,
          textContent: "",
          className: ""
        }});
        global.document = {{
          getElementById: noop,
          createElement: noop
        }};
        global.window = {{}};
        {script_body}
        const api = global.window.__LUMINA_DASHBOARD__;
        const metrics = {json.dumps(metrics)};
        const valid = api.validateBenchmarkRun(metrics);
        const badValid = api.validateBenchmarkRun({{ schema: 1, version: "x", reference_hash: "not-a-hash" }});
        const precision = api.computePrecision(metrics);
        const scores = {json.dumps(dict.fromkeys(WEIGHTS, 0.96))};
        const gate = api.computeLcqi(scores, 0, true, true);
        console.log(JSON.stringify({{ valid, badValid, precision, gate }}));
        """
        proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())

        self.assertTrue(out["valid"])
        self.assertFalse(out["badValid"])
        # 2 correct / (2 correct + 0 incorrect + 2 unexpected) = 0.5
        self.assertAlmostEqual(out["precision"], 0.5, places=6)
        self.assertAlmostEqual(out["gate"]["lcqi"], py_gate["lcqi"], places=6)
        self.assertEqual(out["gate"]["engineering_target_met"], py_gate["engineering_target_met"])
        self.assertFalse(out["gate"]["clinical_release_allowed"])


if __name__ == "__main__":
    unittest.main()
