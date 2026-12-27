import io
import json
import threading

import httpx
import pytest
from conftest import PW, photo
from docx import Document
from PIL import Image
from sqlalchemy import select, text

from lumina import ai, clinical, config
from lumina.db import Audit, Case, Fact, FactEvent, Page, now
from lumina.security import Vault, audit_intact
from stub import Fake


def test_photo_to_approved_word_file(world):
    r, k = world.client("a-resident"), world.client("a-consultant")
    case = world.read_case(r)
    d = r.get(f"/api/cases/{case}").json()
    assert r.get(f"/api/cases/{case}/word").status_code == 422                 # nothing checked yet
    dose = next(f for f in d["facts"] if f["label"] == "Ceftriaxone")
    assert dose["second"] == "differs" and "1 g" in dose["alt"]                # 7 g against 1 g is caught
    d = world.check_all(r, case)
    assert d["blockers"] == [] and d["accuracy"]["corrected"] == 1 == d["accuracy"]["corrected_flagged"]
    draft = Document(io.BytesIO(r.get(f"/api/cases/{case}/word").content))
    assert "DRAFT" in draft.sections[0].header.paragraphs[0].text
    d = r.post(f"/api/cases/{case}/submit", json={"rev": d["rev"], "consultant": "a-consultant"}).json()
    assert d["status"] == "submitted" and not d["can_approve"]
    assert r.post(f"/api/cases/{case}/approve", json={"rev": d["rev"], "password": PW}).status_code == 403
    assert k.post(f"/api/cases/{case}/approve", json={"rev": d["rev"], "password": "wrong"}).status_code == 403
    assert k.post(f"/api/cases/{case}/approve", json={"rev": d["rev"] - 1, "password": PW}).status_code == 409
    d = k.post(f"/api/cases/{case}/approve", json={"rev": d["rev"], "password": PW}).json()
    assert d["status"] == "approved"
    doc = Document(io.BytesIO(k.get(f"/api/cases/{case}/word").content))
    words = "\n".join(p.text for p in doc.paragraphs)
    assert doc.styles["Normal"].font.name == "Times New Roman" and doc.tables[0].cell(0, 0).text.startswith("NAME: Fictional Person")
    assert "Inj Ceftriaxone 1 g" in words and "Approved electronically by consultant a" in words
    assert "DRAFT" not in doc.sections[0].header.paragraphs[0].text
    f = d["facts"][0]                                                          # approved means locked
    assert r.patch(f"/api/facts/{f['id']}", json={"ver": f["ver"], "state": "ok", "value": "99"}).status_code == 409
    d = r.post(f"/api/cases/{case}/reopen", json={"note": "fix"}).json()       # reopening cancels the approval
    assert d["status"] == "open" and d["approval"] is None


def test_other_hospitals_and_colleagues_cannot_see_a_case(world):
    r = world.client("a-resident")
    case = world.read_case(r)
    d = r.get(f"/api/cases/{case}").json()
    page, f = d["pages"][0]["id"], d["facts"][0]
    for who, code in (("b-resident", 404), ("a-resident2", 404), ("b-consultant", 404), ("a-admin", 403), (None, 401)):
        c = world.client(who)
        for method, path, body in (
                ("GET", f"/api/cases/{case}", None), ("PATCH", f"/api/cases/{case}", {"course": "x"}),
                ("DELETE", f"/api/cases/{case}", None), ("GET", f"/api/cases/{case}/word", None),
                ("GET", f"/api/pages/{page}/image", None), ("DELETE", f"/api/pages/{page}", None),
                ("PATCH", f"/api/facts/{f['id']}", {"ver": f["ver"], "state": "no"}),
                ("POST", f"/api/cases/{case}/read", None), ("POST", f"/api/cases/{case}/reopen", {}),
                ("POST", f"/api/cases/{case}/facts", {"section": "advice", "value": "x"}),
                ("POST", f"/api/cases/{case}/course", None),
                ("POST", f"/api/cases/{case}/approve", {"rev": d["rev"], "password": PW}),
                ("POST", f"/api/cases/{case}/submit", {"rev": d["rev"], "consultant": "a-consultant"})):
            assert c.request(method, path, json=body).status_code == code, (who, method, path)
        if who and who != "a-admin":
            assert c.get("/api/cases").json() == []
    d = world.check_all(r, case)
    assert r.post(f"/api/cases/{case}/submit", json={"rev": d["rev"], "consultant": "b-consultant"}).status_code == 422
    assert world.client("a-resident").get("/api/admin").status_code == 403


