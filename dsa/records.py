"""Server-side encounter record: the only path to drafting and approval.

Holds verified facts, a correction history and immutable document versions for
one encounter in one institution. Every call is authorized against the session
registry; reviewer identity comes from the session, never from the caller.
Returns copies so callers cannot alter stored state. In-memory for the prototype;
persistence, encryption at rest and backups belong to the deployment layer.
"""
import copy
from dataclasses import replace
from datetime import datetime, timezone

from dsa.access_control import EncounterRecord, require
from dsa.approval import approve as _approve
from dsa.clinical_engine import run
from dsa.evidence_ledger import Fact
from dsa.fact_intake import promote
from dsa.vision_adapter import ingest


def _now():
    return datetime.now(timezone.utc).isoformat()


class EncounterStore:
    def __init__(self, record, registry, audit):
        if not isinstance(record, EncounterRecord):
            raise ValueError("EncounterRecord required")
        self.record, self._registry, self._audit = record, registry, audit
        self._facts = {}           # active facts by id
        self._retired = {}         # superseded or retracted facts, kept for history
        self._history = []         # correction history
        self._versions = []        # immutable document versions
        self._approvals = []

    # -- evidence ---------------------------------------------------------
    def add_fact(self, principal, fact):
        require(principal, "verify_fact", self.record, self._registry)
        if not isinstance(fact, Fact):
            raise ValueError("Fact required")
        if fact.encounter != self.record.encounter:
            raise PermissionError("CROSS_PATIENT")
        if fact.institution not in ("", self.record.institution):
            raise PermissionError("CROSS_INSTITUTION")
        if fact.id in self._facts or fact.id in self._retired:
            raise ValueError("Fact id already used")
        # Reviewer identity and institution are taken from the authenticated session.
        stored = replace(fact, verified_by=principal.user_id, institution=self.record.institution)
        self._facts[stored.id] = stored
        self._log(principal, "add", stored.id, None, "")
        return copy.deepcopy(stored)

    def promote_candidate(self, principal, extraction, index, *, fact_id, field, value, clinical_date, assertion,
                          page, region=None, reviewer_read_source=False, known_identity=None):
        """The only supported path from an UNVERIFIED candidate to a verified fact.

        Reviewer, institution and encounter come from the session and this record, never
        from the caller. Candidates the intake adapter quarantines cannot be promoted.
        """
        require(principal, "verify_fact", self.record, self._registry)
        report = ingest(extraction, expected_encounter=self.record.encounter, known_identity=known_identity)
        if report["document_status"] != "ACCEPTED":
            raise PermissionError("QUARANTINED_SOURCE: " + ", ".join(report["document_reasons"])[:200])
        if index not in {e["index"] for e in report["accepted"]}:
            raise PermissionError("QUARANTINED_CANDIDATE")
        fact = promote(extraction, index, fact_id=fact_id, confirmed_encounter=self.record.encounter,
                       verified_by=principal.user_id, page=page, field=field, value=value,
                       clinical_date=clinical_date, assertion=assertion, institution=self.record.institution,
                       region=region, reviewer_read_source=reviewer_read_source)
        return self.add_fact(principal, fact)

    def correct_fact(self, principal, fact_id, new_fact, reason):
        require(principal, "verify_fact", self.record, self._registry)
        if fact_id not in self._facts:
            raise ValueError("Unknown active fact")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Correction reason required")
        stored = self.add_fact(principal, new_fact)
        self._history.pop()  # replace the generic add entry with a correction entry
        self._retired[fact_id] = self._facts.pop(fact_id)
        self._log(principal, "correct", stored.id, fact_id, reason)
        return stored

    def retract_fact(self, principal, fact_id, reason):
        require(principal, "verify_fact", self.record, self._registry)
        if fact_id not in self._facts or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Unknown fact or missing reason")
        self._retired[fact_id] = self._facts.pop(fact_id)
        self._log(principal, "retract", fact_id, None, reason)

    def facts(self, principal):
        require(principal, "view", self.record, self._registry)
        return [copy.deepcopy(f) for f in self._facts.values()]

    def history(self, principal):
        require(principal, "view", self.record, self._registry)
        return copy.deepcopy(self._history)

    # -- documents --------------------------------------------------------
    def draft(self, principal, department="general_medicine", generator=None):
        require(principal, "draft", self.record, self._registry)
        result = run(self.record.encounter, tuple(self._facts.values()), self.record.institution,
                     generator=generator, department=department)
        version = {"version": len(self._versions) + 1, "created_by": principal.user_id, "created_at": _now(),
                   "document": result["document"], "verification": result["verification"],
                   "preview": result["preview"]}
        self._versions.append(version)
        self._audit.append(principal.user_id, "draft", self.record.encounter, version=version["version"],
                           document_hash=result["document"]["document_hash"], department=department)
        return copy.deepcopy(version)

    def versions(self, principal):
        require(principal, "view", self.record, self._registry)
        return [{k: v[k] for k in ("version", "created_by", "created_at")} | {"document_hash": v["document"]["document_hash"]}
                for v in self._versions]

    def approve(self, principal, version, acknowledged=(), attest_reviewed_sources=False):
        """Approve one stored version. Only the latest version, checked against current facts."""
        require(principal, "approve", self.record, self._registry)
        if not self._versions or version != self._versions[-1]["version"]:
            raise ValueError("Only the latest drafted version can be approved")
        stored = self._versions[-1]["document"]
        approval = _approve(copy.deepcopy(stored), tuple(self._facts.values()), principal, self.record,
                            self._registry, self._audit, attest_reviewed_sources, acknowledged)
        approval["version"] = version
        self._approvals.append(approval)
        return copy.deepcopy(approval)

    def approvals(self, principal):
        require(principal, "view", self.record, self._registry)
        return copy.deepcopy(self._approvals)

    def _log(self, principal, action, fact_id, supersedes, reason):
        self._history.append({"seq": len(self._history), "at": _now(), "by": principal.user_id, "action": action,
                              "fact_id": fact_id, "supersedes": supersedes, "reason": reason})
        detail = {"fact_id": fact_id}
        if supersedes:
            detail["supersedes"] = supersedes
        # Free-text reasons may contain clinical content: they stay in the clinical
        # history, never in the audit log.
        self._audit.append(principal.user_id, "fact_" + action, self.record.encounter, **detail)
