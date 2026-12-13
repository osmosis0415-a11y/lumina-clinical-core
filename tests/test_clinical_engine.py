"""Synthetic tests for the Claude clinical backend. All data is fictional."""
import copy
import unittest
from dsa.evidence_ledger import Fact, assess, draft_packet
from dsa.fact_intake import validate_extraction, promote
from dsa.reconciliation import reconcile
from dsa.chronology import build_timeline
from dsa.narrative import draft, document_hash, NOT_DOCUMENTED, MISSING_ESSENTIAL, PLACEHOLDERS
from dsa.claim_verifier import verify
from dsa.clinical_engine import run

ENC = "synthetic-enc-1"
SHA = "a" * 64


def f(id, field, value, day="2026-01-02", assertion="present", enc=ENC, verified_by="dr-synthetic", inst="inst-a"):
    return Fact(id, enc, field, value, "synthetic-page", 1, "r1", day, verified_by, assertion, inst)


def base_case():
    return [
        f("e1", "encounter.admission_date", "2026-01-01", day=None),
        f("e2", "encounter.discharge_date", "2026-01-05", day=None),
        f("p1", "patient.sex", "female", day=None),
        f("d1", "diagnosis.primary", "Fictional condition A", day="2026-01-01"),
        f("h1", "history.fever_days", 3, day="2026-01-01"),
        f("x1", "exam.pedal_edema", "pedal edema", day="2026-01-01", assertion="absent"),
        f("l1", "lab.hemoglobin_g_dl", 9.4, day="2026-01-02"),
        f("m1", "medication.drug_alpha", {"action": "started", "dose": "500 mg"}, day="2026-01-01"),
        f("m2", "medication.drug_alpha", {"action": "discharge", "dose": "500 mg", "frequency": "BD"}, day=None),
    ]


class LedgerHardeningTests(unittest.TestCase):
    def test_unknown_date_allowed_not_inferred(self):
        self.assertIsNone(f("a", "lab.x", 1, day=None).clinical_date)

    def test_type_validation(self):
        with self.assertRaises(ValueError):
            Fact("a", ENC, "x", 1, "s", True, "r", None)
        with self.assertRaises(ValueError):
            Fact("a", ENC, "x", 1, "s", 1, "r", None, None)
        with self.assertRaises(ValueError):
            Fact("a", ENC, "x", 1, "s", 1, "r", None, "dr", "probably")

    def test_cross_institution(self):
        flags = assess(ENC, [f("a", "lab.x", 1), f("b", "lab.x", 1, inst="inst-b")], institution="inst-a")
        self.assertIn(("CROSS_INSTITUTION", "b"), flags)

    def test_negation_conflict_same_day(self):
        flags = assess(ENC, [f("a", "exam.edema", "edema"), f("b", "exam.edema", "edema", assertion="absent")])
        self.assertIn(("CONFLICT", "exam.edema@2026-01-02"), flags)

    def test_packet_marks_unverified_and_duplicates_unusable(self):
        p = draft_packet(ENC, [f("a", "lab.x", 1), f("a", "lab.x", 2), f("b", "lab.y", 1, verified_by="")])
        self.assertEqual(p["verified_fact_ids"], [])
        self.assertTrue(p["blocking"])


class IntakeTests(unittest.TestCase):
    def extraction(self, region="row 2"):
        return {"source_sha256": SHA, "encounter_id": ENC, "candidates": [
            {"field": "creatinine", "transcription": "3.2", "region": region, "date_as_written": "2/1", "status": "UNVERIFIED"}]}

    def test_contract_rejects_verified_candidates(self):
        e = self.extraction(); e["candidates"][0]["status"] = "VERIFIED"
        with self.assertRaises(ValueError):
            validate_extraction(e)

    def test_promote_requires_reviewer_and_matching_encounter(self):
        kw = dict(fact_id="c1", page=1, field="lab.creatinine", value=3.2, clinical_date=None, assertion="present")
        with self.assertRaises(ValueError):
            promote(self.extraction(), 0, confirmed_encounter=ENC, verified_by=" ", **kw)
        with self.assertRaises(ValueError):
            promote(self.extraction(), 0, confirmed_encounter="other", verified_by="dr", **kw)
        fact = promote(self.extraction(), 0, confirmed_encounter=ENC, verified_by="dr", **kw)
        self.assertEqual(fact.verbatim, "3.2")
        self.assertEqual(fact.source, "sha256:" + SHA)
        self.assertIsNone(fact.clinical_date)

    def test_null_region_needs_reviewer_region(self):
        kw = dict(fact_id="c1", confirmed_encounter=ENC, verified_by="dr", page=1,
                  field="lab.creatinine", value=3.2, clinical_date=None, assertion="present")
        with self.assertRaises(ValueError):
            promote(self.extraction(region=None), 0, **kw)
        self.assertEqual(promote(self.extraction(region=None), 0, region="row 4", **kw).region, "row 4")