def test_two_people_editing_one_fact(world):
    r = world.client("a-resident")
    case = world.read_case(r)
    f = r.get(f"/api/cases/{case}").json()["facts"][0]
    body = {"ver": f["ver"], "state": "ok"}
    assert r.patch(f"/api/facts/{f['id']}", json=body).status_code == 200
    assert r.patch(f"/api/facts/{f['id']}", json={"ver": f["ver"], "state": "no"}).status_code == 409
    with world.sessions() as db:
        assert db.scalar(select(FactEvent).where(FactEvent.fact_id == f["id"])).user_id == "a-resident"


def test_ward_medicines_need_two_equal_readings_to_be_confirmed_together():
    f = {"sure": True, "second": "same", "section": "treatment"}
    assert not clinical.needs_own_check(f)
    assert all(clinical.needs_own_check(f | x) for x in ({"sure": False}, {"second": "differs"}, {"second": "none"}, {"second": "only"}, {"section": "dcmeds"}, {"section": "allergy"}))


def test_confirming_together_refuses_home_medicines_allergies_and_doubts(world):
    r = world.client("a-resident")
    case = world.read_case(r)
    facts = r.get(f"/api/cases/{case}").json()["facts"]
    risky = {f["label"] for f in facts if f["own_check"]}
    assert risky == {"Allergy", "Ceftriaxone", "Cefixime"}          # the two readings of ceftriaxone differ
    ref = lambda fs: {"facts": [{"id": f["id"], "ver": f["ver"]} for f in fs]}
    assert r.post(f"/api/cases/{case}/confirm", json=ref(facts)).status_code == 422
    assert all(f["state"] == "todo" for f in r.get(f"/api/cases/{case}").json()["facts"])      # all or nothing
    d = r.post(f"/api/cases/{case}/confirm", json=ref([f for f in facts if not f["own_check"]])).json()
    assert {f["label"] for f in d["facts"] if f["state"] == "todo"} == risky
    assert r.post(f"/api/cases/{case}/confirm", json=ref(facts[:1])).status_code == 409
    c2 = world.client("a-resident2")
    assert c2.post(f"/api/cases/{world.read_case(c2)}/confirm", json=ref(facts[:1])).status_code == 404


def test_nothing_clinical_is_stored_in_clear(world):
    r = world.client("a-resident")
    case = world.read_case(r)
    r.patch(f"/api/cases/{case}", json={"course": "Fever settled"})
    with world.engine.connect() as c:
        for table in ("cases", "pages", "facts", "fact_events", "audit"):
            for row in c.execute(text(f"select * from {table}")):
                raw = b" ".join(bytes(v) if isinstance(v, (bytes, memoryview)) else str(v).encode() for v in row)
                for word in (b"Fictional Person", b"Ceftriaxone", b"16,200", b"Fever", b"\xff\xd8\xff"):
                    assert word not in raw, (table, word)


def test_audit_log_shows_tampering(world):
    r = world.client("a-resident")
    world.read_case(r)
    key = world.settings.audit_key
    with world.sessions.begin() as db:
        assert audit_intact(db, key, "a")
        row = db.scalars(select(Audit).where(Audit.inst == "a").order_by(Audit.id)).all()[1]
        row.action = "nothing"
        db.flush()
        assert not audit_intact(db, key, "a")


