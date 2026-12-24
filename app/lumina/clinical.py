"""Clinical rules: what needs checking, when a summary is blocked, and how it is put together.

The summary is assembled by this code from facts a person confirmed. AI never writes into it,
except the optional hospital-course paragraph, which a person must accept and whose numbers are checked.
"""
import hashlib
import json
import re

SECTIONS = {
    "stay": "Admission details", "allergy": "Allergies", "diagnosis": "Diagnosis",
    "complaints": "Presenting complaints and history", "past": "Past, personal and family history",
    "exam": "Examination", "investigations": "Investigations", "procedures": "Procedures and operations",
    "treatment": "Treatment given", "course": "Course in hospital", "condition": "Condition at discharge",
    "dcmeds": "Discharge medicines", "advice": "Discharge advice", "followup": "Follow-up",
}
CRITICAL = {"allergy", "diagnosis", "investigations", "treatment", "dcmeds", "procedures"}
ESSENTIAL = ("allergy", "diagnosis", "condition", "dcmeds", "advice", "followup")
IDENTITY = {"name": "Patient name", "ipno": "IP number", "dept": "Department", "consultant": "Consultant"}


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


def needs_own_check(fact):
    """True if the fact may not be confirmed as part of a group."""
    return (not fact["sure"] or fact["second"] != "same" or fact["section"] in CRITICAL
            or bool(re.search(r"\d", fact["value"])))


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
        if f["state"] == "ok" and f["section"] in ("stay", "investigations", "allergy"):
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


def _line(f):
    value, label = f["value"].strip(), f["label"].strip()
    plain = f["section"] in ("dcmeds", "treatment", "advice", "followup", "diagnosis")
    return value if plain or not label or norm(label) in norm(value) else f"{label}: {value}"


def build(identity, facts, course, hospital):
    head = [[title, identity.get(k, "")] for k, title in IDENTITY.items()]
    head += [[f["label"] or "Detail", f["value"]] for f in confirmed(facts, "stay")]
    sections = []
    for key, title in list(SECTIONS.items())[1:]:
        rows = confirmed(facts, key)
        if key == "investigations":
            if rows:
                sections.append({"title": title, "table": [["Test", "Result", "Date"]] + [
                    [f["label"] or "Test", f["value"], f["date"] or "Not written"] for f in rows]})
        elif key == "course" and course.strip():
            sections.append({"title": title, "lines": [x for x in course.split("\n") if x.strip()]})
        elif rows:
            numbered = key in ("dcmeds", "treatment")
            sections.append({"title": title, "lines": [
                (f"{i}. " if numbered else "") + (f"{f['date']}: " if f["date"] and key != "dcmeds" else "") + _line(f)
                for i, f in enumerate(rows, 1)]})
        elif key in ESSENTIAL:
            sections.append({"title": title, "lines": ["Not documented in the case sheet"]})
    return {"hospital": hospital, "head": head, "sections": sections}


def fingerprint(summary):
    return hashlib.sha256(json.dumps(summary, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def accuracy(facts):
    """How the first reading did, counted from what the reviewer changed."""
    done = [f for f in facts if f["original"] is not None and f["state"] != "todo"]
    fixed = [f for f in done if f["state"] == "ok" and norm(f["value"]) != norm(f["original"])]
    return {"checked": len(done), "corrected": len(fixed), "removed": sum(f["state"] == "no" for f in done),
            "added": sum(f["second"] == "hand" for f in facts),
            "corrected_flagged": sum(f["second"] != "same" or not f["sure"] for f in fixed)}
