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
            "explained_to": "Summary explained to",
            # for insurance and ABDM; printed only when filled in
            "mobile": "Mobile number",
            "dob": "Date of birth",
            "abha": "ABHA number",
            "abha_addr": "ABHA address",
            "doatime": "Time of admission",
            "dodtime": "Time of discharge",
            "mlc": "MLC number",
            "payer": "Insurer or TPA",
            "policy": "Policy number",
            "icd": "ICD-10 code",
            "regno": "Consultant’s registration number",
            "hfr": "Hospital’s facility ID (HFR)",
            "abha_name": "Name on the ABHA card", "abha_sex": "Sex on the ABHA card",
            "pmjay": "PM-JAY ID", "pmcase": "PM-JAY case ID", "package": "Package booked", "address": "Patient’s address", "qual": "Consultant’s qualification", "hosp": "Hospital address, district and scheme code"}
CLAIM = (("mobile", "MOBILE"), ("dob", "DATE OF BIRTH"), ("doatime", "TIME OF ADMISSION"), ("dodtime", "TIME OF DISCHARGE"), ("abha", "ABHA NUMBER"), ("abha_addr", "ABHA ADDRESS"), ("mlc", "MLC NO"),
         ("payer", "INSURER"), ("policy", "POLICY NO"), ("regno", "CONSULTANT REG NO"), ("qual", "CONSULTANT QUALIFICATION"), ("pmjay", "PM-JAY ID"), ("pmcase", "PM-JAY CASE ID"),
         ("package", "PACKAGE BOOKED"), ("address", "ADDRESS"), ("hosp", "HOSPITAL ADDRESS AND CODE"))