def test_sign_in_protections(world):
    c = world.client()
    for _ in range(5):
        assert c.post("/api/login", json={"username": "a-resident", "password": "x"}).status_code == 401
    assert c.post("/api/login", json={"username": "a-resident", "password": PW}).status_code == 401   # locked
    assert c.post("/api/login", json={"username": "nobody", "password": "x"}).status_code == 401
    c = world.client("a-consultant")
    assert c.post("/api/cases", json={}, headers={"x-lumina": ""}).status_code == 403                 # forged request
    page = c.get("/api/me")
    assert "script-src 'self'" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-store"
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401


def test_new_user_must_change_password_and_can_be_disabled(world):
    a = world.client("a-admin")
    new = a.post("/api/admin/users", json={"username": "Dr.New", "name": "Dr New", "role": "resident"}).json()
    c = world.client()
    assert c.post("/api/login", json=new).json()["must_change"]
    assert c.get("/api/cases").status_code == 403
    assert c.post("/api/password", json={"current": new["password"], "new": "short"}).status_code == 422
    assert c.post("/api/password", json={"current": new["password"], "new": "a much longer one 9"}).status_code == 200
    assert c.get("/api/cases").status_code == 200
    uid = next(u["id"] for u in a.get("/api/admin").json()["users"] if u["username"] == "dr.new")
    assert world.client("b-admin").patch(f"/api/admin/users/{uid}", json={"active": False}).status_code == 404
    a.patch(f"/api/admin/users/{uid}", json={"active": False})
    assert c.get("/api/cases").status_code == 401


def test_daily_limit_holds_under_simultaneous_requests(world):
    world.client("a-admin").put("/api/admin/limit", json={"daily_pages": 3})
    clients, cases = [world.client("a-resident") for _ in range(6)], []
    for i, c in enumerate(clients):
        case = c.post("/api/cases", json={"name": str(i)}).json()["id"]
        c.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", photo())})
        cases.append(case)
    codes = []
    ts = [threading.Thread(target=lambda c=c, k=k: codes.append(c.post(f"/api/cases/{k}/read").status_code))
          for c, k in zip(clients, cases)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200] * 3 + [429] * 3


def test_uploads(world):
    r = world.client("a-resident")
    case = r.post("/api/cases", json={"name": "x"}).json()["id"]
    up = lambda b: r.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", b)})
    assert up(b"<svg onload=alert(1)>").status_code == 422 and up(photo(size=(200, 200))).status_code == 422
    im, out = Image.open(io.BytesIO(photo())), io.BytesIO()
    exif = Image.Exif()
    exif[0x010E], exif[0x0112] = "secret place", 6
    im.save(out, "JPEG", exif=exif)
    page = up(out.getvalue()).json()["id"]
    got = r.get(f"/api/pages/{page}/image").content
    assert b"secret place" not in got and Image.open(io.BytesIO(got)).size == (1200, 900)   # turned upright, no metadata
    assert up(out.getvalue()).status_code == 409


class Stub(Fake):
    def __init__(self, errors=(), second_error=None, answer=None):
        self.errors, self.second_error, self.answer = list(errors), second_error, answer

    def first(self, page, strips=()):
        if self.errors:
            raise self.errors.pop(0)
        return (self.answer, ("m", 1, 2)) if self.answer else super().first(page, strips)

    def second(self, strips, items):
        assert not any("16,200" in str(i) for i in items)          # the second reader never sees the first's values
        if self.second_error:
            raise self.second_error
        if self.answer:
            return {"items": [], "missed": []}, ("m", 1, 2)
        return super().second(strips, items)


def queue_one(world):
    r = world.client("a-resident")
    case = r.post("/api/cases", json={"name": "x"}).json()["id"]
    r.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", photo())})
    r.post(f"/api/cases/{case}/read")
    return r, case


def due_now(world):
    with world.sessions.begin() as db:
        for p in db.scalars(select(Page)):
            p.due = now()


