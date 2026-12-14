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
from dsa.clinical_review import review
from dsa.readiness import assess, conflict_groups
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from contracts.ai_gateway_v1 import _id as _opaque_id
from dsa.evidence_ledger import Fact
from dsa.fact_intake import promote
from dsa.vision_adapter import ingest
from dsa.source_review import review_source as _review_source
from dsa.florence_clinical import OCR_FIELD
from dsa.numeric_integrity import verify_readback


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
        _opaque_id(fact.id)   # ids travel through AI contracts (draft-result-v1): opaque syntax only
        if fact.id in self._facts or fact.id in self._retired:
            raise ValueError("Fact id already used")
        # Reviewer identity and institution are taken from the authenticated session.
        stored = replace(copy.deepcopy(fact), verified_by=principal.user_id, institution=self.record.institution)
        self._facts[stored.id] = stored
        self._log(principal, "add", stored.id, None, "")
        return copy.deepcopy(stored)

    def promote_candidate(self, principal, extraction, index, *, fact_id, field, value, clinical_date, assertion,
                          page, region=None, reviewer_read_source=False, known_identity=None, anchors=()):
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
        if extraction["candidates"][index]["field"] == OCR_FIELD:
            raise PermissionError("PREPARED_SOURCE_OCR_REVIEW_REQUIRED")
        fact = promote(extraction, index, fact_id=fact_id, confirmed_encounter=self.record.encounter,
                       verified_by=principal.user_id, page=page, field=field, value=value,
                       clinical_date=clinical_date, assertion=assertion, institution=self.record.institution,
                       region=region, reviewer_read_source=reviewer_read_source, anchors=anchors)
        return self.add_fact(principal, fact)

    def promote_candidate_evidence(self, principal, evidence, index, *, page_count, fact_id, field, value,
                                   clinical_date, assertion, page=None, region=None, reviewer_read_source=False,
                                   known_identity=None):
        """Promote from a proposed evidence-v2 envelope (B02 preparation; contract owned by GPT).

        Validation uses the shared contracts.evidence_v2 module; if it is not installed this
        fails closed. page_count must come from the server's own record of the stored source
        (never from the model or the client); anchors outside it are refused.
        """
        try:
            from contracts.evidence_v2 import validate_evidence
        except ImportError as exc:
            raise RuntimeError("evidence-v2 contract module unavailable; B02 not adopted") from exc
        require(principal, "verify_fact", self.record, self._registry)
        validate_evidence(evidence)
        if type(page_count) is not int or page_count < 1:
            raise ValueError("Server-side page count required")
        if type(index) is not int or not 0 <= index < len(evidence["anchors"]):
            raise ValueError("Candidate index out of range")
        anchors = evidence["anchors"][index]
        if any(a["page"] > page_count for a in anchors):
            raise PermissionError("ANCHOR_OUTSIDE_SOURCE_PAGES")
        if anchors:
            pages = sorted({a["page"] for a in anchors})
            page = pages[0] if page is None else page
            if page not in pages:
                raise ValueError("Fact page must be one of the anchored pages")
            region = region or f"{len(anchors)} anchored box(es)"
        elif page is None:
            raise ValueError("Unanchored candidate: reviewer must state the page")
        if type(page) is not int or not 1 <= page <= page_count:
            raise PermissionError("REVIEWER_PAGE_OUTSIDE_SOURCE")
        return self.promote_candidate(principal, evidence["extraction"], index, fact_id=fact_id, field=field,
                                      value=value, clinical_date=clinical_date, assertion=assertion, page=page,
                                      region=region, reviewer_read_source=reviewer_read_source,
                                      known_identity=known_identity, anchors=anchors)

    def review_prepared_source(self, principal, source, evidence):
        require(principal, "view", self.record, self._registry)
        return _review_source(self.record, source, evidence, self._facts.values(), self._retired.values())

    def promote_reviewed_source(self, principal, source, evidence, index, *, expected_review_digest,
                                confirmed_pages, attest_read_source=False, acknowledge_uncertainty=False,
                                fact_id, field, value, clinical_date, assertion, region=None, attest_ocr_values=False, ocr_numeric_readback=None):
        """Strict prepared-source path; server owns source and gateway evidence, not client."""
        require(principal, "verify_fact", self.record, self._registry)
        report = self.review_prepared_source(principal, source, evidence)
        if expected_review_digest != report["review_digest"]:
            raise ValueError("STALE_SOURCE_REVIEW")
        if report["document_status"] == "QUARANTINED":
            raise PermissionError("QUARANTINED_SOURCE")
        if (attest_read_source is not True or not isinstance(confirmed_pages, (list, tuple))
            or any(type(p) is not int for p in confirmed_pages)
            or sorted(confirmed_pages) != list(range(1,len(source.pages)+1))):
            raise ValueError("ALL_PAGE_IDENTITIES_AND_SOURCE_REVIEW_REQUIRED")
        if type(index) is not int or not 0 <= index < len(report["candidates"]):
            raise ValueError("Candidate index out of range")
        entry = report["candidates"][index]
        if entry["flags"]:
            raise PermissionError("QUARANTINED_OR_DUPLICATE_CANDIDATE")
        if "OCR_SOURCE_REREAD_REQUIRED" in entry["notes"] and attest_ocr_values is not True:
            raise ValueError("OCR_VALUE_AND_SOURCE_VERIFICATION_REQUIRED")
        if "OCR_SOURCE_REREAD_REQUIRED" in entry["notes"]:
            verify_readback(value,assertion,ocr_numeric_readback,ambiguous="AMBIGUOUS_NUMERIC_FORMAT" in entry["notes"] or "AMBIGUOUS_DECIMAL" in entry["notes"])
        if "UNREADABLE_SEGMENT" in entry["notes"] and acknowledge_uncertainty is not True:
            raise ValueError("UNCERTAINTY_REVIEW_REQUIRED")
        if "[unreadable]" in str(value).casefold() and assertion != "uncertain":
            raise ValueError("UNREADABLE_VALUE_REQUIRES_UNCERTAIN_ASSERTION")
        fact = promote(evidence["extraction"], index, fact_id=fact_id,
                       confirmed_encounter=self.record.encounter, verified_by=principal.user_id,
                       page=entry["page"], field=field, value=value, clinical_date=clinical_date,
                       assertion=assertion, institution=self.record.institution,
                       region=region or "reviewed evidence region", reviewer_read_source=True,
                       anchors=evidence["anchors"][index])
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

    def clinical_review(self, principal):
        require(principal, "view", self.record, self._registry)
        return review(self.record.encounter, self.record.institution, self.facts(principal))

    def discharge_readiness(self, principal, department="general_medicine"):
        require(principal, "view", self.record, self._registry)
        doc = self._versions[-1]["document"] if self._versions else None
        return assess(self.record.encounter, self.record.institution, self.facts(principal), doc, department)

    def resolve_conflict(self, principal, key, *, retract_ids, reason, expected_evidence_hash,
                         attest_reviewed_sources=False):
        require(principal, "verify_fact", self.record, self._registry)
        if attest_reviewed_sources is not True or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Source review and reason required")
        rec = reconcile(self.record.encounter, tuple(self._facts.values()), self.record.institution)
        if expected_evidence_hash != rec["evidence_hash"]:
            raise ValueError("STALE_EVIDENCE")
        group = next((g for g in conflict_groups(rec) if g["key"] == key), None)
        if group is None or not isinstance(retract_ids, (list, tuple)) or not retract_ids:
            raise ValueError("Unknown conflict or empty selection")
        if any(not isinstance(i,str) for i in retract_ids):
            raise ValueError("Invalid evidence ids")
        chosen = set(retract_ids)
        if len(chosen) != len(retract_ids) or not chosen < set(group["evidence_ids"]):
            raise ValueError("Retain at least one group member; only group evidence may be retired")
        for i in sorted(chosen):
            self.retract_fact(principal, i, reason)
        return self.discharge_readiness(principal)

    def timeline(self, principal):
        """Authorized, read-only projection from active evidence; no inferred dates."""
        require(principal, "view", self.record, self._registry)
        facts = tuple(copy.deepcopy(list(self._facts.values())))
        rec = reconcile(self.record.encounter, facts, self.record.institution)
        view = build_timeline(rec)
        refs = {f.id: {"source": f.source, "page": f.page, "region": f.region,
                       "anchors": f.anchors, "verified_by": f.verified_by} for f in facts}
        used = {fid for group in view["dated"] for event in group["items"] for fid in event["evidence_ids"]}
        used.update(fid for event in view["undated"] for fid in event["evidence_ids"])
        return copy.deepcopy({**view, "evidence_hash": rec["evidence_hash"],
                              "sources": {fid: refs[fid] for fid in sorted(used)},
                              # Evidence that cannot be placed (e.g. empty value) is listed, never dropped silently.
                              "excluded": rec["excluded"],
                              "status": "DRAFT_ONLY", "final_export_allowed": False})

    # -- documents --------------------------------------------------------
    def preview_claims(self, principal, department="general_medicine"):
        """Deterministic claims for the current evidence, without creating a version (e.g. as AI input)."""
        require(principal, "draft", self.record, self._registry)
        result = run(self.record.encounter, tuple(self._facts.values()), self.record.institution, department=department)
        return copy.deepcopy(result["document"]["claims"])

    def draft(self, principal, department="general_medicine", generator=None, provenance=None,
              expected_evidence_hash=None):
        """Create a new immutable draft version.

        expected_evidence_hash: when the draft text was produced for a specific evidence set (AI draft
        jobs), the version is refused if the evidence changed meanwhile (STALE_EVIDENCE); nothing is stored.
        """
        require(principal, "draft", self.record, self._registry)
        result = run(self.record.encounter, tuple(self._facts.values()), self.record.institution,
                     generator=generator, department=department)
        if expected_evidence_hash is not None and result["document"]["evidence_hash"] != expected_evidence_hash:
            raise ValueError("STALE_EVIDENCE")
        version = {"version": len(self._versions) + 1, "created_by": principal.user_id, "created_at": _now(),
                   "document": result["document"], "verification": result["verification"],
                   "preview": result["preview"], "generator_error": result["generator_error"],
                   "provenance": copy.deepcopy(provenance) if result["document"]["generator"] == "local" else None}
        self._versions.append(version)
        self._audit.append(principal.user_id, "draft", self.record.encounter, version=version["version"],
                           document_hash=result["document"]["document_hash"], department=department)
        return copy.deepcopy(version)

    def versions(self, principal):
        require(principal, "view", self.record, self._registry)
        return [{k: v[k] for k in ("version", "created_by", "created_at", "provenance")} |
                {"document_hash": v["document"]["document_hash"]} for v in self._versions]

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
