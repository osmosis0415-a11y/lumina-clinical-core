"""Untrusted AI draft envelope; never authorizes clinical approval."""
from contracts.ai_gateway_v1 import AIRequest, Scope, _id, _count

def validate_draft_result(request, result, *, authorized_scope, approved_model, sections):
    if type(request) is not AIRequest or type(authorized_scope) is not Scope or request.scope != authorized_scope:
        raise ValueError("Scope mismatch")
    _id(approved_model)
    keys = {"version","job_id","model","state","claims","tokens","export_allowed"}
    if not isinstance(result, dict) or set(result) != keys:
        raise ValueError("Invalid draft envelope")
    if type(result["version"]) is not int or result["version"] != 1 or result["job_id"] != request.job_id:
        raise ValueError("Job mismatch")
    if result["model"] != approved_model or result["export_allowed"] is not False:
        raise ValueError("Unapproved model or export")
    _count(result["tokens"], request.max_tokens)
    if result["state"] not in ("COMPLETED","ABSTAINED","FAILED"):
        raise ValueError("Invalid terminal state")
    claims = result["claims"]
    if result["state"] != "COMPLETED":
        if claims is not None:
            raise ValueError("Non-success cannot supply claims")
        return result
    if not isinstance(claims, dict) or not set(claims) <= set(sections) or len(claims) > 64:
        raise ValueError("Invalid sections")
    total = 0
    for items in claims.values():
        if not isinstance(items, list) or len(items) > 200:
            raise ValueError("Invalid claims")
        total += len(items)
        for c in items:
            if not isinstance(c, dict) or not {"text","evidence_ids"} <= set(c) or set(c) - {"text","evidence_ids","kind"}:
                raise ValueError("Invalid claim keys")
            if c.get("kind","fact") not in ("fact","uncertain"):
                raise ValueError("Invalid claim kind")
            if not isinstance(c["text"],str) or not c["text"].strip() or len(c["text"]) > 4000:
                raise ValueError("Invalid text")
            ids = c["evidence_ids"]
            if not isinstance(ids,list) or not 1 <= len(ids) <= 64:
                raise ValueError("Missing evidence references")
            for ident in ids:
                _id(ident)
            if len(set(ids)) != len(ids):
                raise ValueError("Duplicate evidence reference")
    if not 1 <= total <= 500:
        raise ValueError("Empty or oversized draft")
    return result
