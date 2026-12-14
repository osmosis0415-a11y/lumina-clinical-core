"""Evidence-grounded discharge-summary drafts.

Every claim cites evidence IDs. Default text is deterministic; an optional local
generator may rewrite prose but its output is untrusted and must pass
dsa.claim_verifier. Section profiles below are a provisional clinical-content
order, NOT an authorized hospital template: rendering to a department template
stays separate (render_text is a reviewer preview only).
Never adds diagnoses, findings, advice, follow-up or treatment.
"""
from dataclasses import dataclass, asdict
import hashlib
import json

from dsa.investigations import INVESTIGATION_NAMESPACES
from dsa.medication import discharge_list

PROFILE_VERSION = "provisional-0.2"
SECTION_PREFIXES = {
    "chief_complaints": ("complaint.",),
    "history_of_presenting_illness": ("hpi.", "history."),
    "past_history": ("past_history.", "surgical_history.", "family_history.", "personal_history.", "allergy."),
    "obstetric_history": ("obstetric.",),
    "examination": ("exam.",),
    "diagnoses": ("diagnosis.",),
    "investigations": INVESTIGATION_NAMESPACES,
    "procedures": ("procedure.", "operative."),
    "delivery_and_neonatal": ("delivery.", "neonate."),
    "hospital_course": ("progress.", "course.", "condition.", "transfer.", "referral."),
    "condition_at_discharge": ("discharge_condition.",),
    "discharge_medications": (),
    "discharge_advice": ("advice.",),
    "follow_up": ("followup.",),
}
_COMMON_HEAD = ["chief_complaints", "history_of_presenting_illness", "past_history"]
_COMMON_TAIL = ["condition_at_discharge", "discharge_medications", "discharge_advice", "follow_up"]
PROFILES = {
    "general_medicine": {
        "sections": _COMMON_HEAD + ["examination", "diagnoses", "investigations", "procedures", "hospital_course"] + _COMMON_TAIL,
        "essential": ["chief_complaints", "diagnoses", "hospital_course", "condition_at_discharge",
                      "discharge_medications", "discharge_advice", "follow_up"],
    },
    "obg": {
        "sections": _COMMON_HEAD + ["obstetric_history", "examination", "diagnoses", "investigations", "procedures",
                                    "delivery_and_neonatal", "hospital_course"] + _COMMON_TAIL,
        "essential": ["chief_complaints", "obstetric_history", "diagnoses", "hospital_course", "condition_at_discharge",
                      "discharge_medications", "discharge_advice", "follow_up"],
    },
}
KINDS = frozenset({"fact", "uncertain", "conflict", "missing"})
MAX_GENERATED_CLAIMS = 200
MAX_CLAIM_TEXT = 2000
RESULTS_PER_CLAIM = 10
NOT_DOCUMENTED = "[Not documented in verified evidence]"
MISSING_ESSENTIAL = "[Not documented in verified evidence - essential item, clinician review required]"
PLACEHOLDERS = frozenset({NOT_DOCUMENTED, MISSING_ESSENTIAL})


@dataclass(frozen=True)
class Claim:
    section: str
    text: str
    evidence_ids: tuple
    kind: str = "fact"


def label(field):
    return field.split(".")[-1].replace("_", " ").strip().capitalize()


def render_value(value):
    if isinstance(value, dict):
        return "; ".join(f"{k}: {render_value(value[k])}" for k in sorted(value) if value[k] not in (None, ""))
    if isinstance(value, list):
        return ", ".join(render_value(v) for v in value)
    return str(value)


def _sentence(section, field, value, assertion):
    """Deterministic, conservative wording. Text values are kept as written."""
    if field.startswith("transfer.") and isinstance(value, dict) and assertion == "present" and value.get("to"):
        return f"Transfer from {value.get('from') or 'location not documented'} to {value['to']}"
    text = value if isinstance(value, str) else None
    subject = text if text else f"{label(field)}: {render_value(value)}"
    if assertion == "absent":
        if section == "diagnoses":
            return f"{subject} - ruled out (documented)"
        return f"No {subject[0].lower() + subject[1:]}" if text else f"{label(field)}: absent ({render_value(value)})"
    if assertion == "uncertain":
        if section == "diagnoses":
            return f"Suspected {subject} (not confirmed)"
        return f"Possible {subject[0].lower() + subject[1:]} (uncertain as documented)" if text else \
            f"{label(field)}: uncertain as documented ({render_value(value)})"
    return subject[0].upper() + subject[1:] if text else subject


def _on(day):
    return f" ({day})" if day else ""


def _conflict_claim(section, obs):
    parts = " | ".join(f"{_sentence(section, obs['field'], v['value'], v['assertion'])} [" + ", ".join(v["evidence_ids"]) + "]"
                       for v in obs["values"])
    tag = "UNRESOLVED CONFLICT" if obs["status"] == "CONFLICT" else "MULTIPLE VALUES"
    return Claim(section, f"{tag}{_on(obs['clinical_date'])} - {label(obs['field'])}: {parts}. Clinician resolution required.",
                 tuple(obs["evidence_ids"]), "conflict")


