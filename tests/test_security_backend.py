"""Synthetic tests for sessions, authorization, audit chain and approval binding."""
import copy
import unittest
from dsa.access_control import SessionRegistry, EncounterRecord, authorize
from dsa.audit_log import AuditLog
from dsa.approval import approve
from dsa.clinical_engine import run
from test_clinical_engine import base_case, f, ENC


class SessionAndAccessTests(unittest.TestCase):
    def setUp(self):
        self.reg = SessionRegistry()
        self.rec = EncounterRecord(ENC, "inst-a", {"res-1", "doc-1"})

    def test_one_session_per_user(self):
        first = self.reg.start("res-1", "inst-a", {"resident"})
        second = self.reg.start("res-1", "inst-a", {"resident"})
        self.assertFalse(self.reg.is_active(first))
        self.assertTrue(self.reg.is_active(second))

    def test_deny_rules(self):
        res = self.reg.start("res-1", "inst-a", {"resident"})
        self.assertEqual(authorize(res, "approve", self.rec, self.reg), (False, "ROLE_NOT_PERMITTED"))
        self.assertEqual(authorize(res, "draft", self.rec, self.reg), (True, "OK"))
        other = self.reg.start("res-2", "inst-a", {"resident"})
        self.assertEqual(authorize(other, "view", self.rec, self.reg), (False, "NOT_ASSIGNED"))
        foreign = self.reg.start("res-3", "inst-b", {"treating_clinician"})
        self.assertEqual(authorize(foreign, "view", self.rec, self.reg), (False, "WRONG_INSTITUTION"))
        self.reg.end(res)
        self.assertEqual(authorize(res, "view", self.rec, self.reg), (False, "SESSION_INACTIVE"))

    def test_unknown_role_rejected(self):
        with self.assertRaises(ValueError):
            self.reg.start("x", "inst-a", {"superuser"})


class AuditTests(unittest.TestCase):
    def test_chain_detects_tampering(self):
        log = AuditLog()
        log.append("res-1", "draft", ENC, document_hash="a" * 64)
        log.append("doc-1", "approved", ENC, document_hash="a" * 64)
        entries = log.entries()
        self.assertTrue(AuditLog(entries).verify())
        entries[0]["actor"] = "someone-else"
        with self.assertRaises(ValueError):
            AuditLog(entries)

    def test_no_clinical_values_in_log(self):
        with self.assertRaises(ValueError):
            AuditLog().append("res-1", "draft", ENC, hemoglobin="9.4")


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.reg = SessionRegistry()
        self.rec = EncounterRecord(ENC, "inst-a", {"res-1", "doc-1"})
        self.doc_user = self.reg.start("doc-1", "inst-a", {"treating_clinician"})
        self.audit = AuditLog()

    def test_approval_binds_exact_version_and_keeps_export_blocked(self):
        facts = base_case() + [
            f("c1","complaint.test","Fictional complaint"),
            f("p2","progress.note","Documented review"),
            f("dc1","discharge_condition.general","Documented condition"),
            f("a1","advice.test","Documented advice"),
            f("fu1","followup.test","Documented follow-up")]
        out = run(ENC, facts, "inst-a")
        a = approve(out["document"], facts, self.doc_user, self.rec, self.reg, self.audit,
                    attest_reviewed_sources=True, acknowledged=out["verification"]["major_issue_keys"])
        self.assertEqual(a["document_hash"], out["document"]["document_hash"])
        self.assertFalse(a["final_export_allowed"])
        self.assertTrue(self.audit.verify())

    def test_resident_cannot_approve(self):
        res = self.reg.start("res-1", "inst-a", {"resident"})
        out = run(ENC, base_case())
        with self.assertRaises(PermissionError):
            approve(out["document"], base_case(), res, self.rec, self.reg, self.audit, True)

    def test_refuses_edited_conflicted_or_unattested(self):
        out = run(ENC, base_case())
        ack = out["verification"]["major_issue_keys"]
        with self.assertRaises(ValueError):
            approve(out["document"], base_case(), self.doc_user, self.rec, self.reg, self.audit, acknowledged=ack)
        edited = copy.deepcopy(out["document"]); edited["claims"][0]["text"] = "Changed."
        with self.assertRaises(ValueError):
            approve(edited, base_case(), self.doc_user, self.rec, self.reg, self.audit, True, ack)
        cfacts = base_case() + [f("l2", "lab.hemoglobin_g_dl", 7.1)]
        conflicted = run(ENC, cfacts)
        with self.assertRaises(ValueError):
            approve(conflicted["document"], cfacts, self.doc_user, self.rec, self.reg, self.audit, True,
                    conflicted["verification"]["major_issue_keys"])
        with self.assertRaises(ValueError):  # major issues must be acknowledged
            approve(out["document"], base_case(), self.doc_user, self.rec, self.reg, self.audit, True)
        self.assertIn("approval_refused", [e["action"] for e in self.audit.entries()])
