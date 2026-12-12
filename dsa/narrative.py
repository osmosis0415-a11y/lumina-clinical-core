"""Section-specific discharge-summary drafts built only from reconciled evidence.

Default rendering is deterministic and cites evidence IDs on every claim.
An optional local generator (for example a loopback Ollama model) may propose
prose; its output is treated as untrusted and must pass dsa.claim_verifier.
This module never adds diagnoses, advice, follow-up or treatment.
"""
from dataclasses import dataclass, asdict
import hashlib
import json

SECTIONS = (
    ("diagnosis", ("diagnosis.",)),
    ("presenting_history", ("history.",)),
    ("examination", ("exam.",)),
    ("investigations", ("lab.", "radiology.")),
    ("procedures", ("procedure.",)),
    ("hospital_course", ("course.", "progress.")),
    ("discharge_medications", ()),   # filled from medication events with action "discharge"
    ("follow_up", ("followup.",)),   # only clinician-documented instructions
)
KINDS = frozenset({"fact", "uncertain", "conflict", "missing"})
MAX_GENERATED_CLAIMS = 200
MAX_CLAIM_TEXT = 2000
NOT_DOCUMENTED = "[Not documented in verified evidence]"


@dataclass(frozen=True)
class Claim:
    section: str
    text: str
    evidence_ids: tuple
    kind: str = "fact"


def label(field):
    return field.split(".", 1)[-1].replace("_", " ").strip().capitalize()


def render_value(value):
    if isinstance(value, dict):
        return "; ".join(f"{k}: {render_value(value[k])}" for k in sorted(value) if value[k] not in (None, ""))
    if isinstance(value, list):
        return ", ".join(render_value(v) for v in value)
    return str(value)


def _render_variant(field, v):
    if v["assertion"] == "absent":
        return f"{label(field)}: absent ({render_value(v['value'])})"
    if v["assertion"] == "uncertain":
        return f"{label(field)}: uncertain as documented ({render_value(v['value'])})"
    return f"{label(field)}: {render_value(v['value'])}"


def _claims_for(section, obs):
    on = f" on {obs['clinical_date']}" if obs["clinical_date"] else ""
    if obs["status"] in {"CONFLICT", "MULTIPLE_VALUES"}:
        parts = " | ".join(_render_variant(obs["field"], v) + " [" + ", ".join(v["evidence_ids"]) + "]" for v in obs["values"])
        tag = "UNRESOLVED CONFLICT" if obs["status"] == "CONFLICT" else "MULTIPLE VALUES"
        return [Claim(section, f"{tag}{on} - {parts}. Clinician resolution required.", tuple(obs["evidence_ids"]), "conflict")]
    v = obs["values"][0]
    kind = "uncertain" if obs["status"] == "UNCERTAIN" else "fact"
    return [Claim(section, _render_variant(obs["field"], v) + on + ".", tuple(v["evidence_ids"]), kind)]


def _deterministic(section, prefixes, reconciled):
    claims = []
    if section == "discharge_medications":
        for drug, events in reconciled.get("medications", {}).items():
            for e in events:
                if e["action"] == "discharge":
                    detail = {k: v for k, v in e["detail"].items() if k != "action"}
                    text = drug.replace("_", " ") + (f" - {render_value(detail)}" if detail else "") + "."
                    claims.append(Claim(section, text, (e["evidence_id"],),
                                        "uncertain" if e["assertion"] == "uncertain" else "fact"))
        return claims
    for obs in reconciled["observations"]:
        if obs["field"].startswith(prefixes):
            claims.extend(_claims_for(section, obs))
    if section == "hospital_course":
        for drug, events in reconciled.get("medications", {}).items():
            for e in events:
                if e["action"] != "discharge":
                    detail = {k: v for k, v in e["detail"].items() if k != "action"} if isinstance(e["detail"], dict) else {}
                    on = f" on {e['clinical_date']}" if e["clinical_date"] else " (date not documented)"
                    text = f"{drug.replace('_', ' ')} {e['action'] or 'event (action not documented)'}{on}"
                    text += (f" - {render_value(detail)}" if detail else "") + "."
                    claims.append(Claim(section, text, (e["evidence_id"],),
                                        "uncertain" if e["assertion"] == "uncertain" else "fact"))
    return claims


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
            # Conflicts and missing placeholders are rendered by the engine only.
            raise ValueError("Generator may only produce fact or uncertain claims")
        out.append(Claim(section, p["text"].strip(), tuple(ids), kind))
    return out


def draft(reconciled, timeline=None, generator=None):
    """Return a DRAFT document. Conflicts are always rendered deterministically."""
    claims = []
    for section, prefixes in SECTIONS:
        base = _deterministic(section, prefixes, reconciled)
        conflicts = [c for c in base if c.kind == "conflict"]
        if generator is not None and base:
            items = [dict(asdict(c), evidence_ids=list(c.evidence_ids)) for c in base if c.kind != "conflict"]
            body = _from_generator(section, items, generator) if items else []
            section_claims = conflicts + body
        else:
            section_claims = base
        if not section_claims:
            section_claims = [Claim(section, NOT_DOCUMENTED, (), "missing")]
        claims.extend(section_claims)
    doc = {"encounter": reconciled["encounter"], "institution": reconciled.get("institution"),
           "evidence_hash": reconciled["evidence_hash"],
           "claims": [dict(asdict(c), evidence_ids=list(c.evidence_ids)) for c in claims],
           "timeline_flags": list(timeline["flags"]) if timeline else [],
           "generator": "local" if generator is not None else "deterministic",
           "status": "DRAFT_ONLY", "final_export_allowed": False}
    doc["document_hash"] = document_hash(doc)
    return doc


def document_hash(doc):
    body = {k: doc[k] for k in ("encounter", "institution", "evidence_hash", "claims")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()


def render_text(doc):
    """Plain-text preview for reviewers; evidence IDs stay visible."""
    lines, current = [], None
    for c in doc["claims"]:
        if c["section"] != current:
            current = c["section"]
            lines.append("\n" + current.replace("_", " ").upper())
        ref = f"  [{', '.join(c['evidence_ids'])}]" if c["evidence_ids"] else ""
        lines.append(f"- {c['text']}{ref}")
    lines.append("\nDRAFT ONLY - requires treating clinician verification before any use.")
    return "\n".join(lines).strip()
