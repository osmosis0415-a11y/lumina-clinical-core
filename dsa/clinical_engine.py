"""Backend pipeline: verified facts -> reconciliation -> timeline -> draft -> independent check.

Pure functions, no network, no file I/O. Output is always a draft that needs the
treating clinician's approval bound to document_hash; export stays disabled.
"""
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from dsa.narrative import draft, render_text
from dsa.claim_verifier import verify

ENGINE_VERSION = "claude-clinical-engine/0.3.0-synthetic"


def run(encounter, facts, institution=None, generator=None, entailment=None, department="general_medicine"):
    if not isinstance(encounter, str) or not encounter.strip():
        raise ValueError("Encounter required")
    facts = tuple(facts)
    reconciled = reconcile(encounter, facts, institution)
    timeline = build_timeline(reconciled)
    generator_error = None
    try:
        document = draft(reconciled, timeline, generator, department)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        if generator is None:
            raise
        # A failing local model never blocks drafting; fall back to deterministic text.
        generator_error = type(exc).__name__
        document = draft(reconciled, timeline, None, department)
    check = verify(document, facts, reconciled, entailment=entailment)
    return {"engine_version": ENGINE_VERSION, "reconciliation": reconciled, "timeline": timeline,
            "document": document, "verification": check, "generator_error": generator_error, "preview": render_text(document),
            "status": "DRAFT_ONLY", "final_export_allowed": False}
