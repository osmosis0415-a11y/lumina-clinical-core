"""Synthetic single-host persistence adapter for the existing clinical engine.

Server constructs the trusted EncounterRecord and session registry. No client
database access, real patient data, or production storage authorization.
"""
import hashlib
import hmac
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
                CREATE TABLE IF NOT EXISTS snapshot_seals (
                    institution TEXT NOT NULL, encounter TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    prev_seal TEXT, seal TEXT NOT NULL,
                    PRIMARY KEY(institution, encounter, revision)
                );
                CREATE TRIGGER IF NOT EXISTS seal_no_update
                BEFORE UPDATE ON snapshot_seals BEGIN
                    SELECT RAISE(ABORT, 'append-only seals');
                END;
                CREATE TRIGGER IF NOT EXISTS seal_no_delete
                BEFORE DELETE ON snapshot_seals BEGIN
                    SELECT RAISE(ABORT, 'append-only seals');
                END;
            """)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=15, isolation_level=None)

    def _seal(self, revision, payload, prev_seal):
        """Keyed seal over scope, revision, payload digest and the previous seal.

        Without the server key nobody can write a revision that loads, so altered facts,
        versions, approvals or a truncated audit chain are refused, not silently served.
        """
        raw = json.dumps([self.record.institution, self.record.encounter, revision,
                          hashlib.sha256(payload.encode()).hexdigest(), prev_seal]).encode()
        return hmac.new(self.audit_key, raw, hashlib.sha256).hexdigest()

    def _seal_row(self, db, revision):
        return db.execute("SELECT prev_seal,seal FROM snapshot_seals "
                          "WHERE institution=? AND encounter=? AND revision=?",
                          (self.record.institution, self.record.encounter, revision)).fetchone()

    def _check_seal(self, db, revision, payload):
        if self.audit_key is None:
            if db.execute("SELECT 1 FROM snapshot_seals WHERE institution=? AND encounter=? LIMIT 1",
                          (self.record.institution, self.record.encounter)).fetchone():
                raise ValueError("AUDIT_KEY_REQUIRED")
            return
        row = self._seal_row(db, revision)
        if row is None:
            raise ValueError("UNSIGNED_SNAPSHOT")
        prev = self._seal_row(db, revision - 1) if revision > 1 else None
        if revision > 1 and (prev is None or prev[1] != row[0]):
            raise ValueError("SEAL_CHAIN_BROKEN")
        if revision == 1 and row[0] is not None:
            raise ValueError("SEAL_CHAIN_BROKEN")
        if not hmac.compare_digest(self._seal(revision, payload, row[0]), row[1]):
            raise ValueError("SNAPSHOT_SEAL_INVALID")

    def _load(self, db):
        row = db.execute(
            "SELECT revision,payload FROM encounter_snapshots "
            "WHERE institution=? AND encounter=? ORDER BY revision DESC LIMIT 1",
            (self.record.institution, self.record.encounter)).fetchone()
        if row:
            self._check_seal(db, row[0], row[1])
        state = json.loads(row[1]) if row else {}
        if any(e.get("encounter") != self.record.encounter for e in state.get("audit", [])):
            raise ValueError("Persisted audit scope mismatch")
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
        payload = _encode(state)
        db.execute("INSERT INTO encounter_snapshots VALUES (?,?,?,?)",
                   (self.record.institution, self.record.encounter, revision + 1, payload))
        if self.audit_key is not None:
            prev = self._seal_row(db, revision)[1] if revision > 0 else None
            db.execute("INSERT INTO snapshot_seals VALUES (?,?,?,?,?)",
                       (self.record.institution, self.record.encounter, revision + 1, prev,
                        self._seal(revision + 1, payload, prev)))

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

    def verify_integrity(self, principal):
        """Auditor check of every stored revision: seals, chain, contiguity, append-only audit.

        Detects any change made without the server key. A deleted newest revision (rollback)
        needs an external copy of the head seal to detect; see docs/CLAUDE-HANDOFF.md.
        """
        require(principal, "view_audit", self.record, self.registry)
        problems, previous_audit = [], []
        with closing(self._connect()) as db:
            rows = db.execute("SELECT revision,payload FROM encounter_snapshots "
                              "WHERE institution=? AND encounter=? ORDER BY revision",
                              (self.record.institution, self.record.encounter)).fetchall()
            for expected, (revision, payload) in enumerate(rows, start=1):
                if revision != expected:
                    problems.append({"revision": revision, "problem": "REVISION_GAP"})
                try:
                    self._check_seal(db, revision, payload)
                    audit = json.loads(payload).get("audit", [])
                    AuditLog(audit, key=self.audit_key)
                    if audit[:len(previous_audit)] != previous_audit:
                        problems.append({"revision": revision, "problem": "AUDIT_NOT_APPEND_ONLY"})
                    previous_audit = audit
                except ValueError as exc:
                    problems.append({"revision": revision, "problem": str(exc)})
            head_seal = self._seal_row(db, len(rows)) if rows and self.audit_key else None
        return {"ok": not problems, "revisions": len(rows), "problems": problems,
                "head_seal": head_seal[1] if head_seal else None, "keyed": self.audit_key is not None}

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

    def review_prepared_source(self, principal, source, evidence):
        return self._call(principal, "view", "review_prepared_source", source, evidence)

    def promote_reviewed_source(self, principal, source, evidence, index, *, expected_head, **kwargs):
        if type(expected_head) is not int:
            raise ValueError("Expected revision required")
        return self._call(principal, "verify_fact", "promote_reviewed_source", source, evidence, index,
                          write=True, expected_head=expected_head, **kwargs)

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