def test_reader_retries_then_gives_up(world):
    r, case = queue_one(world)
    world.worker.provider = Stub([ai.AIError("busy", retry=True), RuntimeError("boom")])
    for _ in range(3):
        world.drain()
        due_now(world)
    assert r.get(f"/api/cases/{case}").json()["pages"][0]["status"] == "done"
    r, case = queue_one(world)
    world.worker.provider = Stub([ai.AIError("busy", retry=True)] * 3)
    for _ in range(4):
        world.drain()
        due_now(world)
    page = r.get(f"/api/cases/{case}").json()["pages"][0]
    assert page["status"] == "failed" and page["error"] == "busy"
    r, case = queue_one(world)
    world.worker.provider = Stub([ai.AIError("declined")])
    world.drain()
    assert r.get(f"/api/cases/{case}").json()["pages"][0]["status"] == "failed"


def test_a_page_is_read_by_one_worker_and_late_results_are_dropped(world):
    r, case = queue_one(world)
    job = world.worker.claim()
    assert job and world.worker.claim() is None
    due_now(world)
    with world.sessions.begin() as db:
        db.scalar(select(Page)).due = now().replace(year=2020)       # the first worker died
    world.drain()
    n = len(r.get(f"/api/cases/{case}").json()["facts"])
    world.worker.claim = lambda real=world.worker.claim, once=[job]: once.pop() if once else real()
    world.drain()                                                    # the first worker wakes and reports late
    assert len(r.get(f"/api/cases/{case}").json()["facts"]) == n


def test_failed_second_reading_needs_every_fact_checked(world):
    r, case = queue_one(world)
    world.worker.provider = Stub(second_error=ai.AIError("declined"))
    world.drain()
    assert all(f["own_check"] for f in r.get(f"/api/cases/{case}").json()["facts"])


def test_bad_ai_output_is_filtered(world):
    r, case = queue_one(world)
    world.worker.provider = Stub(answer={"patient": "x", "facts": [
        {"section": "nonsense", "label": "a", "value": "b"}, "text", {"section": "dcmeds", "label": "Drug", "value": "Tab [?] 5 mg", "sure": True}]})
    world.drain()
    facts = r.get(f"/api/cases/{case}").json()["facts"]
    assert len(facts) == 1 and not facts[0]["sure"]
    assert r.patch(f"/api/facts/{facts[0]['id']}", json={"ver": 1, "state": "ok"}).status_code == 422


def test_old_cases_are_deleted(world):
    r = world.client("a-resident")
    case = world.read_case(r)
    world.worker.purge()
    assert r.get(f"/api/cases/{case}").status_code == 200
    with world.sessions.begin() as db:
        db.get(Case, case).updated = now().replace(year=2020)
    world.worker.purge()
    with world.sessions() as db:
        assert not db.scalars(select(Fact)).all() and not db.scalars(select(Page.id)).all()


@pytest.mark.parametrize("section,a,b,agree", [
    ("treatment", "Inj Ceftriaxone 1 g IV BD", "Inj. ceftriaxone 1 g IV BD", True),
    ("treatment", "Inj Ceftriaxone 1 g IV BD", "Inj Ceftriaxone 7 g IV BD", False),
    ("treatment", "Tab Digoxin 0.25 mg OD", "Tab Digoxin 25 mg OD", False),
    ("treatment", "Tab Thyroxine 25 mcg OD", "Tab Thyroxine 25 mg OD", False),
    ("dcmeds", "Tab Metoprolol 25 mg OD", "Tab Metoprolol 25 mg BD", False), ("dcmeds", "Tab Metoprolol 25 mg OD", "Tab Metoprolol 25 mg", False),
    ("dcmeds", "Tab Prednisone 10 mg", "Tab Prednisolone 10 mg", False),
    ("treatment", "Tab Hydralazine 25 mg", "Tab Hydroxyzine 25 mg", False),
    ("investigations", "16,200", "16200", True), ("investigations", "1.10", "1.1", True),
    ("complaints", "chest pain present", "No chest pain present", False)])
def test_comparing_readings(section, a, b, agree):
    assert clinical.readings_agree(section, "x", a, b) is agree


def fact(section, label, value, date="", state="ok"):
    return dict(section=section, label=label, value=value, date=date, state=state, second="same", sure=True, original=value)


