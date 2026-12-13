import tempfile
import unittest
import sqlite3
from contextlib import closing
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore

class PersistentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "clinical.sqlite"
        self.reg = SessionRegistry()
        self.rec = EncounterRecord("case","hospital",{"res","audit"})
        self.user = self.reg.start("res","hospital",{"resident"})
        self.auditor = self.reg.start("audit","hospital",{"auditor"})
        self.store = self.open()

    def open(self, record=None):
        return PersistentEncounterStore(self.path, record or self.rec, self.reg)

    def fact(self, ident="f1"):
        return Fact(ident,"case","lab.hemoglobin",{"value":9.4,"unit":"g/dL"},
                    "sha256:"+"a"*64,1,"row","2026-12-01",institution="hospital")

    def test_restart_preserves_facts_history_draft_and_audit(self):
        self.store.add_fact(self.user,self.fact())
        self.store.correct_fact(self.user,"f1",self.fact("f2"),"fictional correction")
        v = self.store.draft(self.user)
        reopened = self.open()
        self.assertEqual(reopened.head(self.user),3)
        self.assertEqual([f.id for f in reopened.facts(self.user)],["f2"])
        self.assertEqual(reopened.history(self.user),self.store.history(self.user))
        self.assertEqual(reopened.timeline(self.user),self.store.timeline(self.user))
        self.assertEqual(reopened.versions(self.user)[0]["document_hash"],v["document"]["document_hash"])
        self.assertEqual(reopened.audit_entries(self.auditor),self.store.audit_entries(self.auditor))
        self.assertFalse(v["document"].get("final_export_allowed",False))

    def test_isolation_and_duplicate_ids(self):
        self.store.add_fact(self.user,self.fact())
        other = self.reg.start("foreign","other",{"resident"})
        second = self.open(EncounterRecord("case","other",{"foreign"}))
        second.add_fact(other,replace(self.fact(),institution="other"))
        third = self.open(EncounterRecord("case2","hospital",{"res"}))
        third.add_fact(self.user,replace(self.fact(),encounter="case2"))
        self.assertEqual(len(second.facts(other)),1)
        self.assertEqual(len(third.facts(self.user)),1)
        with self.assertRaises(PermissionError): self.store.facts(other)
        with self.assertRaises(PermissionError): self.store.audit_entries(self.user)
        self.assertEqual(self.store.head(self.user),1)

    def test_stale_concurrent_correction(self):
        self.store.add_fact(self.user,self.fact())
        a,b = self.open(),self.open()
        def attempt(pair):
            store, ident = pair
            try:
                store.correct_fact(self.user,"f1",self.fact(ident),"fictional",expected_head=1)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt,[(a,"f2"),(b,"f3")])),1)
        self.assertEqual(self.store.head(self.user),2)
        self.assertEqual(len(self.store.facts(self.user)),1)

    def test_concurrent_adds_no_lost_updates(self):
        a,b=self.open(),self.open()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda p:p[0].add_fact(self.user,self.fact(p[1])),[(a,"f1"),(b,"f2")]))
        self.assertEqual({f.id for f in self.store.facts(self.user)},{"f1","f2"})

    def test_append_only_and_failed_write_rollback(self):
        self.store.add_fact(self.user,self.fact())
        with self.assertRaises(ValueError): self.store.add_fact(self.user,self.fact())
        self.assertEqual(self.store.head(self.user),1)
        with closing(sqlite3.connect(self.path)) as db:
            for sql in ("DELETE FROM encounter_snapshots","UPDATE encounter_snapshots SET payload='{}'"):
                with self.assertRaises(sqlite3.IntegrityError): db.execute(sql)

    def test_stale_draft_after_restart(self):
        self.store.add_fact(self.user,self.fact())
        h=self.store.timeline(self.user)["evidence_hash"]
        self.open().add_fact(self.user,self.fact("f2"))
        with self.assertRaisesRegex(ValueError,"STALE_EVIDENCE"):
            self.store.draft(self.user,expected_evidence_hash=h)
        self.assertEqual(self.store.versions(self.user),[])
