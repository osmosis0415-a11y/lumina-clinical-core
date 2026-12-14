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
        proc = subprocess.run([node], input=harness, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())

        self.assertTrue(out["valid"])
        self.assertFalse(out["badValid"])
        # 2 correct / (2 correct + 0 incorrect + 2 unexpected) = 0.5
        self.assertAlmostEqual(out["precision"], 0.5, places=6)
        self.assertAlmostEqual(out["gate"]["lcqi"], py_gate["lcqi"], places=6)
        self.assertEqual(out["gate"]["engineering_target_met"], py_gate["engineering_target_met"])
        self.assertFalse(out["gate"]["clinical_release_allowed"])

    def test_mobile_pwa_manifest_service_worker_and_portrait_shell(self):
        for base in (REPO_ROOT / "frontend", REPO_ROOT / "docs"):
            manifest_path = base / "manifest.json"
            sw_path = base / "sw.js"
            self.assertTrue(manifest_path.is_file(), f"{base.name}/manifest.json missing")
            self.assertTrue(sw_path.is_file(), f"{base.name}/sw.js missing")
            for icon_name in ("icon.svg", "icon-192.png", "icon-512.png"):
                self.assertTrue((base / icon_name).is_file(), f"{base.name}/{icon_name} missing")

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest.get("display"), "standalone")
            self.assertEqual(manifest.get("orientation"), "portrait-primary")
            self.assertEqual(manifest.get("start_url"), "./")
            self.assertEqual(manifest.get("scope"), "./")
            icon_srcs = {ic.get("src") for ic in manifest.get("icons", [])}
            self.assertTrue({"./icon-192.png", "./icon-512.png", "./icon.svg"}.issubset(icon_srcs))

            sw_src = sw_path.read_text(encoding="utf-8")
            self.assertIn("/api/", sw_src, "Service worker must explicitly bypass /api/ routes")
            self.assertIn("url.origin !== self.location.origin", sw_src, "Service worker must ignore cross-origin requests")
            self.assertNotIn("localStorage", sw_src)
            self.assertNotIn("sessionStorage", sw_src)

        self.assertTrue((REPO_ROOT / "docs" / ".nojekyll").is_file(), "docs/.nojekyll missing")
        self.assertTrue((REPO_ROOT / "docs" / "index.html").is_file(), "docs/index.html missing")
        self.assertEqual(
            (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8"),
            (REPO_ROOT / "clinical-workbench.html").read_text(encoding="utf-8"),
            "docs/index.html must stay in sync with clinical-workbench.html",
        )

        wb_html = (REPO_ROOT / "clinical-workbench.html").read_text(encoding="utf-8")
        for marker in (
            'rel="manifest" href="./manifest.json"',
            "viewport-fit=cover",
            "env(safe-area-inset-bottom",
            "bottom-nav",
            'capture="environment"',
            "./sw.js",
            "beforeinstallprompt",
        ):
            self.assertIn(marker, wb_html, f"Mobile PWA marker {marker!r} missing in clinical-workbench.html")

    def test_notebooklm_lumina_know_specs_and_synthesis_doc(self):
        spec_path = REPO_ROOT / "docs" / "proposals" / "lumina_know_specs_v1.json"
        doc_path = REPO_ROOT / "docs" / "NOTEBOOKLM-KNOWLEDGE-SYNTHESIS.md"
        self.assertTrue(spec_path.is_file(), "docs/proposals/lumina_know_specs_v1.json missing")
        self.assertTrue(doc_path.is_file(), "docs/NOTEBOOKLM-KNOWLEDGE-SYNTHESIS.md missing")

        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        self.assertEqual(spec.get("schema_version"), "1.0.0")
        principles = spec.get("architecture_principles", {})
        self.assertTrue(principles.get("mandatory_clinician_verification"))
        self.assertTrue(principles.get("no_autonomous_diagnosis_or_treatment"))
        rules = spec.get("knowledge_rules", [])
        self.assertEqual(len(rules), 19)
        rule_ids = {r.get("rule_id") for r in rules}
        for required_id in ("KNOW-ABBR-001", "KNOW-ABBR-002", "KNOW-ABBR-003", "KNOW-ABBR-004", "KNOW-IND-001"):
            self.assertIn(required_id, rule_ids)

    def test_workbench_know_safety_scanner_and_https_backend_validator(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js not available in this environment")

        wb_html = (REPO_ROOT / "clinical-workbench.html").read_text(encoding="utf-8")
        match = re.search(r"<script>([\s\S]*?)</script>", wb_html)
        self.assertIsNotNone(match, "Script block missing in clinical-workbench.html")
        script_body = match.group(1)

        harness = f"""
        const noop = () => ({{
          replaceChildren() {{}},
          append() {{}},
          addEventListener() {{}},
          setAttribute() {{}},
          removeAttribute() {{}},
          classList: {{ toggle() {{}}, contains() {{ return false; }} }},
          value: "",
          checked: false,
          disabled: false,
          hidden: false,
          textContent: "",
          className: "",
          files: []
        }});
        global.document = {{
          documentElement: {{ classList: {{ toggle() {{}}, contains() {{ return false; }} }} }},
          getElementById: noop,
          createElement: noop,
          querySelectorAll: () => [],
          addEventListener() {{}}
        }};
        Object.defineProperty(global, "navigator", {{ value: {{ onLine: true }}, configurable: true }});
        global.window = {{
          location: {{ protocol: "file:", hostname: "" }},
          addEventListener() {{}}
        }};
        global.fetch = () => Promise.reject(new Error("offline"));
        {script_body}
        const api = global.window.__LUMINA_WORKBENCH__;
        const tryUrl = (raw) => {{
          try {{ return {{ ok: true, value: api.validateBackendUrl(raw) }}; }}
          catch (err) {{ return {{ ok: false, error: err.message }}; }}
        }};
        console.log(JSON.stringify({{
          insulin: api.scanLuminaKnowSafety("Inj. Regular Insulin 6 U SC TDS"),
          microgram: api.scanLuminaKnowSafety("Tab. Levothyroxine 50 ug OD"),
          nakedDec: api.scanLuminaKnowSafety("Inj. Haloperidol .5 mg IM SOS"),
          trailingZero: api.scanLuminaKnowSafety("Inj. Morphine 5.0 mg IV"),
          ambigAbbr: api.scanLuminaKnowSafety("MS 2 mg QOD"),
          clean: api.scanLuminaKnowSafety("Tab. Paracetamol 500 mg PO TDS"),
          urlHttps: tryUrl("https://api.pilot-hospital.example/"),
          urlLoopback: tryUrl("http://127.0.0.1:8765"),
          urlPlainHttp: tryUrl("http://api.pilot-hospital.example"),
          urlCreds: tryUrl("https://user:pass@api.pilot-hospital.example"),
          urlFtpLoop: tryUrl("ftp://localhost:21"),
          urlEmpty: tryUrl("")
        }}));
        """
        proc = subprocess.run([node], input=harness, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, f"Node harness failed: {proc.stderr}")
        out = json.loads(proc.stdout.strip())

        self.assertTrue(any("KNOW-ABBR-001" in f for f in out["insulin"]))
        self.assertTrue(any("KNOW-ABBR-002" in f for f in out["microgram"]))
        self.assertTrue(any("KNOW-IND-001" in f for f in out["microgram"]))
        self.assertTrue(any("KNOW-ABBR-003" in f for f in out["nakedDec"]))
        self.assertTrue(any("KNOW-ABBR-003" in f for f in out["trailingZero"]))
        self.assertTrue(any("KNOW-ABBR-004" in f for f in out["ambigAbbr"]))
        self.assertEqual(out["clean"], [])

        self.assertTrue(out["urlHttps"]["ok"])
        self.assertEqual(out["urlHttps"]["value"], "https://api.pilot-hospital.example")
        self.assertTrue(out["urlLoopback"]["ok"])
        self.assertFalse(out["urlPlainHttp"]["ok"])
        self.assertFalse(out["urlCreds"]["ok"])
        self.assertFalse(out["urlFtpLoop"]["ok"])
        self.assertTrue(out["urlEmpty"]["ok"])
        self.assertEqual(out["urlEmpty"]["value"], "")


if __name__ == "__main__":
    unittest.main()
