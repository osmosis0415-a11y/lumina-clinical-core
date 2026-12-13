"""Clinician approval bound to one exact document version.

The verification result is always recomputed here from the original facts; a
caller-supplied verification result is never trusted. Approval records the
treating clinician's sign-off on a draft. In the BUILD stage it still does not
enable export; clinical release remains blocked.
"""
from datetime import datetime, timezone
from dsa.access_control import require
from dsa.claim_verifier import verify
from dsa.narrative import document_hash
from dsa.readiness import assess


def approve(document, facts, principal, record, registry, audit, attest_reviewed_sources=False, acknowledged=()):
    require(principal, "approve", record, registry)
    if not isinstance(document, dict) or record.encounter != document.get("encounter"):
        raise PermissionError("WRONG_ENCOUNTER")
    if document.get("institution") not in (None, record.institution):
        raise PermissionError("WRONG_INSTITUTION")
    if attest_reviewed_sources is not True:
        raise ValueError("Clinician must attest to reviewing the source evidence")
    check = verify(document, facts)  # recomputed; nothing from the caller is trusted
    current = document_hash(document)

    def refuse(reason, message):
        audit.append(principal.user_id, "approval_refused", record.encounter, reason=reason, document_hash=current)
        raise ValueError(message)

    if check["critical_count"] != 0:
        refuse("critical_issues", "Critical verification issues must be fixed first")
    if check["unresolved_conflicts"] != 0:
        refuse("unresolved_conflicts", "Resolve conflicts in the evidence and redraft before approval")
    # Direct approval and encounter-store approval enforce the same safety policy.
    ready = assess(record.encounter, record.institution, facts, document)
    if ready["missing_essential"]:
        refuse("missing_essential", "Essential documentation must be completed before approval")
    if ready["conflicts"]:
        refuse("unresolved_review_conflicts", "Resolve conflicts before approval")
    missing_ack = sorted(set(check["major_issue_keys"]) - set(acknowledged))
    if missing_ack:
        refuse("unacknowledged_major_issues", "Acknowledge each major issue: " + ", ".join(missing_ack[:10]))
    entry = audit.append(principal.user_id, "approved", record.encounter,
                         document_hash=current, evidence_hash=check["evidence_hash"])
    return {"encounter": record.encounter, "document_hash": current, "evidence_hash": check["evidence_hash"],
            "approved_by": principal.user_id, "institution": record.institution,
            "acknowledged_major_issues": sorted(check["major_issue_keys"]),
            "approved_at": datetime.now(timezone.utc).isoformat(), "audit_hash": entry["hash"],
            "status": "CLINICIAN_APPROVED_DRAFT", "final_export_allowed": False,
            "export_blocked_reason": "BUILD stage: clinical release gates not passed"}
