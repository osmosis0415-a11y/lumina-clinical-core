"""Clinician approval bound to one exact document version.

Approval records the treating clinician's sign-off on a draft. In the BUILD
stage it still does not enable export; clinical release remains blocked.
"""
from datetime import datetime, timezone
from dsa.access_control import require
from dsa.narrative import document_hash


def approve(document, verification, principal, record, registry, audit, attest_reviewed_sources=False):
    require(principal, "approve", record, registry)
    if record.encounter != document.get("encounter"):
        raise PermissionError("WRONG_ENCOUNTER")
    if attest_reviewed_sources is not True:
        raise ValueError("Clinician must attest to reviewing the source evidence")
    current = document_hash(document)
    if current != document.get("document_hash") or current != verification.get("document_hash"):
        audit.append(principal.user_id, "approval_refused", record.encounter, reason="hash_mismatch")
        raise ValueError("Document changed since verification")
    if not verification.get("ready_for_clinician_review") or verification.get("critical_count", 1) != 0:
        audit.append(principal.user_id, "approval_refused", record.encounter, reason="critical_issues", document_hash=current)
        raise ValueError("Critical verification issues must be fixed first")
    if verification.get("unresolved_conflicts", 1) != 0:
        audit.append(principal.user_id, "approval_refused", record.encounter, reason="unresolved_conflicts", document_hash=current)
        raise ValueError("Resolve conflicts in the evidence and redraft before approval")
    entry = audit.append(principal.user_id, "approved", record.encounter,
                         document_hash=current, evidence_hash=document["evidence_hash"])
    return {"encounter": record.encounter, "document_hash": current, "evidence_hash": document["evidence_hash"],
            "approved_by": principal.user_id, "institution": principal.institution,
            "approved_at": datetime.now(timezone.utc).isoformat(), "audit_hash": entry["hash"],
            "status": "CLINICIAN_APPROVED_DRAFT", "final_export_allowed": False,
            "export_blocked_reason": "BUILD stage: clinical release gates not passed"}