class ReconciliationTests(unittest.TestCase):
    def test_invariant_conflict_preserved_not_resolved(self):
        r = reconcile(ENC, [f("a", "patient.sex", "male", day=None), f("b", "patient.sex", "female", day=None)])
        obs = r["observations"][0]
        self.assertEqual(obs["status"], "CONFLICT")
        self.assertEqual({v["value"] for v in obs["values"]}, {"male", "female"})
        self.assertTrue(r["blocking"])

    def test_same_day_serial_values_need_review(self):
        r = reconcile(ENC, [f("a", "lab.k", 3.1), f("b", "lab.k", 5.9)])
        self.assertEqual(r["observations"][0]["status"], "MULTIPLE_VALUES")

    def test_case_whitespace_agreement_keeps_originals(self):
        r = reconcile(ENC, [f("a", "diagnosis.primary", "Condition  A"), f("b", "diagnosis.primary", "condition a")])
        self.assertEqual(r["observations"][0]["status"], "CONSISTENT")
        self.assertEqual(r["observations"][0]["evidence_ids"], ["a", "b"])

    def test_unverified_and_other_patient_excluded(self):
        r = reconcile(ENC, [f("a", "lab.x", 1, verified_by=""), f("b", "lab.x", 1, enc="other")])
        self.assertEqual(r["observations"], [])
        self.assertEqual({e["id"] for e in r["excluded"]}, {"a", "b"})

    def test_medication_discharged_after_stop(self):
        r = reconcile(ENC, [f("a", "medication.drug_beta", {"action": "stopped"}, day="2026-01-02"),
                            f("b", "medication.drug_beta", {"action": "discharge"}, day=None)])
        self.assertIn(("MED_DISCHARGE_AFTER_DISCONTINUATION", "drug beta"), r["flags"])


class ChronologyTests(unittest.TestCase):
    def test_order_undated_and_window(self):
        facts = base_case() + [f("l0", "lab.wbc", 11000, day="2025-12-30"), f("u1", "history.allergy", "none known", day=None)]
        t = build_timeline(reconcile(ENC, facts))
        dates = [d["date"] for d in t["dated"]]
        self.assertEqual(dates, sorted(dates))
        self.assertIn(("OUTSIDE_ENCOUNTER_WINDOW", "lab.wbc@2025-12-30"), t["flags"])
        self.assertIn("history.allergy", [o["field"] for o in t["undated"]])

    def test_discharge_before_admission(self):
        t = build_timeline(reconcile(ENC, [f("a", "encounter.admission_date", "2026-01-05", day=None),
                                           f("b", "encounter.discharge_date", "2026-01-01", day=None)]))
        self.assertIn(("DISCHARGE_BEFORE_ADMISSION", None), t["flags"])


