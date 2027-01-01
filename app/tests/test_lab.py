"""The lab report reader and the abnormal-result check, run in Node on fictional reports."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def js(code):
    code = f"""import {{parseReport, results, placeOf}} from '{(WEB / "labpdf.js").as_uri()}'; import {{outside, unmentioned}} from '{(WEB / "labcheck.js").as_uri()}';
    const f = (label, value, date = '', section = 'investigations') => ({{id: label + date, section, label, value, date, state: 'ok'}}); console.log(JSON.stringify({code}));"""
    return json.loads(subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True).stdout)


def test_report_becomes_dated_results():
    text = "UHID: DEMO-1\\nIP NO: IP123\\nCollected on: 05/10/2026 / 08:30\\n*Haemoglobin - (BLOOD) 9.1 g/dL\\n*HBsAg - (SERUM) Non Reactive\\n*Strange test - (BLOOD) 4 mg/dL"
    assert js(f"results(parseReport('{text}'))") == [{"label": "Hb", "value": "9.1 g/dL", "date": "05/10/2026"}, {"label": "HBsAg", "value": "Non Reactive", "date": "05/10/2026"}]


def test_units_that_change_the_meaning():
    cases = [("Hb", "9.1 g/dL", "low"), ("Hb", "13", ""), ("Platelets", "2.5", ""), ("Platelets", "0.9 lakh", "low"), ("Platelets", "1,50,000", ""), ("Platelets", "90,000", "low"), ("Platelets", "244 Thousands/cu.mm", ""),
             ("WBC", "16,200", "high"), ("TLC", "7.6", ""), ("Creatinine", "88 umol/L", ""), ("Creatinine", "2.1 mg/dL", "high"), ("Sodium", "124 mmol/L", "low"), ("HIV", "Non-reactive", ""), ("HIV", "NR", ""), ("HBsAg", "Reactive", "positive"),
             ("D-dimer", "300 ng/mL", ""), ("D-dimer", "400", ""), ("D-dimer", "1.8 ug/mL", "high"), ("Procalcitonin", "0.2 ng/mL", ""), ("CRP", "48 mg/L", "high"), ("Hb", "not done", "")]
    got = js(f"{json.dumps([c[:2] for c in cases])}.map(([l, v]) => outside(...placeOf(l), v))")
    assert [(c[0], c[1], g) for c, g in zip(cases, got)] == [(c[0], c[1], c[2]) for c in cases]


def test_only_the_latest_value_and_only_if_not_mentioned():
    assert js("unmentioned({course: '', facts: [f('Hb', '8', '01/10/26'), f('Hb', '12.5', '05/10/26'), f('Sodium', '124', '05/10/26')]})") == [{"id": "Sodium05/10/26", "label": "Sodium", "value": "124", "side": "low"}]
    assert js("unmentioned({course: 'Hyponatremia was corrected.', facts: [f('Sodium', '124')]})") == []
