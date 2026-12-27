"""The GitHub Pages version must apply the same clinical rules as the server."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lumina import clinical

ROOT = Path(__file__).resolve().parent.parent
PAIRS = [("treatment", "x", a, b) for a, b in [
    ("Inj Ceftriaxone 1 g IV BD", "Inj. ceftriaxone 1 g IV BD"), ("Inj Ceftriaxone 1 g IV BD", "Inj Ceftriaxone 7 g IV BD"),
    ("Tab Thyroxine 25 mcg OD", "Tab Thyroxine 25 mg OD"), ("Tab Metoprolol 25 mg OD", "Tab Metoprolol 25 mg BD"),
    ("Tab Prednisone 10 mg", "Tab Prednisolone 10 mg"), ("Tab Digoxin 0.25 mg", "Tab Digoxin 25 mg"), ("Tab Metoprolol 25 mg", "Tab Metoprolal 25 mg")]] + [
    ("investigations", "Hb", "11.4", "Hb 11.4"), ("investigations", "TLC", "16,200", "16200"), ("investigations", "Plt", "1,20,000", "120000"),
    ("complaints", "x", "chest pain present", "No chest pain present"), ("complaints", "x", "fever since 5 days", "fever for 5 days"), ("past", "x", "", "")]


def f(section, label, value, date="", state="ok", second="same", sure=True):
    return dict(section=section, label=label, value=value, date=date, state=state, second=second, sure=sure, original=value)


FACTS = [f("stay", "Age", "52"), f("investigations", "Hb", "11.4", "3/11/26"), f("investigations", "Hb", "7.4", "3/11/26"), f("investigations", "TLC", "8,900", "1/11/26"),
         f("course", "Day 3", "Fever settled", "05/11/26"), f("course", "Day 1", "Admitted", "03/11/26"), f("dcmeds", "Cefixime", "Tab Cefixime 200 mg BD"),
         f("dcmeds", "Cefixime", "Tab Cefixime 200 mg BD"), f("stay", "Sex", "F"), f("stay", "Admitted", "3/11/26"), f("stay", "Mode", "via casualty"), f("investigations", "Na+", "132", "3/11/26"),
         f("investigations", "S. Creatinine", "0.8"), f("investigations", "Blood group", "O positive"), f("investigations", "CXR", "R LL patch", "2/11/26"), f("investigations", "SGOT", "50", "3/11/26"),
         f("exam", "General", "No pallor."), f("exam", "Pulse", "86 bpm"), f("exam", "BP", "110/80", "3/11/26"), f("exam", "CVS", "S1 S2 heard"), f("procedures", "Indication", "Fetal distress"),
         f("procedures", "Operation", "Emergency LSCS", "13/11/26"), f("procedures", "Findings", "LUS well formed"), f("treatment", "x", "Inj Pantop 40 mg"), f("menstrual", "LMP", "06/02/26"),
         f("allergy", "Allergy", "NKDA to food"), f("condition", "Condition", "Stable"), f("allergy", "", "Penicillin"), f("allergy", "", "Sulfa"), f("admdx", "Dx", "Primi 39 weeks"), f("advice", "Diet", "Soft diet", state="todo"), f("past", "DM", "T2DM on Rx", state="no")]
PAGES = [{"status": "done", "patient": {"age": "52"}}, {"status": "failed", "patient": {"age": "35"}}]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_same_rules_as_the_server(tmp_path):
    subprocess.run([sys.executable, ROOT / "pages/build.py", tmp_path], check=True, capture_output=True)
    (tmp_path / "package.json").write_text('{"type":"module"}')
    (tmp_path / "t.js").write_text("""import {agree, blockers, build, confirmed, stray} from './local.js'; import {readFileSync} from 'fs';
const d = JSON.parse(readFileSync(0)); console.log(JSON.stringify({agree: d.pairs.map(p => agree(...p)), blockers: [blockers(d.facts, d.pages, d.course, [], false), blockers(d.facts.slice(0, 1), [], '', ['allergy'], true), blockers([], [], '', [], false)],
 build: [build({name: 'A', dept: 'obg', guardian: 'B', chief: 'C', consultant: 'D', pgs: 'E', emergency: '1', explained_by: 'F', ward: '104'}, d.facts, '', 'H'), build({name: 'A'}, d.facts, 'One\\n\\nTwo', 'H')], stray: stray(d.course, d.facts)}));""")
    course = "TLC 8900 on day 3, then 7777."
    got = json.loads(subprocess.run(["node", "t.js"], cwd=tmp_path, check=True, capture_output=True, text=True,
                                    input=json.dumps({"pairs": PAIRS, "facts": FACTS, "pages": PAGES, "course": course})).stdout)
    assert got["agree"] == [clinical.readings_agree(*p) for p in PAIRS]
    assert got["blockers"] == [clinical.blockers(FACTS, PAGES, course, [], False), clinical.blockers(FACTS[:1], [], "", ["allergy"], True),
                               clinical.blockers([], [], "", [], False)]
    assert got["build"] == [clinical.build({"name": "A", "dept": "obg", "guardian": "B", "chief": "C", "consultant": "D", "pgs": "E", "emergency": "1", "explained_by": "F", "ward": "104"}, FACTS, "", "H"), clinical.build({"name": "A"}, FACTS, "One\n\nTwo", "H")]
    assert got["stray"] == clinical.stray_numbers(course, FACTS)
