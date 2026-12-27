"""Clinical rules: what needs checking, when a summary is blocked, and how it is put together.

The summary is assembled by this code from facts a person confirmed. AI never writes into it,
except the optional hospital-course paragraph, which a person must accept and whose numbers are checked.
"""
import hashlib
import json
import re

SECTIONS = {
    "stay": "Admission details", "admdx": "Admitting diagnosis", "diagnosis": "Final diagnosis",
    "complaints": "Chief complaints", "obstetric": "Obstetric history", "menstrual": "Menstrual history",
    "past": "Past and personal history", "family": "Family history", "allergy": "Allergies",
    "exam": "On examination", "investigations": "Investigations", "procedures": "Operations and procedures",
    "treatment": "Treatment given", "course": "Course in the hospital", "condition": "Condition at discharge",
    "dcmeds": "Discharge medicines", "advice": "Discharge advice", "followup": "Follow-up",
}
CRITICAL = {"allergy", "admdx", "diagnosis", "investigations", "treatment", "dcmeds", "procedures"}
ESSENTIAL = ("allergy", "diagnosis", "condition", "dcmeds", "advice", "followup")
IDENTITY = {"name": "Patient name", "ipno": "IP number", "uhid": "UHID number", "ward": "Ward",
            "dod": "Discharge date",
            "guardian": "Husband or guardian", "dept": "Department", "chief": "Unit chief", "consultant": "Consultants",
            "pgs": "Duty postgraduates", "emergency": "Emergency contact", "explained_by": "Summary explained by",
            "explained_to": "Summary explained to"}
USUAL = ("dept", "chief", "consultant", "pgs", "emergency", "explained_by")      # carried over from the last case
# Blood results are set out as dated tables. A test whose name is not here is printed on its own line, never dropped.
PANELS = [
    ["", [["Hb", ["hb", "hgb", "hemoglobin", "haemoglobin"]], ["RBC", ["rbc", "rbccount"]], ["PCV", ["pcv", "hct", "hematocrit"]],
          ["PLT", ["plt", "platelet", "platelets", "plateletcount"]], ["WBC", ["wbc", "tlc", "tc", "totalcount", "wbccount"]],
          ["ESR", ["esr"]]]],
    ["RFT", [["RBS", ["rbs", "grbs"]], ["UREA", ["urea", "bloodurea", "surea", "bun"]],
             ["CREATININE", ["creatinine", "creat", "screatinine", "scr", "serumcreatinine", "screat"]],
             ["URIC ACID", ["uricacid", "suricacid"]], ["SODIUM", ["sodium", "na", "na+"]], ["POTASSIUM", ["potassium", "k", "k+"]],
             ["CHLORIDE", ["chloride", "cl", "cl-"]]]],
    ["LFT", [["TP", ["tp", "totalprotein"]], ["ALB", ["alb", "albumin"]], ["GLB", ["glb", "globulin"]], ["A:G", ["a:g", "ag", "agratio"]],
             ["TB", ["tb", "totalbilirubin", "tbil"]], ["DB", ["db", "directbilirubin", "dbil"]], ["SGOT", ["sgot", "ast"]],
             ["SGPT", ["sgpt", "alt"]], ["ALP", ["alp"]]]],
]


def norm(text):
    return re.sub(r"[^\w.]+", " ", str(text or "").lower()).strip()


def numbers(text):
    text = re.sub(r"(?<=\d),(?=\d{2,3}(?:\D|$))", "", str(text or ""))
    # 2.50 and 2.5 are the same number; 0.5 and 5 are not
    return [("%f" % float(n)).rstrip("0").rstrip(".") for n in re.findall(r"\d+(?:\.\d+)?", text)]


def _similar(a, b):
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        new = [i]
        for j, cb in enumerate(b, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (ca != cb)))
        row = new
    return 1 - row[-1] / max(len(a), len(b), 1)


NEG = re.compile(r"\b(no|not|nil|non|never|without|absent|negative|denies|nkda)\b")