def _obs_claims(section, obs):
    if obs["status"] in {"CONFLICT", "MULTIPLE_VALUES"}:
        return [_conflict_claim(section, obs)]
    v = obs["values"][0]
    kind = "uncertain" if obs["status"] == "UNCERTAIN" else "fact"
    return [Claim(section, _sentence(section, obs["field"], v["value"], v["assertion"]) + _on(obs["clinical_date"]) + ".",
                  tuple(v["evidence_ids"]), kind)]


def _result_text(r):
    parts = [str(r["value"])]
    if r.get("unit"):
        parts.append(str(r["unit"]))
    text = " ".join(parts)
    if r.get("flag_as_written"):
        text += f" [{r['flag_as_written']}]"
    if r.get("reference_range"):
        text += f" (ref {r['reference_range']})"
    if r["assertion"] == "absent":
        text = f"negative/absent as documented: {text}"
    elif r["assertion"] == "uncertain":
        text = f"uncertain as documented: {text}"
    return text


def _investigation_claims(grid):
    claims = []
    for row in grid["rows"]:
        name = row["analyte"].replace("_", " ").capitalize()
        ok_parts, ok_ids_by_part, kind = [], [], "fact"
        for d, cell in row["cells"].items():
            if cell["status"] == "CONFLICT":
                vals = " | ".join(f"{_result_text(r)} [{r['evidence_id']}]" for r in cell["results"])
                claims.append(Claim("investigations", f"UNRESOLVED CONFLICT ({d}) - {name}: {vals}. Clinician resolution required.",
                                    tuple(sorted(r["evidence_id"] for r in cell["results"])), "conflict"))
                continue
            r = cell["results"][0]
            ok_parts.append(f"{_result_text(r)} ({d})")
            ok_ids_by_part.append(tuple(x["evidence_id"] for x in cell["results"]))
            if any(x["assertion"] == "uncertain" for x in cell["results"]):
                kind = "uncertain"
        for r in row["undated"]:
            ok_parts.append(f"{_result_text(r)} (date not documented)")
            ok_ids_by_part.append((r["evidence_id"],))
            if r["assertion"] == "uncertain":
                kind = "uncertain"
        # Long stays: split a row into chunks so each claim stays short and individually checkable.
        for start in range(0, len(ok_parts), RESULTS_PER_CLAIM):
            part_ids = sorted(ok_ids_by_part[start:start + RESULTS_PER_CLAIM])
            flat = sorted(i for ids in part_ids for i in ids)
            claims.append(Claim("investigations", f"{name}: " + "; ".join(ok_parts[start:start + RESULTS_PER_CLAIM]) + ".",
                                tuple(flat), kind))
    return claims


def _med_text(e):
    parts = [str(e["name"])]
    for c in ("strength", "dose", "unit", "route", "frequency", "duration"):
        if e.get(c) not in (None, ""):
            parts.append(str(e[c]))
    if e.get("prn"):
        parts.append("PRN")
    if e.get("stat"):
        parts.append("STAT")
    return " ".join(parts)


def _discharge_claims(reconciled):
    claims = []
    for e in discharge_list(reconciled.get("medications", {})):
        if e["assertion"] == "absent":
            claims.append(Claim("discharge_medications", f"No {e['name']} at discharge (documented).", (e["evidence_id"],), "fact"))
        else:
            kind = "uncertain" if e["assertion"] == "uncertain" else "fact"
            text = _med_text(e) + (" (uncertain as documented)" if kind == "uncertain" else "") + "."
            claims.append(Claim("discharge_medications", text, (e["evidence_id"],), kind))
    return claims


def _course_claims(reconciled, timeline):
    """Day-by-day course from documented events only; same-day order is not implied."""
    claims = []
    prefixes = SECTION_PREFIXES["hospital_course"]
    for obs in reconciled["observations"]:
        if obs["field"].startswith(prefixes):
            claims.extend(_obs_claims("hospital_course", obs))
    for drug, med in reconciled.get("medications", {}).items():
        for e in med["inpatient_events"]:
            status = str(e["status_as_written"]).replace("_", " ") if e["status_as_written"] else "status not documented"
            neg = "not " if e["assertion"] == "absent" else ""
            unc = " (uncertain as documented)" if e["assertion"] == "uncertain" else ""
            date = f" ({e['clinical_date']})" if e["clinical_date"] else " (date not documented)"
            claims.append(Claim("hospital_course", f"{_med_text(e)}: {neg}{status}{unc}{date}.", (e["evidence_id"],),
                                "uncertain" if unc else "fact"))
    order = {}
    for i, day in enumerate(timeline["dated"] if timeline else []):
        for item in day["items"]:
            for eid in item["evidence_ids"]:
                order.setdefault(eid, i)
    return sorted(claims, key=lambda c: (min((order.get(i, 10**6) for i in c.evidence_ids), default=10**6), c.text))