def test_blocks():
    a = [fact("investigations", "Hb", "11.4", "3/11"), fact("investigations", "Hb", "7.4", "3/11")]
    done = [{"status": "done", "patient": {"age": "52"}}, {"status": "done", "patient": {"age": "35"}}]
    text = " ".join(clinical.blockers(a, done, "TLC fell to 8,900", [], False))
    for part in ("different values", "different patients", "8900", "Allergies: not found", "Discharge medicines: not found"):
        assert part in text


def test_a_medicine_on_two_pages_is_listed_once():
    twice = [fact("dcmeds", "Cefixime", "Tab Cefixime 200 mg BD"), fact("dcmeds", "Cefixime", "Tab. Cefixime 200 mg BD"),
             fact("dcmeds", "Cefixime", "Tab Cefixime 200 mg BD")]
    lines = [b["line"][0][0] for b in clinical.build({}, twice, "", "H")["blocks"] if "line" in b]
    assert [x for x in lines if "Cefixime" in x] == ["Tab Cefixime 200 mg BD", "Tab. Cefixime 200 mg BD"]     # different writing stays visible


def test_summary_follows_the_hospital_layout():
    facts = [fact("stay", "Age", "24 years"), fact("stay", "Date of admission", "12/11/25"), fact("investigations", "Hb", "11.9", "13/11/25"),
             fact("investigations", "TLC", "11.9", "12/11/25"), fact("investigations", "Hb", "12.8", "12/11/25"), fact("investigations", "Creatinine", "0.5", "12/11/25"),
             fact("investigations", "Blood group", "O positive"), fact("investigations", "HBsAg", "negative", "12/11/25"), fact("exam", "BP", "110/80"), fact("exam", "CVS", "S1 S2 heard"),
             fact("treatment", "x", "Inj Ceftriaxone 1 g IV BD")]
    blocks = clinical.build({"name": "A", "dept": "OBG", "guardian": "B"}, facts, "", "H")["blocks"]
    assert blocks[0] == {"title": "DEPARTMENT OF OBG"}
    assert blocks[1]["id"] == [["NAME: A", "AGE: 24 years", "SEX: "], ["IP. NO: ", "UHID NO: "], ["WARD: ", "DOA: 12/11/25", "DOD: "], "HUSBAND NAME: B"]
    tables = [b["table"] for b in blocks if "table" in b]
    assert tables == [[["DATE", "Hb(g/dL)", "WBC(T/mm\u00b3)"], ["12/11/25", "12.8", "11.9"], ["13/11/25", "11.9", ""]], [["DATE", "CREATININE(mg/dL)"], ["12/11/25", "0.5"]], [["DATE", "HBsAg"], ["12/11/25", "negative"]]]
    words = json.dumps(blocks)
    for f in facts:                                              # nothing confirmed may go missing from the page
        assert f["value"] in words, f


@pytest.mark.parametrize("label,values,heading,cells", [
    ("Hb", ["12.8", "11.9"], "Hb(g/dL)", ["12.8", "11.9"]), ("Hb", ["128"], "Hb", ["128"]),                   # g/L, so no unit is guessed
    ("TLC", ["16,200"], "WBC(/mm\u00b3)", ["16,200"]), ("WBC", ["11.99"], "WBC(T/mm\u00b3)", ["11.99"]), ("TLC", ["11.9", "16,200"], "WBC", ["11.9", "16,200"]),
    ("Platelets", ["277"], "PLT(T/mm\u00b3)", ["277"]), ("Platelets", ["1,50,000"], "PLT(/mm\u00b3)", ["1,50,000"]), ("Platelets", ["2.5"], "PLT(lakh/mm\u00b3)", ["2.5"]), ("Platelets", ["8"], "PLT", ["8"]),
    ("Hb", ["12.8 g/dL", "11.9 g/dl"], "Hb(g/dL)", ["12.8", "11.9"]), ("Hb", ["12.8 g/dL", "11.9"], "Hb", ["12.8 g/dL", "11.9"]), ("Hb", ["not done"], "Hb", ["not done"]),
    ("RBS", ["6.1"], "RBS", ["6.1"]), ("Creatinine", ["88"], "CREATININE", ["88"]), ("Creatinine", ["0.6 mg%"], "CREATININE(mg%)", ["0.6"])])