def _words(text):
    return re.sub(r"[^a-z%]+", " ", str(text).lower()).split()


def readings_agree(section, label, first, second):
    """Strict where a slip could hurt: mg against mcg, OD against BD, or one drug name for another never agree."""
    if numbers(first) != numbers(second):
        return False
    if bool(NEG.search(norm(first))) != bool(NEG.search(norm(second))):
        return False
    a, b = _words(first), _words(second)
    name = _words(label)
    if a == b or name + a == b or a == name + b:
        return True
    if section in CRITICAL:
        return len(a) == len(b) and all(
            x == y or (min(len(x), len(y)) > 4 and _similar(x, y) >= 0.85) for x, y in zip(a, b))
    return _similar(" ".join(a)[:600], " ".join(b)[:600]) >= 0.6


OWN = {"allergy", "treatment", "dcmeds"}


def needs_own_check(fact):
    """True if a person must confirm this fact by itself.

    The rest are confirmed together, but only beside the part of the page they came from, and only when two
    independent readings agreed. Medicines and allergies always get their own check.
    """
    return not fact["sure"] or fact["second"] != "same" or fact["section"] in OWN


def date_key(text):
    m = re.search(r"(\d{1,2})\D+(\d{1,2})(?:\D+(\d{2,4}))?", text or "")
    return (int(m[3] or 0) % 100, int(m[2]), int(m[1])) if m else (0, 0, 0)


def confirmed(facts, section):
    """Confirmed facts in date order. The same thing written on two pages appears once."""
    seen, out = set(), []
    for f in sorted((f for f in facts if f["state"] == "ok" and f["section"] == section),
                    key=lambda f: date_key(f["date"])):
        key = (norm(f["label"]), norm(f["value"]), norm(f["date"]))
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def clashes(facts):
    groups = {}
    for f in facts:
        if f["state"] == "ok" and norm(f["label"]) and f["section"] in ("stay", "investigations", "allergy"):
            groups.setdefault((f["section"], norm(f["label"]), norm(f["date"])), []).append(f)
    return [g for g in groups.values() if len({norm(f["value"]) for f in g}) > 1]


def patients_differ(patients):
    for key in ("initials", "age", "sex"):
        seen = {re.sub(r"[^A-Z0-9]", "", str((p or {}).get(key) or "").upper()) for p in patients}
        if len(seen - {""}) > 1:
            return True
    return False


def stray_numbers(course, facts):
    have = {n for f in facts if f["state"] == "ok" for n in numbers(f"{f['value']} {f['date']} {f['label']}")}
    return [n for n in dict.fromkeys(numbers(course)) if n not in have]


def missing_sections(facts, none):
    present = {f["section"] for f in facts if f["state"] != "no"}
    return [s for s in ESSENTIAL if s not in present and s not in none]


def blockers(facts, pages, course, none, same_patient):
    out, left = [], sum(f["state"] == "todo" for f in facts)
    if not facts:
        out.append("No case sheet has been read yet.")
    if left:
        out.append(f"{left} fact{'s are' if left > 1 else ' is'} not checked yet.")
    if any(p["status"] != "done" for p in pages):
        out.append("Some pages have not been read.")
    if patients_differ([p["patient"] for p in pages]) and not same_patient:
        out.append("The pages may belong to different patients.")
    for g in clashes(facts):
        when = f" on {g[0]['date']}" if g[0]["date"] else ""
        out.append(f"{g[0]['label'] or SECTIONS[g[0]['section']]} has different values{when}: "
                   + " and ".join(f["value"] for f in g) + ". Correct or remove one, or add the time to its label.")
    if stray_numbers(course, facts):
        out.append("The hospital course has numbers that are not in the confirmed facts: "
                   + ", ".join(stray_numbers(course, facts)) + ".")
    out += [f"{SECTIONS[s]}: not found. Add it, or mark it as not documented." for s in missing_sections(facts, none)]
    return out


