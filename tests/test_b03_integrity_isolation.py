"""B03 persistence: institution/encounter isolation in one database file, and keyed
integrity of stored records and audit across restarts (Claude).

Synthetic data only. The audit key is generated per test (os.urandom); no real key exists in the repo.
"""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore


def fact(ident, encounter="case", institution="hosp-a", value="Fictional pneumonia"):
    return Fact(ident, encounter, "diagnosis.primary", value, "synthetic", 1, "r",
                "2026-12-01", "x", "present", institution)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "shared.sqlite3"
        self.key = os.urandom(32)
        self.reg = SessionRegistry()

    def session(self, user, institution, role):
        return self.reg.start(user, institution, {role})

    def raw(self):
        return closing(sqlite3.connect(self.path))


class IsolationTests(Base):
    def setUp(self):
        super().setUp()
        # Same encounter id in two institutions, plus a second encounter in hosp-a, all in one file.
        self.rec_a = EncounterRecord("case", "hosp-a", {"res-a", "aud-a"})
        self.rec_b = EncounterRecord("case", "hosp-b", {"res-b"})
        self.rec_a2 = EncounterRecord("case-2", "hosp-a", {"res-a"})
        self.res_a = self.session("res-a", "hosp-a", "resident")
        self.res_b = self.session("res-b", "hosp-b", "resident")
        self.aud_a = self.session("aud-a", "hosp-a", "auditor")
        self.a = PersistentEncounterStore(self.path, self.rec_a, self.reg, audit_key=self.key)
        self.b = PersistentEncounterStore(self.path, self.rec_b, self.reg, audit_key=self.key)
        self.a2 = PersistentEncounterStore(self.path, self.rec_a2, self.reg, audit_key=self.key)
        self.a.add_fact(self.res_a, fact("a1"))
        self.b.add_fact(self.res_b, fact("b1", institution="hosp-b", value="Fictional anaemia"))
        self.a2.add_fact(self.res_a, fact("c1", encounter="case-2", value="Fictional cellulitis"))

    def test_each_scope_sees_only_its_own_evidence(self):
        self.assertEqual([f.id for f in self.a.facts(self.res_a)], ["a1"])
        self.assertEqual([f.id for f in self.b.facts(self.res_b)], ["b1"])
        self.assertEqual([f.id for f in self.a2.facts(self.res_a)], ["c1"])
        self.assertEqual((self.a.head(self.res_a), self.b.head(self.res_b), self.a2.head(self.res_a)), (1, 1, 1))

    def test_cross_institution_sessions_refused_on_every_path(self):
        for call in (lambda: self.a.facts(self.res_b), lambda: self.a.timeline(self.res_b),
                     lambda: self.a.clinical_review(self.res_b), lambda: self.a.draft(self.res_b),
                     lambda: self.a.add_fact(self.res_b, fact("x", institution="hosp-b")),
                     lambda: self.b.facts(self.res_a), lambda: self.a.audit_entries(self.res_b)):
            with self.assertRaises(PermissionError):
                call()
        self.assertEqual(self.a.head(self.res_a), 1)

    def test_fact_from_other_scope_cannot_be_added(self):
        for wrong in (fact("x", institution="hosp-b"), fact("y", encounter="case-2")):
            with self.assertRaises((ValueError, PermissionError)):
                self.a.add_fact(self.res_a, wrong)
        self.assertEqual([f.id for f in self.a.facts(self.res_a)], ["a1"])

    def test_audit_trails_are_separate(self):
        entries = self.a.audit_entries(self.aud_a)
        self.assertTrue(entries)
        self.assertTrue(all(e["encounter"] == "case" for e in entries))
        self.assertNotIn("Fictional", json.dumps(entries))      # no clinical text in audit

    def test_seal_copied_from_other_institution_does_not_validate(self):
        # Attacker copies hosp-b's (validly sealed) payload and seal into a new hosp-a revision.
        with self.raw() as db:
            payload, = db.execute("SELECT payload FROM encounter_snapshots WHERE institution='hosp-b'").fetchone()
            prev, seal = db.execute("SELECT prev_seal,seal FROM snapshot_seals WHERE institution='hosp-b'").fetchone()
            db.execute("INSERT INTO encounter_snapshots VALUES ('hosp-a','case',2,?)", (payload,))
            db.execute("INSERT INTO snapshot_seals VALUES ('hosp-a','case',2,?,?)", (prev, seal))
            db.commit()
        with self.assertRaises(ValueError):
            self.a.facts(self.res_a)
        self.assertEqual([f.id for f in self.b.facts(self.res_b)], ["b1"])   # other scopes unaffected
        self.assertEqual([f.id for f in self.a2.facts(self.res_a)], ["c1"])

    def test_unkeyed_forged_row_with_foreign_evidence_refused(self):
        rec = EncounterRecord("dev", "hosp-a", {"res-a"})
        dev = PersistentEncounterStore(self.path, rec, self.reg)            # keyless dev mode
        dev.add_fact(self.res_a, fact("d1", encounter="dev"))
        with self.raw() as db:
            payload, = db.execute("SELECT payload FROM encounter_snapshots WHERE encounter='dev'").fetchone()
            state = json.loads(payload)
            state["facts"].append(dict(state["facts"][0], id="z", institution="hosp-b"))
            db.execute("INSERT INTO encounter_snapshots VALUES ('hosp-a','dev',2,?)", (json.dumps(state),))
            db.commit()
        with self.assertRaisesRegex(ValueError, "scope mismatch"):
            dev.facts(self.res_a)

    def test_concurrent_writes_to_different_scopes_stay_separate(self):
        errors = []

        def write(store, user, maker, n):
            try:
                for i in range(n):
                    store.add_fact(user, maker(i))
            except Exception as exc:          # pragma: no cover - reported below
                errors.append(exc)
        threads = [
            threading.Thread(target=write, args=(self.a, self.res_a, lambda i: fact(f"a-t{i}"), 8)),
            threading.Thread(target=write, args=(self.b, self.res_b,
                                                 lambda i: fact(f"b-t{i}", institution="hosp-b"), 8)),
            threading.Thread(target=write, args=(self.a2, self.res_a,
                                                 lambda i: fact(f"c-t{i}", encounter="case-2"), 8))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertTrue(all(f.institution == "hosp-a" and f.encounter == "case" for f in self.a.facts(self.res_a)))
        self.assertTrue(all(f.institution == "hosp-b" for f in self.b.facts(self.res_b)))
        self.assertTrue(all(f.encounter == "case-2" for f in self.a2.facts(self.res_a)))
        self.assertEqual((self.a.head(self.res_a), self.b.head(self.res_b), self.a2.head(self.res_a)), (9, 9, 9))
        self.assertTrue(self.a.verify_integrity(self.aud_a)["ok"])


class KeyedIntegrityTests(Base):
    def setUp(self):
        super().setUp()
        self.rec = EncounterRecord("case", "hosp-a", {"res", "doc", "aud"})
        self.res = self.session("res", "hosp-a", "resident")
        self.doc = self.session("doc", "hosp-a", "treating_clinician")
        self.aud = self.session("aud", "hosp-a", "auditor")
        self.store = self.open()
        self.store.add_fact(self.res, fact("d1"))
        self.store.correct_fact(self.res, "d1", fact("d2", value="Fictional bronchitis"), "source re-read")
        self.store.draft(self.res)

    def open(self, key="same"):
        return PersistentEncounterStore(self.path, self.rec, self.reg,
                                        audit_key=self.key if key == "same" else key)

    def head_payload(self):
        with self.raw() as db:
            return db.execute("SELECT revision,payload FROM encounter_snapshots ORDER BY revision DESC").fetchone()

    def test_restart_with_same_key_verifies_everything(self):
        before = self.store.verify_integrity(self.aud)
        reopened = self.open()
        after = reopened.verify_integrity(self.aud)
        self.assertTrue(before["ok"] and after["ok"] and after["keyed"])
        self.assertEqual((after["revisions"], after["head_seal"]), (3, before["head_seal"]))
        self.assertEqual(reopened.audit_entries(self.aud), self.store.audit_entries(self.aud))
        self.assertEqual([f.id for f in reopened.facts(self.res)], ["d2"])
        reopened.add_fact(self.res, fact("d3", value="Fictional asthma"))      # writes continue after restart
        self.assertTrue(self.open().verify_integrity(self.aud)["ok"])

    def test_unsealed_revision_with_altered_diagnosis_refused(self):
        rev, payload = self.head_payload()
        state = json.loads(payload)
        state["facts"][0]["value"] = "Fictional tuberculosis"
        with self.raw() as db:
            db.execute("INSERT INTO encounter_snapshots VALUES ('hosp-a','case',?,?)", (rev + 1, json.dumps(state)))
            db.commit()
        with self.assertRaisesRegex(ValueError, "UNSIGNED_SNAPSHOT"):
            self.store.facts(self.res)
        with self.assertRaisesRegex(ValueError, "UNSIGNED_SNAPSHOT"):
            self.store.add_fact(self.res, fact("d9"))
        report = self.store.verify_integrity(self.aud)
        self.assertFalse(report["ok"])
        self.assertEqual(report["problems"], [{"revision": 4, "problem": "UNSIGNED_SNAPSHOT"}])

    def test_truncated_audit_sealed_with_wrong_key_refused(self):
        rev, payload = self.head_payload()
        state = json.loads(payload)
        state["audit"] = []
        forger = self.open(os.urandom(32))
        with self.raw() as db:
            prev = db.execute("SELECT seal FROM snapshot_seals WHERE revision=?", (rev,)).fetchone()[0]
            body = json.dumps(state)
            db.execute("INSERT INTO encounter_snapshots VALUES ('hosp-a','case',?,?)", (rev + 1, body))
            db.execute("INSERT INTO snapshot_seals VALUES ('hosp-a','case',?,?,?)",
                       (rev + 1, prev, forger._seal(rev + 1, body, prev)))
            db.commit()
        with self.assertRaisesRegex(ValueError, "SNAPSHOT_SEAL_INVALID"):
            self.store.audit_entries(self.aud)

    def test_in_place_edit_after_dropping_triggers_detected(self):
        with self.raw() as db:
            db.execute("DROP TRIGGER encounter_no_update")
            rev, payload = self.head_payload()
            db.execute("UPDATE encounter_snapshots SET payload=? WHERE revision=?",
                       (payload.replace("d2", "d7"), rev))
            db.commit()
        with self.assertRaisesRegex(ValueError, "SNAPSHOT_SEAL_INVALID"):
            self.store.facts(self.res)

    def test_older_revision_edit_found_by_full_check(self):
        with self.raw() as db:
            db.execute("DROP TRIGGER encounter_no_update")
            db.execute("UPDATE encounter_snapshots SET payload=replace(payload,'d1','d0') WHERE revision=1")
            db.commit()
        self.assertEqual([f.id for f in self.store.facts(self.res)], ["d2"])   # head itself is intact
        report = self.store.verify_integrity(self.aud)
        self.assertFalse(report["ok"])
        self.assertIn({"revision": 1, "problem": "SNAPSHOT_SEAL_INVALID"}, report["problems"])

    def test_missing_or_wrong_key_refuses_to_read(self):
        with self.assertRaisesRegex(ValueError, "AUDIT_KEY_REQUIRED"):
            self.open(None).facts(self.res)
        with self.assertRaises(ValueError):
            self.open(os.urandom(32)).facts(self.res)
        with self.assertRaises(ValueError):
            self.open(b"short-key")

    def test_refused_approval_is_sealed_and_survives_restart(self):
        version = self.store.versions(self.res)[-1]["version"]
        with self.assertRaises(ValueError):
            self.store.approve(self.doc, version, (), True)
        reopened = self.open()
        self.assertEqual(reopened.audit_entries(self.aud)[-1]["action"], "approval_refused")
        self.assertTrue(reopened.verify_integrity(self.aud)["ok"])

    def test_integrity_report_restricted_to_auditors(self):
        with self.assertRaises(PermissionError):
            self.store.verify_integrity(self.res)
        self.assertNotIn("Fictional", json.dumps(self.store.verify_integrity(self.aud)))


if __name__ == "__main__":
    unittest.main()