USUAL = ("dept", "chief", "consultant", "pgs", "emergency", "explained_by", "regno", "hfr", "qual", "hosp")      # carried over from the last case
# Blood results are set out as dated tables. A test whose name is not here is printed on its own line, never dropped.
# Each column is [heading, names, units]. A unit is [text, lowest, highest]: when the sheet gives bare numbers, a unit is
# added to the heading only if every number in the column fits that unit and no other. The gaps between ranges are
# deliberate: a number that could be read in two units gets none.
PANELS = [
    ["", [["Hb", ["hb", "hgb", "hemoglobin", "haemoglobin"], [["g/dL", 2, 25]]], ["RBC", ["rbc", "rbccount"], [["mil/cu.mm", .5, 10]]],
          ["PCV", ["pcv", "hct", "hematocrit", "haematocrit"], [["%", 6, 75]]],
          ["PLT", ["plt", "platelet", "platelets", "plateletcount"], [["lakh/mm\u00b3", .05, 6], ["T/mm\u00b3", 20, 2000], ["/mm\u00b3", 5000, 3000000]]],
          ["WBC", ["wbc", "tlc", "tc", "totalcount", "wbccount"], [["T/mm\u00b3", .1, 100], ["/mm\u00b3", 500, 500000]]],
          ["ESR", ["esr"], [["mm/hr", 0, 200]]]]],
    ["RFT", [["RBS", ["rbs", "grbs"], [["mg/dL", 40, 1500]]], ["UREA", ["urea", "bloodurea", "surea", "serumurea"], [["mg/dL", 5, 500]]],
             ["CREATININE", ["creatinine", "creat", "screatinine", "scr", "serumcreatinine", "screat"], [["mg/dL", .1, 25]]],
             ["URIC ACID", ["uricacid", "suricacid"], [["mg/dL", .5, 25]]], ["SODIUM", ["sodium", "na", "na+"], [["mEq/L", 95, 190]]],
             ["POTASSIUM", ["potassium", "k", "k+"], [["mEq/L", 1.5, 9.5]]], ["CHLORIDE", ["chloride", "cl", "cl-"], [["mEq/L", 60, 140]]]]],
    ["LFT", [["TP", ["tp", "totalprotein"], [["g/dL", 2, 12]]], ["ALB", ["alb", "albumin"], [["g/dL", .5, 7]]], ["GLB", ["glb", "globulin"], [["g/dL", .5, 9]]],
             ["A:G", ["a:g", "ag", "agratio"], []], ["TB", ["tb", "totalbilirubin", "tbil"], [["mg/dL", .05, 60]]],
             ["DB", ["db", "directbilirubin", "dbil"], [["mg/dL", .01, 50]]], ["SGOT", ["sgot", "ast"], [["U/L", 1, 20000]]],
             ["SGPT", ["sgpt", "alt"], [["U/L", 1, 20000]]], ["ALP", ["alp"], [["U/L", 5, 5000]]], ["GGT", ["ggt"], []]]],
    ["COAGULATION", [["BT", ["bt", "bleedingtime"], []], ["CT", ["ct", "clottingtime"], []], ["PT", ["pt", "prothrombintime"], [["sec", 8, 150]]], ["INR", ["inr", "ptinr"], []], ["APTT", ["aptt"], [["sec", 15, 200]]]]],
    ["SUGARS", [["FBS", ["fbs", "fastingbloodsugar"], [["mg/dL", 40, 1500]]], ["PPBS", ["ppbs"], [["mg/dL", 40, 1500]]], ["HbA1c", ["hba1c"], [["%", 3, 20]]]]],
    ["THYROID", [["T3", ["t3", "totalt3"], []], ["T4", ["t4", "totalt4"], []], ["FT3", ["ft3", "freet3"], []], ["FT4", ["ft4", "freet4"], []], ["TSH", ["tsh"], [["\u00b5IU/mL", .001, 500]]]]],
    ["OTHER BLOOD TESTS", [["CRP", ["crp"], []], ["PROCALCITONIN", ["procal", "procalcitonin", "pct", "sprocalcitonin"], []], ["CALCIUM", ["ca", "calcium", "scalcium", "ca++", "ca2+"], []],
                           ["PHOSPHORUS", ["ipo4", "po4", "phosphorus", "phosphate", "sphosphorus"], []], ["iPTH", ["ipth", "pth"], []], ["LDH", ["ldh", "sldh"], []],
                           ["FERRITIN", ["ferritin", "sferritin"], []], ["D-DIMER", ["ddimer", "d-dimer"], []],
                           ["AMYLASE", ["amylase", "serumamylase"], []], ["LIPASE", ["lipase", "serumlipase"], []], ["LACTATE", ["lactate", "serumlactate"], []], ["TROPONIN I", ["troponini", "tropi", "trop-i"], []],
                           ["MAGNESIUM", ["magnesium", "mg", "mg++"], []], ["IONISED CALCIUM", ["ionisedcalcium", "ionizedcalcium"], []]]],
    ["LIPID PROFILE", [["TOTAL CHOLESTEROL", ["totalcholesterol", "cholesterol"], []], ["TRIGLYCERIDES", ["triglycerides", "tg", "tgl"], []], ["HDL", ["hdl"], []], ["LDL", ["ldl"], []], ["VLDL", ["vldl"], []]]],
    ["ABG", [["pH", ["abgph"], []], ["pCO2", ["pco2", "paco2"], []], ["pO2", ["po2", "pao2"], []], ["HCO3", ["hco3", "hco3-"], []], ["BASE EXCESS", ["baseexcess"], []], ["SpO2", ["abgspo2"], []]]],
    ["SEROLOGY", [["HIV", ["hiv", "hiv1&2", "hiv12"], []], ["HBsAg", ["hbsag"], []], ["HCV", ["hcv", "antihcv"], []], ["VDRL", ["vdrl", "rpr"], []], ["DENGUE", ["dengue", "denguens1"], []]]],
    ["URINE ROUTINE", [["pH", ["urineph"], []], ["PROTEIN", ["urineprotein", "urineproteins", "urinealbumin"], []], ["GLUCOSE", ["urineglucose", "urinesugar"], []], ["KETONES", ["urineketones", "urineketone"], []],
                       ["PUS CELLS/WBC", ["urinewbc", "urinepuscells", "puscells"], []], ["RBC", ["urinerbc"], []], ["EPITHELIAL CELLS", ["urineepithelialcells", "urineepicells", "epithelialcells", "epicells"], []]]],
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


OWN = {"allergy", "dcmeds"}


def needs_own_check(fact):
    """True if a person must confirm this fact by itself.

    The rest are confirmed together, page by page beside the photo, and only when two independent readings agreed.
    Allergies and the medicines the patient takes home always get their own check.
    """
    return not fact["sure"] or fact["second"] != "same" or fact["section"] in OWN


def date_key(text):
    m = re.search(r"(\d{1,2})\D+(\d{1,2})(?:\D+(\d{2,4}))?", text or "")
    return (int(m[3] or 0) % 100, int(m[2]), int(m[1])) if m else (0, 0, 0)


BY_DATE = {"investigations", "procedures", "treatment", "course"}


def with_year(text, facts):
    """A sort key. A date written without its year takes the year of the nearest full date in the case."""
    year, month, day = date_key(text)
    if month and not year:
        full = [k for k in (date_key(f["date"]) for f in facts) if k[0]]
        near = min(((abs((y + step) * 12 + month - (y * 12 + m)), y + step) for y, m, _ in full for step in (-1, 0, 1)), default=(0, 0))
        year = near[1]
    return year, month, day


def confirmed(facts, section):
    """Confirmed facts, once each. Events are in date order, undated ones last. History and examination keep the order of the pages."""
    seen, out = set(), []
    for f in sorted((f for f in facts if f["state"] == "ok" and f["section"] == section),
                    key=lambda f: (not date_key(f["date"])[1], with_year(f["date"], facts)) if section in BY_DATE else 0):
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


def _test(label, value):
    """Where a result belongs in PANELS, and whether the sheet calls it a repeat."""
    again = re.match(r"(repeat|rpt)\b[\s:.-]*", label.strip(), re.I)
    key = re.sub(r"[^a-z0-9:+-]", "", (label.strip()[again.end():] if again else label).lower())
    if key == "ct" and not re.search(r"\d\s*(min|sec|m\b|s\b|'|\")", value.lower()):        # a CT scan, not a clotting time
        return None, False
    return next(((p, c) for p, (_, cols) in enumerate(PANELS) for c, (_, names, _u) in enumerate(cols) if key in names), None), bool(again)


BARE = re.compile(r"[<>]?\s*\d[\d,]*(\.\d+)?")


def _column(title, units, values):
    """Heading and cell texts for one test. Units move into the heading only when that is certain."""
    parts = [re.fullmatch(r"([<>]?\s*\d[\d,]*(?:\.\d+)?)\s*([^\d\s.,/x-].*|/[a-z].*)", v.strip()) for v in values]
    if all(parts) and len({p[2].lower() for p in parts}) == 1:             # the sheet wrote the same unit every time
        return f"{title}({parts[0][2]})", [p[1] for p in parts]
    if all(BARE.fullmatch(v.strip()) for v in values):
        found = [float(numbers(v)[0]) for v in values]
        fits = [u for u, low, high in units if all(low <= n <= high for n in found)]
        if len(fits) == 1:
            return f"{title}({fits[0]})", values
    return title, values


def _vital(f):
    """Adds the usual unit to a vital sign written as a bare number."""
    value, label = f["value"].strip(), norm(f["label"])
    unit = ""
    if re.fullmatch(r"\d{2,3}\s*/\s*\d{2,3}", value) and label.startswith("bp"):
        unit = " mmHg"
    elif re.fullmatch(r"\d{1,3}(\.\d+)?", value):
        n = float(value)
        if re.match(r"(pulse|pr|hr)\b", label) and 20 <= n <= 260:
            unit = " bpm"
        elif re.match(r"rr\b", label) and 4 <= n <= 90:
            unit = " cpm"
        elif label.startswith("spo2") and 30 <= n <= 100:
            unit = "%"
        elif re.match(r"temp", label) and (90 <= n <= 110 or 30 <= n <= 44):
            unit = " \u00b0F" if n >= 90 else " \u00b0C"
        elif label.startswith("grbs") and 40 <= n <= 1500:
            unit = " mg/dL"
    return f | {"value": value + unit}


def _day(f, again):
    """One row for one day however its date is written: 19/11/25, 19.11.2025. A repeat test gets its own row."""
    date, k = f["date"].strip(), date_key(f["date"])
    plain = re.fullmatch(r"\d{1,2}\D\d{1,2}(\D\d{2,4})?", date)
    date = re.sub(r"\D", "/", date) if plain else date
    return (k if plain else date, again), (f"{date} (repeat)" if date else "Repeat, no date") if again else date or "No date"


def _results(rows):
    """Blood group, then one dated table for each panel, then every other result on its own line."""
    out, rest, grids, names = [], [], {}, {}
    for f in rows:
        where, again = _test(f["label"], f["value"])
        if re.search(r"\bblood (group|grouping)\b", norm(f["label"])):
            out.append({"line": [[f"BLOOD GROUP: {f['value']}", 1]]})
        elif where:
            day, name = _day(f, again)
            names.setdefault(day, name)
            cell = grids.setdefault(where[0], {}).setdefault(day, {}).setdefault(where[1], [])
            if f["value"] not in cell:
                cell.append(f["value"])
        else:
            rest.append({"line": [[(f"{f['date']} " if f["date"] else "") + _line(f), 1]]})
    for p in sorted(grids):
        # the rows are already in date order; a repeat goes straight under its own day
        order = list(dict.fromkeys(d for k in grids[p] for d in ((k[0], False), (k[0], True)) if d in grids[p]))
        days, columns = {d: grids[p][d] for d in order}, []
        for c in sorted({c for row in days.values() for c in row}):
            title, _, units = PANELS[p][1][c]
            head, texts = _column(title, units, [v for row in days.values() for v in row.get(c, [])])
            left = iter(texts)
            columns.append([head] + [" / ".join(next(left) for _ in row.get(c, [])) for row in days.values()])
        if PANELS[p][0]:
            out += [{"gap": 1}, {"line": [[PANELS[p][0], 1]]}]
        out.append({"table": [list(r) for r in zip(["DATE", *(names[d] for d in days)], *columns)]})
    return out + ([{"gap": 1}] if grids else []) + rest


VITALS = ("temp|temperature", "pulse|pr|hr", "bp", "rr", "spo2", "grbs")
SYSTEMS = ("pallor|icterus|cyanosis|clubbing|lymph[a-z]*|(o)?edema|built|gcs", "breast|spine|thyroid", "cvs|heart", "rs|chest|lungs", "cns", "pa|per abdomen|abdomen|p a", "auscultation|fhr|fhs|ctg|admission ctg|nst", "ps|per speculum|p s",
           "pv|per vaginal|per vaginum|p v|pelvic", "pr|per rectal|p r", "le|local|l e|wound")


def _rank(groups):
    return lambda f: next((i for i, g in enumerate(groups) if re.match(rf"({g})\b", norm(f["label"]))), len(groups))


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
    extra = [f"{title}: {who[key]}" for key, title in CLAIM if who[key]]
    if extra:
        out.append({"line": [["   ".join(extra), 1]]})
    out.extend({"line": [[_line(f), 0]]} for f in stay)
    section("ADMITTING DIAGNOSIS", ["admdx"], 1)
    section("FINAL DIAGNOSIS", ["diagnosis"], 1)
    if who["icd"]:
        out.append({"line": [[f"ICD-10: {who['icd']}", 1]]})
    section("Chief complaints", ["complaints"])
    section("OBSTETRIC HISTORY", ["obstetric"])
    section("MENSTRUAL HISTORY", ["menstrual"])
    section("PAST HISTORY", ["past"])
    section("FAMILY HISTORY", ["family"])
    section("ALLERGIES", ["allergy"], 1)
    exam = confirmed(facts, "exam")
    vital = [f for f in exam if re.search(r"^(pulse|pr|hr|bp|temp|temperature|rr|spo2|grbs)\b", norm(f["label"]))]
    general = [f for f in exam if f not in vital and re.search(r"^(general|ge|gc|)$|general", norm(f["label"]))]
    vital, others = sorted(vital, key=_rank(VITALS)), sorted((f for f in exam if f not in vital and f not in general), key=_rank(SYSTEMS))
    if exam:
        out.append({"line": [["ON EXAMINATION: ", 1], [" ".join(f["value"] for f in general), 0]]})
        if vital:
            out.append({"line": [["   ".join(_dated(_vital(f)) for f in vital), 1]]})
        out.extend({"line": [[f"{f['label']}: ", 1], [(f"{f['date']}: " if f["date"] else "") + f["value"], 0]]}
                   for f in others)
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
    if who["pmjay"]:
        out.extend({"line": [[x, 1]]} for x in ("NAME AND SIGNATURE OF PMAM:", "NAME AND SIGNATURE OR THUMB IMPRESSION OF PATIENT OR ATTENDANT:"))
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