PLAIN = ("dcmeds", "treatment", "advice", "followup", "admdx", "diagnosis")


def _line(f):
    value, label = f["value"].strip(), f["label"].strip()
    said = f["section"] in ("allergy", "condition") and re.search("^(allerg|condition|status)", norm(label))      # the heading says it
    return value if f["section"] in PLAIN or said or not label or norm(label) in norm(value) else f"{label}: {value}"


def _dated(f):
    return (f"{f['date']}: " if f["date"] and f["section"] != "dcmeds" else "") + _line(f)


def _test(label):
    key = re.sub(r"[^a-z0-9:+-]", "", label.lower())
    return next(((p, c) for p, (_, cols) in enumerate(PANELS) for c, (_, names) in enumerate(cols) if key in names), None)


def _results(rows):
    """Blood group, then one dated table for each panel, then every other result on its own line."""
    out, rest, grids = [], [], {}
    for f in rows:
        where = _test(f["label"])
        if re.search(r"\bblood (group|grouping)\b", norm(f["label"])):
            out.append({"line": [[f"BLOOD GROUP: {f['value']}", 1]]})
        elif where:
            grids.setdefault(where[0], {}).setdefault(f["date"] or "No date", {}).setdefault(where[1], []).append(f["value"])
        else:
            rest.append({"line": [[(f"{f['date']} " if f["date"] else "") + _line(f), 1]]})
    for p in sorted(grids):
        used = sorted({c for row in grids[p].values() for c in row})
        if PANELS[p][0]:
            out += [{"gap": 1}, {"line": [[PANELS[p][0], 1]]}]
        out.append({"table": [["DATE"] + [PANELS[p][1][c][0] for c in used]] + [
            [day] + [" / ".join(row.get(c, [])) for c in used] for day, row in grids[p].items()]})
    return out + ([{"gap": 1}] if grids else []) + rest


