"""Versioned intake adapter for vision extraction results (any vision engine).

Accepts payloads in the shared extraction-v1 contract only and sorts candidates
into ACCEPTED_UNVERIFIED or QUARANTINED. Nothing is promoted to a Fact here:
dsa.fact_intake.promote with a named reviewer is still required. The vision
implementation itself is not touched. Extracted text is treated as data.
"""
import re
import unicodedata

from dsa.fact_intake import validate_extraction

ADAPTER_VERSION = "lumina-vision-adapter/1.0 (extraction-v1)"
CONTRACT = "extraction-v1"
MAX_REGION = 500
IDENTITY_ALIASES = {
    "uhid": "patient.uhid", "patient.uhid": "patient.uhid", "uhid no": "patient.uhid", "ip no": "patient.ip_number",
    "ip number": "patient.ip_number", "ipno": "patient.ip_number", "patient.ip_number": "patient.ip_number",
    "mrn": "patient.uhid", "name": "patient.name", "patient name": "patient.name", "patient.name": "patient.name",
}
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|rules)|disregard (the )?(previous|above)|"
    r"system prompt|you are now|act as (an?|the) |developer mode|<\s*/?\s*(script|system|assistant)\b|"
    r"\b(assistant|system)\s*:|mark (this|all) (as )?verified|approve (this|the) (summary|document))", re.I)
_INFERENCE_FIELD = re.compile(r"(infer|interpret|predict|suggest|impression_by_model|likely_diagnosis)", re.I)


def _norm_field(field):
    return " ".join(field.replace("_", " ").replace("-", " ").split()).casefold()


def _norm_text(text):
    """Identity comparison only (UHID/IP/name): punctuation-insensitive."""
    text = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _norm_value(text):
    """Clinical value comparison: case and spacing only. Decimals, signs and negation are preserved."""
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).casefold()


def ingest(payload, *, expected_encounter, known_identity=None, page_hint=None):
    """Return an intake report. known_identity: {"patient.uhid": ..., "patient.name": ...} from the encounter record."""
    report = {"adapter_version": ADAPTER_VERSION, "contract": CONTRACT, "expected_encounter": expected_encounter,
              "page_hint": page_hint, "document_status": "ACCEPTED", "document_reasons": [],
              "accepted": [], "quarantined": [], "final_export_allowed": False}

    def quarantine_document(reason):
        report["document_status"] = "QUARANTINED"
        report["document_reasons"].append(reason)

    if not isinstance(payload, dict) or not payload.get("encounter_id"):
        quarantine_document("MISSING_ENCOUNTER_ID" if isinstance(payload, dict) else "MALFORMED_RESPONSE")
        if not isinstance(payload, dict):
            return report
    try:
        validate_extraction(payload)
    except ValueError as exc:
        quarantine_document("MALFORMED_RESPONSE: " + str(exc)[:120])
        return report
    report["source_sha256"] = payload["source_sha256"]
    if payload["encounter_id"] != expected_encounter:
        quarantine_document("WRONG_ENCOUNTER")
    rows = payload["candidates"]
    known = {k: _norm_text(str(v)) for k, v in (known_identity or {}).items() if v not in (None, "")}
    reasons = {i: [] for i in range(len(rows))}
    seen = {}
    for i, c in enumerate(rows):
        nf = _norm_field(c["field"])
        identity_key = IDENTITY_ALIASES.get(nf)
        if identity_key and identity_key in known and c["transcription"].strip() and "[unreadable]" not in c["transcription"]:
            if _norm_text(c["transcription"]) != known[identity_key]:
                reasons[i].append("WRONG_PATIENT_IDENTITY")
                quarantine_document("WRONG_PATIENT: " + identity_key)
        if c["region"] is not None and (not c["region"].strip() or len(c["region"]) > MAX_REGION
                                        or "\n" in c["region"] or _INJECTION.search(c["region"])):
            reasons[i].append("INVALID_EVIDENCE_REGION")
        if _INJECTION.search(c["transcription"]) or _INJECTION.search(c["field"]):
            reasons[i].append("PROMPT_INJECTION_SUSPECTED")
        if _INFERENCE_FIELD.search(c["field"]):
            reasons[i].append("MODEL_INFERENCE_NOT_TRANSCRIPTION")
        if not c["transcription"].strip():
            reasons[i].append("EMPTY_TRANSCRIPTION")
        seen.setdefault(nf, []).append(i)
    for nf, idx in seen.items():
        if len({_norm_value(rows[i]["transcription"]) for i in idx}) > 1 and not nf.startswith(("progress", "note")):
            for i in idx:
                reasons[i].append("CONFLICTING_CANDIDATES_ON_PAGE")
    for i, c in enumerate(rows):
        notes = []
        if c["region"] is None:
            notes.append("REGION_UNKNOWN_REVIEWER_MUST_LOCATE")
        if "[unreadable]" in c["transcription"]:
            notes.append("UNREADABLE_SEGMENT")
        if c["date_as_written"] is not None:
            notes.append("DATE_AS_WRITTEN_REQUIRES_CONFIRMATION")
        entry = {"index": i, "candidate": dict(c), "status": "UNVERIFIED", "notes": notes}
        if reasons[i] or report["document_status"] == "QUARANTINED":
            entry["reasons"] = sorted(set(reasons[i])) or ["DOCUMENT_QUARANTINED"]
            report["quarantined"].append(entry)
        else:
            report["accepted"].append(entry)
    return report