def test_units_are_added_only_when_certain(label, values, heading, cells):
    rows = [fact("investigations", label, v, f"{i + 1}/11/25") for i, v in enumerate(values)]
    table = next(b["table"] for b in clinical.build({}, rows, "", "H")["blocks"] if "table" in b)
    assert table[0][1] == heading and [r[1] for r in table[1:]] == cells


def test_history_keeps_page_order_and_undated_results_go_last():
    rows = [fact("complaints", "", "Pain abdomen since today", "19/11/26"), fact("complaints", "", "No fever"), fact("investigations", "Hb", "11"), fact("investigations", "Hb", "12", "19/11/26")]
    assert [f["value"] for f in clinical.confirmed(rows, "complaints")] == ["Pain abdomen since today", "No fever"]
    assert [f["value"] for f in clinical.confirmed(rows, "investigations")] == ["12", "11"]


def tables(rows):
    blocks = clinical.build({}, rows, "", "H")["blocks"]
    return {blocks[i - 1]["line"][0][0] if "line" in blocks[i - 1] else "": b["table"] for i, b in enumerate(blocks) if "table" in b}


def test_tables_are_grouped_and_in_date_order():
    rows = [fact("investigations", *x) for x in (("Hb", "11.4 g/dL", "28/11/26"), ("Repeat Hb", "10.9 g/dL", "19.11.2026"), ("Hb", "12.9 g/dL", "19/11/2026"), ("PCV", "39.5", "19/11/26"), ("Hb", "9 g/dL", ""), ("Repeat Hb", "8 g/dL", ""),
            ("VDRL", "NR", "19/11/26"), ("HIV", "NR", "19/11/26"), ("Urine WBC", "1-2/hpf", "19/11/26"), ("Urine pH", "6.5", "19/11/26"), ("CT", "4 min", "19/11/26"), ("BT", "2 min", "19/11/26"), ("CT", "CT brain normal", "19/11/26"))]
    t = tables(rows)
    assert t["INVESTIGATIONS:"] == [["DATE", "Hb(g/dL)", "PCV(%)"], ["19/11/2026", "12.9", "39.5"], ["19/11/2026 (repeat)", "10.9", ""], ["28/11/26", "11.4", ""], ["No date", "9", ""], ["Repeat, no date", "8", ""]]
    assert t["COAGULATION"] == [["DATE", "BT(min)", "CT(min)"], ["19/11/2026", "2", "4"]] and t["SEROLOGY"][0] == ["DATE", "HIV", "VDRL"] and t["URINE ROUTINE"][1] == ["19/11/2026", "6.5", "1-2/hpf"]
    assert "CT brain normal" in json.dumps(clinical.build({}, rows, "", "H"))


def test_dates_without_a_year_sort_across_new_year():
    rows = [fact("treatment", "", v, d) for v, d in (("C", "2/1"), ("Z", ""), ("A", "30/12/26"), ("B", "31/12"), ("D", "3/1/27"))]
    assert [f["value"] for f in clinical.confirmed(rows, "treatment")] == ["A", "B", "C", "D", "Z"]


def test_examination_is_in_the_usual_order():
    rows = [fact("exam", k, "x") for k in ("PV", "CNS", "RS", "BP", "PA", "CVS", "Pallor", "PR", "Temperature", "Gait")]
    lines = [b["line"][0][0] for b in clinical.build({}, rows, "", "H")["blocks"] if "line" in b]
    assert [x for x in lines if x in ("Pallor: ", "CVS: ", "RS: ", "CNS: ", "PA: ", "PV: ", "Gait: ")] == ["Pallor: ", "CVS: ", "RS: ", "CNS: ", "PA: ", "PV: ", "Gait: "]
    assert "Temperature: x   PR: x   BP: x" in lines