def build(identity, facts, course, hospital):
    """The summary as a list of simple blocks, in the hospital's own order, which Word and the screen both draw."""
    who = {k: str(identity.get(k) or "").strip() for k in IDENTITY}
    stay, out = confirmed(facts, "stay"), []

    def take(pattern):
        for f in stay:
            if re.search(pattern, norm(f["label"])):
                stay.remove(f)
                return f["value"]
        return ""

    def section(title, keys, bold=0, only=None):
        items = [x for k in keys for x in ([_dated(f) for f in confirmed(facts, k)] or (
            ["Not documented in the case sheet"] if k in ESSENTIAL else []))] if only is None else only
        if items:
            out.append({"line": [[f"{title}: ", 1], [items[0], bold]]})
            out.extend({"line": [[x, bold]]} for x in items[1:])

    def under(title, items):
        if items:
            out.extend([{"gap": 1}, {"line": [[f"{title}:", 1]]}] + [{"line": [[x, 1]]} for x in items])

    if who["dept"]:
        dept = who["dept"].upper()
        out.append({"title": dept if "DEPARTMENT" in dept else f"DEPARTMENT OF {dept}"})
    husband = "HUSBAND NAME" if re.search(r"obg|obst|gyn", who["dept"].lower()) else "GUARDIAN NAME"
    out.append({"id": [[f"NAME: {who['name']}", f"AGE: {take('^age')}", f"SEX: {take('^(sex|gender)')}"],
                       [f"IP. NO: {who['ipno']}", f"UHID NO: {who['uhid']}"],
                       [f"WARD: {who['ward']}", f"DOA: {take('admi|^doa')}", f"DOD: {take('discharge|^dod') or who['dod']}"],
                       f"{husband}: {who['guardian']}" if who["guardian"] else ""]})
    out.append({"title": "DISCHARGE SUMMARY"})
    for key, title in (("chief", "ADMITTING UNIT CHIEF"), ("consultant", "ADMITTING CONSULTANT")):
        if who[key]:
            out.append({"line": [[f"{title}: {who[key]}", 1]]})
    out.extend({"line": [[_line(f), 0]]} for f in stay)
    section("ADMITTING DIAGNOSIS", ["admdx"], 1)
    section("FINAL DIAGNOSIS", ["diagnosis"], 1)
    section("Chief complaints", ["complaints"])
    section("OBSTETRIC HISTORY", ["obstetric"])
    section("MENSTRUAL HISTORY", ["menstrual"])
    section("PAST HISTORY", ["past"])
    section("FAMILY HISTORY", ["family"])
    section("ALLERGIES", ["allergy"], 1)
    exam = confirmed(facts, "exam")
    vital = [f for f in exam if re.search(r"^(pulse|pr|hr|bp|temp|temperature|rr|spo2|grbs)\b", norm(f["label"]))]
    general = [f for f in exam if f not in vital and re.search(r"^(general|ge|gc|)$|general", norm(f["label"]))]
    if exam:
        out.append({"line": [["ON EXAMINATION: ", 1], [" ".join(f["value"] for f in general), 0]]})
        if vital:
            out.append({"line": [["   ".join(_dated(f) for f in vital), 1]]})
        out.extend({"line": [[f"{f['label']}: ", 1], [(f"{f['date']}: " if f["date"] else "") + f["value"], 0]]}
                   for f in exam if f not in vital and f not in general)
    tests = confirmed(facts, "investigations")
    if tests:
        out += [{"line": [["INVESTIGATIONS:", 2]]}] + _results(tests)
    done = confirmed(facts, "procedures")
    if done:
        why = [f for f in done if "indication" in norm(f["label"])]
        out.append({"gap": 1})
        section("INDICATION", [], 1, [f["value"] for f in why])
        section("OPERATION DONE", [], 1, [(f"{f['date']}: " if f["date"] else "") + (
            f["value"] if re.search("^(operation|procedure|surgery)", norm(f["label"])) else _line(f)) for f in done if f not in why])
    under("TREATMENT", [_dated(f) for f in confirmed(facts, "treatment")])
    text = [x for x in course.split("\n") if x.strip()] or [_dated(f) for f in confirmed(facts, "course")]
    if text:
        out.append({"gap": 1})
        section("COURSE IN THE HOSPITAL", [], 0, text)
    out.append({"gap": 1})
    section("CONDITION AT DISCHARGE", ["condition"], 1)
    meds = [_line(f) for f in confirmed(facts, "dcmeds")] or ["Medicines: not documented in the case sheet"]
    under("ADVICE ON DISCHARGE", meds + ([_dated(f) for f in confirmed(facts, "advice")] or ["Advice: not documented in the case sheet"]))
    out.append({"gap": 1})
    if who["emergency"]:
        out.append({"line": [[f"IN CASE OF EMERGENCY CONTACT: {who['emergency']}", 1]]})
    section("FOLLOW UP", ["followup"], 1)
    out.append({"gap": 1})
    for key, title in (("pgs", "DUTY POST GRADUATES"), ("consultant", "SIGNATURE OF CONSULTANTS"), ("chief", "SIGNATURE OF UNIT CHIEF"),
                       ("explained_by", "SUMMARY EXPLAINED BY"), ("explained_to", "SUMMARY EXPLAINED TO")):
        if who[key] or key == "consultant":
            out.append({"line": [[f"{title}: {who[key]}", 1]]})
    return {"hospital": hospital, "blocks": out}


def fingerprint(summary):
    return hashlib.sha256(json.dumps(summary, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def accuracy(facts):
    """How the first reading did, counted from what the reviewer changed."""
    done = [f for f in facts if f["original"] is not None and f["state"] != "todo"]
    fixed = [f for f in done if f["state"] == "ok" and norm(f["value"]) != norm(f["original"])]
    return {"checked": len(done), "corrected": len(fixed), "removed": sum(f["state"] == "no" for f in done),
            "added": sum(f["second"] == "hand" for f in facts),
            "corrected_flagged": sum(f["second"] != "same" or not f["sure"] for f in fixed)}
