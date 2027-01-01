"""The claim check, ABHA card, ICD-10 suggestions and ABDM record, run in Node on fictional cases."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def js(code):
    code = f"""import {{suggest, abhaFrom, claimCheck, timeOf, sameName}} from '{(WEB / "claims.js").as_uri()}'; import {{record, needs}} from '{(WEB / "fhir.js").as_uri()}';
    const f = (section, label, value, date = '') => ({{section, label, value, date, state: 'ok'}}), C = (facts, identity = {{}}, more = {{}}) => ({{facts, identity, course: '', summary: {{blocks: []}}, ...more}});
    console.log(JSON.stringify({code}));"""
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True)
    assert not r.returncode, r.stderr
    return json.loads(r.stdout)


def test_codes_are_offered_only_when_the_words_fit():
    cases = {"Acute appendicitis": "K35.8", "? Acute appendicitis": "", "T2DM, HTN": "E11.9 I10", "Cholelithiasis with acute cholecystitis": "K80.0", "portal hypertension": "", "Obstructed inguinal hernia": "", "H/o asthma. Dengue fever.": "A97.9",
             "Primi 39 weeks, anaemia, GDM, S/P Emergency LSCS": "O82.1 O99.0 O24.4", "G2P1L1 with previous LSCS, hypertension": "O34.2", "DKA in type 2 DM": "E11.1", "R/O dengue": "", "No pneumonia": "", "T2DM with nephropathy": ""}
    got = js(f"{json.dumps(list(cases))}.map(d => suggest(C([f('diagnosis', '', d)])).map(x => x.code).join(' '))")
    assert dict(zip(cases, got)) == cases


def test_abha_card():
    card = json.dumps({"hidn": "91-0000-0000-0000", "hid": "a.b@sbx", "name": "Test", "gender": "F", "dob": "12/1/1981", "mobile": "9000000000"})
    assert js(f"abhaFrom({json.dumps(card)})") == {"abha": "91-0000-0000-0000", "abha_addr": "a.b@sbx", "name": "Test", "sex": "Female", "dob": "12/1/1981", "mobile": "9000000000"}
    assert js("['https://x.in', '[1]', 'null', '{\"a\":1}'].map(abhaFrom)") == [None] * 4


def test_times_and_names():
    assert js("['03/11/26 4:30 pm', '10.30AM', '16:45', '25:10', '03.11.26', '12 am'].map(timeOf)") == [[16, 30], [10, 30], [16, 45], None, None, [0, 0]]
    assert js("[sameName('Mounika S', 'S. Mounika'), sameName('Ravi', 'Ravi Kumar'), sameName('Lakshmi Devi', 'Padma Devi')]") == [True, True, False]


def test_what_could_hold_up_a_claim():
    r = js("""claimCheck(C([f('stay', 'Admitted', '03/11/26 4:30 pm'), f('stay', 'Sex', 'M'), f('complaints', '', 'Pain abdomen x 2 days'), f('diagnosis', '', 'Head injury, RTA'), f('procedures', 'Operation', 'Suturing', '09/11/26')],
       {name: 'Ravi Kumar', abha_name: 'Suresh Rao', abha_sex: 'Female', dod: '04/11/26', dodtime: '10:00'}))""")
    assert any("under 24 hours (17 h)" in w for w in r["warn"]) and any("outside this stay" in w for w in r["warn"]) and any("Suresh Rao" in w for w in r["warn"]) and any("sex" in w for w in r["warn"])
    missing = [x["label"] for x in r["missing"]]
    assert "Medico-legal (MLC) number" in missing and "ICD-10 code" in missing and "Complaints, with how long" not in missing and "Admission date and time" not in missing and "PM-JAY ID" not in missing
    assert "Package booked" in [x["label"] for x in js("claimCheck(C([], {payer: 'Ayushman Bharat'}))")["missing"]]


CASE = """C([f('stay', 'Admitted', '03/11/26 4:30 pm'), f('stay', 'Sex', 'F'), f('diagnosis', '', 'Acute appendicitis'), f('dcmeds', '', 'Tab Cefixime 200 mg BD'), f('procedures', 'Operation', 'Tubectomy NOT done'), f('investigations', 'Hb', '11 g/dL', '04/11/26'), {...f('allergy', '', 'Penicillin'), state: 'no'}],
       {name: 'A <b>', abha: '91-0000-0000-0000', consultant: 'Dr T', regno: 'T1', hfr: 'IN0', dod: '08/11/26', icd: 'K35.8'}, {approval: {name: 'x'}, practice: PRACTICE})"""


def test_record_holds_only_confirmed_facts_and_says_when_it_is_practice():
    made = [js(f"record({CASE.replace('PRACTICE', p)}, {{hospital: 'H', cleared: true}})") for p in ("false", "true")]
    kinds = {e["resource"]["resourceType"]: e["resource"] for e in made[0]["entry"]}
    links = {e["fullUrl"] for e in made[0]["entry"]}
    assert kinds["Composition"]["status"] == "final" and made[1]["entry"][0]["resource"]["status"] == "preliminary" and "practice" in made[1]["entry"][0]["resource"]["title"]
    assert "AllergyIntolerance" not in kinds and kinds["Procedure"]["status"] == "not-done" and kinds["Encounter"]["period"] == {"start": "2026-11-03T16:30:00+05:30", "end": "2026-11-08"}
    assert kinds["Condition"]["code"]["coding"] == [{"system": "http://hl7.org/fhir/sid/icd-10", "code": "K35.8"}]
    assert all(r["reference"] in links for s in kinds["Composition"]["section"] for r in s["entry"])
    assert js("needs(C([], {}))")[0] == "the patient’s name"
