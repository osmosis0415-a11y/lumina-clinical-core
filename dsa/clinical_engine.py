"""Backend pipeline: verified facts -> reconciliation -> timeline -> draft -> independent check.

Pure functions, no network, no file I/O. Output is always a draft that needs the
treating clinician's approval bound to document_hash; export stays disabled.
"""
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from dsa.narrative import draft, render_text
from dsa.claim_verifier import verify

ENGINE_VERSION = "claude-clinical-engine/0.1.0-synthetic"


def run(encounter, facts, institution=None, generator=None):
    if not isinstance(encounter, str) or not encounter.strip():
        raise ValueError("Encounter required")
    facts = tuple(facts)
    reconciled = reconcile(encounter, facts, institution)
    timeline = build_timeline(reconciled)
    document = draft(reconciled, timeline, generator)
    check = verify(document, facts, reconciled)
    return {"engine_version": ENGINE_VERSION, "reconciliation": reconciled, "timeline": timeline,
            "document": document, "verification": check, "preview": render_text(document),
            "status": "DRAFT_ONLY", "final_export_allowed": False}
