"""Synthetic single-host persistence adapter for the existing clinical engine.

Server constructs the trusted EncounterRecord and session registry. No client
database access, real patient data, or production storage authorization.
"""
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict

from contracts.ai_gateway_v1 import _id
from dsa.access_control import require
from dsa.audit_log import AuditLog
from dsa.evidence_ledger import Fact
from dsa.records import EncounterStore


def _encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


class PersistentEncounterStore:
    """Append-only encounter snapshots, serialized writes, scoped reads.

    Each operation reloads the latest revision and delegates to EncounterStore.
    Snapshots intentionally trade storage efficiency for a small parity surface.
    Audit chain is per encounter in this reference, not institution-wide.
    """
    def __init__(self, path, record, registry, *, audit_key=None):
        _id(record.institution)
        _id(record.encounter)
        self.path, self.record, self.registry = str(path), record, registry
        self.audit_key = audit_key
        AuditLog(key=audit_key)
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS encounter_snapshots (
                    institution TEXT NOT NULL, encounter TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    payload TEXT NOT NULL,
                    PRIMARY KEY(institution, encounter, revision)
                );
                CREATE TRIGGER IF NOT EXISTS encounter_no_update
                BEFORE UPDATE ON encounter_snapshots BEGIN
                    SELECT RAISE(ABORT, 'append-only snapshots');
                END;
                CREATE TRIGGER IF NOT EXISTS encounter_no_delete
                BEFORE DELETE ON encounter_snapshots BEGIN
                    SELECT RAISE(ABORT, 'append-only snapshots');
                END;
            """)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=15, isolation_level=None)

    def _load(self, db):
        row = db.execute(
            "SELECT revision,payload FROM encounter_snapshots "
            "WHERE institution=? AND encounter=? ORDER BY revision DESC LIMIT 1",
            (self.record.institution, self.record.encounter)).fetchone()
        state = json.loads(row[1]) if row else {}
        audit = AuditLog(state.get("audit"), key=self.audit_key)
        store = EncounterStore(self.record, self.registry, audit)
        for name in ("facts", "retired"):
            facts = [Fact(**f) for f in state.get(name, [])]
            if any(f.encounter != self.record.encounter or f.institution != self.record.institution for f in facts):
                raise ValueError("Persisted evidence scope mismatch")
            setattr(store, "_" + name, {f.id: f for f in facts})
        store._history = state.get("history", [])
        store._versions = state.get("versions", [])
        store._approvals = state.get("approvals", [])
        return row[0] if row else 0, store

    def _save(self, db, revision, store):
        state = {"facts": [asdict(f) for f in store._facts.values()],
                 "retired": [asdict(f) for f in store._retired.values()],
                 "history": store._history, "versions": store._versions,
                 "approvals": store._approvals, "audit": store._audit.entries()}
        db.execute("INSERT INTO encounter_snapshots VALUES (?,?,?,?)",
                   (self.record.institution, self.record.encounter, revision + 1, _encode(state)))

    def _call(self, principal, action, method, *args, write=False, expected_head=None, **kwargs):
        require(principal, action, self.record, self.registry)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                revision, store = self._load(db)
                audit_before = len(store._audit.entries())
                original_audit = store._audit.entries()
                if expected_head is not None and (type(expected_head) is not int or expected_head != revision):
                    raise ValueError("STALE_HEAD")
                if method == "head":
                    result = revision
                elif method == "audit_entries":
                    result = store._audit.entries()
                else:
                    result = getattr(store, method)(principal, *args, **kwargs)
                if write:
                    self._save(db, revision, store)
                db.commit()
                return result
            except BaseException:
                # Persist only explicit approval refusals, within the original write lock.
                if write and "original_audit" in locals() and method == "approve":
                    entries = store._audit.entries()[audit_before:]
                    if entries and all(e["action"] == "approval_refused" for e in entries):
                        try:
                            _, fresh = self._load(db)
                            fresh._audit = AuditLog(original_audit, key=self.audit_key)
                            for e in entries:
                                fresh._audit.append(e["actor"], e["action"], e["encounter"], **e["detail"])
                            self._save(db, revision, fresh)
                            db.commit()
                        except BaseException:
                            db.rollback()
                            raise
                    else:
                        db.rollback()
                else:
                    db.rollback()
                raise

    def head(self, principal):
        return self._call(principal, "view", "head")

    def facts(self, principal):
        return self._call(principal, "view", "facts")

    def history(self, principal):
        return self._call(principal, "view", "history")

    def clinical_review(self, principal):
        return self._call(principal, "view", "clinical_review")

    def discharge_readiness(self, principal, department="general_medicine"):
        return self._call(principal, "view", "discharge_readiness", department)

    def resolve_conflict(self, principal, key, *, expected_head, **kwargs):
        if type(expected_head) is not int:
            raise ValueError("Expected revision required")
        return self._call(principal, "verify_fact", "resolve_conflict", key, write=True,
                          expected_head=expected_head, **kwargs)

    def timeline(self, principal):
        return self._call(principal, "view", "timeline")

    def versions(self, principal):
        return self._call(principal, "view", "versions")

    def approvals(self, principal):
        return self._call(principal, "view", "approvals")

    def audit_entries(self, principal):
        return self._call(principal, "view_audit", "audit_entries")

    def add_fact(self, principal, fact, *, expected_head=None):
        return self._call(principal, "verify_fact", "add_fact", fact, write=True, expected_head=expected_head)

    def promote_candidate(self, principal, *args, expected_head=None, **kwargs):
        return self._call(principal, "verify_fact", "promote_candidate", *args, write=True, expected_head=expected_head, **kwargs)

    def promote_candidate_evidence(self, principal, *args, expected_head=None, **kwargs):
        return self._call(principal, "verify_fact", "promote_candidate_evidence", *args, write=True, expected_head=expected_head, **kwargs)

    def correct_fact(self, principal, fact_id, new_fact, reason, *, expected_head=None):
        return self._call(principal, "verify_fact", "correct_fact", fact_id, new_fact, reason, write=True, expected_head=expected_head)

    def retract_fact(self, principal, fact_id, reason, *, expected_head=None):
        return self._call(principal, "verify_fact", "retract_fact", fact_id, reason, write=True, expected_head=expected_head)

    def preview_claims(self, principal, department="general_medicine"):
        return self._call(principal, "draft", "preview_claims", department)

    def draft(self, principal, department="general_medicine", generator=None, provenance=None,
              expected_evidence_hash=None, *, expected_head=None):
        # Generator must be a local pure callback; no provider calls inside transaction.
        return self._call(principal, "draft", "draft", department, generator, provenance,
                          expected_evidence_hash, write=True, expected_head=expected_head)

    def approve(self, principal, version, acknowledged=(), attest_reviewed_sources=False, *, expected_head=None):
        return self._call(principal, "approve", "approve", version, acknowledged,
                          attest_reviewed_sources, write=True, expected_head=expected_head)