def test_urea_nitrogen_is_not_printed_as_urea():
    words = json.dumps(clinical.build({}, [fact("investigations", "BUN", "14")], "", "H"))
    assert "BUN: 14" in words and "UREA" not in words


def test_a_third_reading_breaks_ties_but_a_person_still_decides():
    from lumina import worker
    f = lambda v, alt: {"section": "treatment", "label": "Ceftriaxone", "value": v, "alt": alt, "date": "", "where": "", "second": "differs", "sure": True}
    facts = [f("Inj Ceftriaxone 7 g IV", "Inj Ceftriaxone 1 g IV"), f("Inj Pan 40 mg IV", "Inj Pan 80 mg IV"), f("Inj Emeset 4 mg IV", ""), f("Inj Lasix 20 mg IV", "Inj Lasix 40 mg IV")]

    class Third:
        def third(self, strips, items):
            assert not any("mg" in str(i) or " g " in str(i) for i in items)
            return {"items": [{"id": 0, "value": "Inj Ceftriaxone 1 g IV"}, {"id": 1, "value": "Inj Pan 40 mg IV"}, {"id": 2, "value": "Inj Emeset 4 mg IV"}, {"id": 3, "value": "Inj Lasix 60 mg IV"}, {"id": 99, "value": "x"}]}, ("m", 1, 1)
    worker._third(Third(), [], facts, [])
    assert [x.get("vote") for x in facts] == ["second", "first", None, None] and [x["second"] for x in facts] == ["differs", "differs", "same", "differs"]
    assert facts[0]["value"].startswith("Inj Ceftriaxone 7") and clinical.needs_own_check(facts[0]) and clinical.needs_own_check(facts[1])


def test_shadows_are_lifted():
    import io as _io
    from PIL import Image, ImageDraw
    from lumina import images
    im = Image.new("RGB", (800, 800), (235, 235, 230))
    ImageDraw.Draw(im).rectangle((0, 400, 800, 800), fill=(95, 95, 92))
    for y in (200, 600):
        ImageDraw.Draw(im).rectangle((300, y, 306, y + 60), fill=(30, 35, 70) if y < 400 else (12, 14, 28))
    b = _io.BytesIO(); im.save(b, "JPEG", quality=95)
    out = Image.open(_io.BytesIO(images.even(b.getvalue()))).convert("L")
    assert abs(out.getpixel((100, 200)) - out.getpixel((100, 700))) < 12 and out.getpixel((303, 630)) < 90      # paper evened, ink still dark


def test_provider_request_and_errors():
    seen = []

    def reply(request):
        seen.append(request)
        return replies.pop(0)
    good = {"content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": '{"items":[],"missed":[]}'}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 5, "output_tokens": 6}}
    replies = [httpx.Response(200, json=good), httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(401),
               httpx.Response(200, json={**good, "stop_reason": "refusal"}), httpx.Response(200, json={**good, "stop_reason": "max_tokens"})]
    p = ai.Anthropic("key", "one", "two", httpx.Client(transport=httpx.MockTransport(reply)))
    assert p.second([b"x"], []) == ({"items": [], "missed": []}, ("two", 5, 6))
    assert b'"json_schema"' in seen[0].content and seen[0].headers["x-api-key"] == "key"
    for retry in (True, False, False, False):
        with pytest.raises(ai.AIError) as e:
            p.first(b"x")
        assert e.value.retry is retry