def _deterministic(section, reconciled, timeline):
    if section == "discharge_medications":
        return _discharge_claims(reconciled)
    if section == "investigations":
        claims = _investigation_claims(reconciled.get("investigations", {"rows": []}))
        # The date/unit grid and observation reconciliation group differently.
        # Surface remaining conflicts without assigning dates or choosing values.
        surfaced = {frozenset(c.evidence_ids) for c in claims if c.kind == "conflict"}
        for obs in reconciled["observations"]:
            if (obs["field"].startswith(INVESTIGATION_NAMESPACES) and obs["status"] in ("CONFLICT", "MULTIPLE_VALUES")
                    and frozenset(obs["evidence_ids"]) not in surfaced):
                claims.append(_conflict_claim(section, obs))
        return claims
    if section == "hospital_course":
        return _course_claims(reconciled, timeline)
    out = []
    date_conflicts = {}
    for kind, ref in (timeline["flags"] if timeline else []):
        if kind == "EVENT_DATE_CONFLICT":
            field, dates = ref.split("@", 1)
            date_conflicts[field] = dates.replace("|", " and ")
    for obs in reconciled["observations"]:
        if obs["field"].startswith(SECTION_PREFIXES[section]):
            for c in _obs_claims(section, obs):
                if obs["field"] in date_conflicts and c.kind != "conflict":
                    note = f" [DATE CONFLICT: documented on {date_conflicts[obs['field']]} - clinician review required]"
                    c = Claim(c.section, c.text + note, c.evidence_ids, c.kind)
                out.append(c)
    return out


def _from_generator(section, items, generator):
    proposed = generator(section, items)
    if not isinstance(proposed, list) or len(proposed) > MAX_GENERATED_CLAIMS:
        raise ValueError("Generator returned invalid claim list")
    out = []
    for p in proposed:
        if not isinstance(p, dict) or not isinstance(p.get("text"), str) or len(p["text"]) > MAX_CLAIM_TEXT:
            raise ValueError("Invalid generated claim")
        ids = p.get("evidence_ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError("Generated claim must list evidence IDs")
        kind = p.get("kind", "fact")
        if kind not in {"fact", "uncertain"}:
            raise ValueError("Generator may only produce fact or uncertain claims")
        out.append(Claim(section, p["text"].strip(), tuple(ids), kind))
    return out


def draft(reconciled, timeline=None, generator=None, department="general_medicine"):
    """Return a DRAFT document. Conflicts and placeholders are always deterministic."""
    if department not in PROFILES:
        raise ValueError("Unsupported department profile")
    profile = PROFILES[department]
    claims, missing = [], []
    for section in profile["sections"]:
        base = _deterministic(section, reconciled, timeline)
        conflicts = [c for c in base if c.kind == "conflict"]
        items = [dict(asdict(c), evidence_ids=list(c.evidence_ids)) for c in base if c.kind != "conflict"]
        if generator is not None and items:
            section_claims = conflicts + _from_generator(section, items, generator)
        else:
            section_claims = base
        if not section_claims:
            essential = section in profile["essential"]
            if essential:
                missing.append(section)
            section_claims = [Claim(section, MISSING_ESSENTIAL if essential else NOT_DOCUMENTED, (), "missing")]
        claims.extend(section_claims)
    doc = {"encounter": reconciled["encounter"], "institution": reconciled.get("institution"),
           "department": department, "profile_version": PROFILE_VERSION,
           "evidence_hash": reconciled["evidence_hash"],
           "claims": [dict(asdict(c), evidence_ids=list(c.evidence_ids)) for c in claims],
           "missing_essential": missing,
           "timeline_flags": list(timeline["flags"]) if timeline else [],
           "clinician_checklist": sorted({f"{k}:{r}" for k, r in reconciled.get("medication_flags", []) +
                                          reconciled.get("investigation_flags", [])}),
           "generator": "local" if generator is not None else "deterministic",
           "status": "DRAFT_ONLY", "final_export_allowed": False}
    doc["document_hash"] = document_hash(doc)
    return doc


def document_hash(doc):
    body = {k: doc.get(k) for k in ("encounter", "institution", "department", "profile_version", "evidence_hash",
                                    "claims", "missing_essential", "clinician_checklist")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()


def render_text(doc):
    """Plain-text preview for reviewers; evidence IDs stay visible. Not a hospital template."""
    lines, current = [], None
    for c in doc["claims"]:
        if c["section"] != current:
            current = c["section"]
            lines.append("\n" + current.replace("_", " ").upper())
        ref = f"  [{', '.join(c['evidence_ids'])}]" if c["evidence_ids"] else ""
        lines.append(f"- {c['text']}{ref}")
    if doc.get("clinician_checklist"):
        lines.append("\nCLINICIAN CHECKLIST")
        lines.extend(f"- {item}" for item in doc["clinician_checklist"])
    lines.append("\nDRAFT ONLY - requires treating clinician verification before any use.")
    return "\n".join(lines).strip()