class NarrativeAndVerifierTests(unittest.TestCase):
    def test_clean_case_ready_for_review_but_not_exportable(self):
        out = run(ENC, base_case(), institution="inst-a")
        v = out["verification"]
        self.assertEqual(v["critical_count"], 0, v["issues"])
        self.assertTrue(v["ready_for_clinician_review"])
        self.assertFalse(out["final_export_allowed"])
        self.assertTrue(v["clinician_approval_required"])
        self.assertIn("No pedal edema", out["preview"])
        self.assertIn("drug alpha", out["preview"])
        for c in out["document"]["claims"]:
            self.assertTrue(c["evidence_ids"] or c["text"] in PLACEHOLDERS)

    def test_no_follow_up_invented(self):
        claims = run(ENC, base_case())["document"]["claims"]
        self.assertEqual([c["text"] for c in claims if c["section"] == "follow_up"], [MISSING_ESSENTIAL])

    def test_conflict_rendered_with_all_sources(self):
        facts = base_case() + [f("l2", "lab.hemoglobin_g_dl", 7.1, day="2026-01-02")]
        out = run(ENC, facts)
        conflicts = [c for c in out["document"]["claims"] if c["kind"] == "conflict"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(set(conflicts[0]["evidence_ids"]), {"l1", "l2"})
        self.assertEqual(out["verification"]["unresolved_conflicts"], 1)

    def _verify_generated(self, generated):
        facts = base_case()
        r = reconcile(ENC, facts)
        doc = draft(r, None, generator=lambda section, items: generated.get(section, items and [
            {"text": i["text"], "evidence_ids": i["evidence_ids"], "kind": i["kind"]} for i in items]))
        return {i["type"] for i in verify(doc, facts, r)["issues"]}

    def test_fabricated_number_caught(self):
        self.assertIn("UNSUPPORTED_NUMBER", self._verify_generated(
            {"investigations": [{"text": "Hemoglobin 11.4 g/dL.", "evidence_ids": ["l1"]}]}))

    def test_date_digits_cannot_whitelist_numbers(self):
        self.assertIn("UNSUPPORTED_NUMBER", self._verify_generated(
            {"investigations": [{"text": "Hb 9.4 on 2/1/2026, transfused 2 units.", "evidence_ids": ["l1"]}]}))
        self.assertNotIn("UNSUPPORTED_NUMBER", self._verify_generated(
            {"investigations": [{"text": "Hb 9.4 g/dL on 02/01/2026.", "evidence_ids": ["l1"]}]}))

    def test_dropped_negation_caught(self):
        self.assertIn("NEGATION_DROPPED", self._verify_generated(
            {"examination": [{"text": "Pedal edema present.", "evidence_ids": ["x1"]}]}))

    def test_introduced_negation_caught(self):
        self.assertIn("NEGATION_INTRODUCED", self._verify_generated(
            {"diagnoses": [{"text": "Fictional condition A not confirmed.", "evidence_ids": ["d1"]}]}))

    def test_uncited_claim_and_unknown_evidence_caught(self):
        issues = self._verify_generated({"investigations": [{"text": "Improved.", "evidence_ids": []}],
                                         "diagnoses": [{"text": "Condition A.", "evidence_ids": ["zz"]}]})
        self.assertTrue({"NO_EVIDENCE", "UNKNOWN_EVIDENCE"} <= issues)

    def test_generator_cannot_emit_conflict_or_placeholder(self):
        r = reconcile(ENC, base_case())
        for kind in ("conflict", "missing"):
            with self.assertRaises(ValueError):
                draft(r, None, generator=lambda s, items: [{"text": "x", "evidence_ids": [], "kind": kind}])

    def test_kind_abuse_in_document_caught(self):
        facts = base_case(); r = reconcile(ENC, facts)
        doc = draft(r, None)
        doc["claims"] += [{"section": "hospital_course", "text": "Patient had sepsis.", "evidence_ids": [], "kind": "missing"},
                          {"section": "diagnoses", "text": "Condition B 42.", "evidence_ids": ["d1"], "kind": "conflict"}]
        doc["document_hash"] = document_hash(doc)
        types = {i["type"] for i in verify(doc, facts, r)["issues"]}
        self.assertTrue({"INVALID_PLACEHOLDER", "CONFLICT_CLAIM_INVALID", "UNSUPPORTED_NUMBER"} <= types)

    def test_new_event_without_numbers_caught(self):
        issues = self._verify_generated(
            {"investigations": [{"text": "Hemoglobin 9.4; patient was transfused.", "evidence_ids": ["l1"]}]})
        self.assertIn("UNSUPPORTED_TERM", issues)

    def test_faithful_paraphrase_passes(self):
        issues = self._verify_generated(
            {"investigations": [{"text": "Hemoglobin was 9.4 g/dL on 2026-01-02.", "evidence_ids": ["l1"]}]})
        self.assertFalse(issues & {"UNSUPPORTED_TERM", "UNSUPPORTED_NUMBER"}, issues)

    def test_entailment_hook(self):
        out = run(ENC, base_case(), entailment=lambda text, evidence: False)
        self.assertIn("NOT_ENTAILED", {i["type"] for i in out["verification"]["issues"]})
        out = run(ENC, base_case(), entailment=lambda text, evidence: True)
        self.assertEqual(out["verification"]["critical_count"], 0)

    def test_uncited_medication_mention_caught(self):
        self.assertIn("UNCITED_MEDICATION", self._verify_generated(
            {"diagnoses": [{"text": "Fictional condition A, on drug alpha.", "evidence_ids": ["d1"]}]}))

    def test_uncertainty_dropped(self):
        facts = base_case() + [f("d2", "diagnosis.secondary", "Condition C", assertion="uncertain", day="2026-01-01")]
        r = reconcile(ENC, facts)
        doc = draft(r, None, generator=lambda s, items: [
            {"text": "Condition C." if "d2" in i["evidence_ids"] else i["text"], "evidence_ids": i["evidence_ids"]} for i in items])
        self.assertIn("UNCERTAINTY_DROPPED", {i["type"] for i in verify(doc, facts, r)["issues"]})

    def test_tampering_and_evidence_change_detected(self):
        facts = base_case()
        out = run(ENC, facts)
        doc = copy.deepcopy(out["document"])
        doc["claims"][0]["text"] = "Edited after drafting."
        types = {i["type"] for i in verify(doc, facts, out["reconciliation"])["issues"]}
        self.assertIn("DOCUMENT_HASH_MISMATCH", types)
        changed = facts[:-1] + [f("m2", "medication.drug_alpha", {"action": "discharge", "dose": "1 g"}, day=None)]
        types = {i["type"] for i in verify(out["document"], changed, out["reconciliation"])["issues"]}
        self.assertIn("EVIDENCE_CHANGED", types)

    def test_cross_patient_input_flagged_critical(self):
        out = run(ENC, base_case() + [f("o1", "lab.hemoglobin_g_dl", 13.0, enc="other-patient")])
        self.assertNotIn("13.0", out["preview"])
        self.assertIn("LEDGER_CROSS_PATIENT", {i["type"] for i in out["verification"]["issues"]})
        self.assertFalse(out["verification"]["ready_for_clinician_review"])

    def test_document_hash_deterministic(self):
        a, b = run(ENC, base_case())["document"], run(ENC, base_case())["document"]
        self.assertEqual(a["document_hash"], b["document_hash"])
        self.assertEqual(document_hash(a), a["document_hash"])


if __name__ == "__main__":
    unittest.main()