def test_app_refuses_to_start_without_real_services(monkeypatch):
    env = {"LUMINA_DATA_KEYS": "k", "LUMINA_AUDIT_KEY": "a" * 40, "DATABASE_URL": "postgresql+psycopg://x/y"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert config.from_env().cookie_secure and not config.from_env().cleared
    assert not config.from_env().reader
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k" * 30)
    assert config.from_env().reader
    monkeypatch.setenv("LUMINA_HOSPITAL_APPROVAL", "MS office letter 12/2027")
    assert config.from_env().cleared
    for k in env:
        with monkeypatch.context() as m:
            m.delenv(k)
            with pytest.raises(config.ConfigError):
                config.from_env()


def test_keys_can_be_rotated():
    from cryptography.fernet import Fernet
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    blob = Vault([old]).seal("x")
    assert Vault([new]).open(Vault([new, old]).rotate(blob)) == "x"


def test_first_administrator_can_be_made_once_in_the_browser(world):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from lumina.api import create_app
    from lumina.db import Institution, User
    app = create_app(replace(world.settings, setup_code="setup-code-123"), Fake(), world.sessions)
    c = TestClient(app, headers={"x-lumina": "1"})
    body = {"code": "setup-code-123", "hospital": "New H", "name": "A", "username": "Boss", "password": PW}
    assert not c.get("/api/setup").json()["needed"] and c.post("/api/setup", json=body).status_code == 409
    with world.sessions.begin() as db:
        for table in (Audit, User, Institution):
            for row in db.scalars(select(table)):
                db.delete(row)
            db.flush()
    assert c.get("/api/setup").json()["needed"]
    assert c.post("/api/setup", json={**body, "code": "wrong"}).status_code == 403
    assert c.post("/api/setup", json={**body, "password": "short"}).status_code == 422
    assert c.post("/api/setup", json=body).json()["role"] == "admin"
    assert c.get("/api/admin").status_code == 200 and not c.get("/api/setup").json()["needed"]
    assert c.post("/api/setup", json=body).status_code == 409
    for _ in range(12):
        c.post("/api/setup", json={**body, "code": "wrong"})
    assert c.post("/api/setup", json=body).json()["detail"] == "Setup is closed."
    assert world.client().post("/api/setup", json=body).status_code == 403          # no code set, no setup


def test_reading_inside_the_web_server(world):
    import time
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from lumina.api import create_app
    with TestClient(create_app(replace(world.settings, worker_inside=True), Fake(), world.sessions), headers={"x-lumina": "1"}) as c:
        c.post("/api/login", json={"username": "a-resident", "password": PW})
        case = c.post("/api/cases", json={"name": "x"}).json()["id"]
        c.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", photo())})
        c.post(f"/api/cases/{case}/read")
        for _ in range(60):
            if c.get(f"/api/cases/{case}").json()["pages"][0]["status"] == "done":
                break
            time.sleep(0.2)
        else:
            pytest.fail("page was not read")


def test_database_addresses():
    assert config.database_address("postgres://a@b/c") == config.database_address("postgresql://a@b/c") == "postgresql+psycopg://a@b/c"


def test_keys_generated_by_a_host_work(monkeypatch):
    import base64
    for k, v in {"LUMINA_AUDIT_KEY": "a" * 40, "ANTHROPIC_API_KEY": "k", "DATABASE_URL": "postgres://x/y"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("LUMINA_DATA_KEYS", base64.b64encode(b"\xfb\xff" * 16).decode())
    vault = Vault(config.from_env().data_keys)
    assert vault.open(vault.seal("x")) == "x"


def test_works_by_hand_until_a_key_is_added(world):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from lumina.api import create_app
    c = TestClient(create_app(replace(world.settings, anthropic_key="later"), sessions=world.sessions), headers={"x-lumina": "1"})
    assert not c.post("/api/login", json={"username": "a-resident", "password": PW}).json()["reader"]
    case = c.post("/api/cases", json={"name": "x"}).json()["id"]
    c.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", photo())})
    assert c.post(f"/api/cases/{case}/read").status_code == 503 == c.post(f"/api/cases/{case}/course").status_code
    assert c.get(f"/api/cases/{case}").json()["blockers"][0] == "No case sheet has been read yet."
    for section in clinical.ESSENTIAL:
        d = c.post(f"/api/cases/{case}/facts", json={"section": section, "label": "L", "value": "typed"}).json()
    assert d["blockers"] == [] and c.get(f"/api/cases/{case}/word").status_code == 200
    assert world.client("a-resident").get(f"/api/cases/{case}").json()["blockers"] == ["Some pages have not been read."]
