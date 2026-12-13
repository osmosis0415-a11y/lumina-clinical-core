"""B02 draft: provider-neutral synthetic-only AI boundary. No network or billing."""
import re
from dataclasses import dataclass
from contracts.evidence_v2 import validate_evidence

def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        raise ValueError("Invalid opaque identifier")
    return value

def _count(value, maximum=10**12):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid bounded integer")
    return value

@dataclass(frozen=True)
class Scope:
    institution: str
    encounter: str
    def __post_init__(self):
        _id(self.institution)
        _id(self.encounter)

@dataclass(frozen=True)
class AIRequest:
    scope: Scope
    job_id: str
    source_sha256: str
    pages: int
    max_tokens: int
    idempotency_key: str
    def __post_init__(self):
        if type(self.scope) is not Scope:
            raise ValueError("Invalid scope")
        _id(self.job_id)
        _id(self.idempotency_key)
        if not isinstance(self.source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", self.source_sha256):
            raise ValueError("Invalid source digest")
        if not _count(self.pages, 100) or not _count(self.max_tokens, 100000):
            raise ValueError("Empty request")

@dataclass(frozen=True)
class BasicPolicy:
    page_limit: int = 0
    token_limit: int = 0
    budget_microunits: int = 0
    def __post_init__(self):
        for value in (self.page_limit, self.token_limit, self.budget_microunits):
            _count(value)
    def permits(self, request, reserved_cost):
        _count(reserved_cost)
        return (self.budget_microunits > 0 and request.pages <= self.page_limit
                and request.max_tokens <= self.token_limit
                and reserved_cost <= self.budget_microunits)

def validate_result(request, result, *, authorized_scope, approved_model):
    """Trusted caller supplies scope and model; result cannot authorize export."""
    if request.scope != authorized_scope:
        raise ValueError("Scope mismatch")
    if not isinstance(result, dict) or set(result) != {"version", "job_id", "model", "state", "evidence", "tokens", "export_allowed"}:
        raise ValueError("Invalid result envelope")
    if type(result["version"]) is not int or result["version"] != 1 or result["job_id"] != request.job_id:
        raise ValueError("Job mismatch")
    _id(approved_model)
    if result["model"] != approved_model or result["export_allowed"] is not False:
        raise ValueError("Unapproved model or export")
    _count(result["tokens"], request.max_tokens)
    if result["state"] not in ("COMPLETED", "ABSTAINED", "FAILED"):
        raise ValueError("Invalid terminal state")
    if result["state"] != "COMPLETED":
        if result["evidence"] is not None:
            raise ValueError("Non-success cannot supply evidence")
        return result
    evidence = validate_evidence(result["evidence"])
    extracted = evidence["extraction"]
    if extracted["source_sha256"] != request.source_sha256 or extracted["encounter_id"] != request.scope.encounter:
        raise ValueError("Evidence mismatch")
    if not extracted["candidates"] or any(not group or any(a["page"] > request.pages for a in group) for group in evidence["anchors"]):
        raise ValueError("Missing or out-of-range anchors")
    return result
