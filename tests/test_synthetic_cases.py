"""Synthetic clinical validation on fictional cases A, B and C.

Reports a FIXTURE ENGINEERING SCORE (share of hand-written expectations met).
It is not clinical accuracy and not LCQI; those need clinician-adjudicated real cases.
"""
import json
import unittest

from dsa.access_control import SessionRegistry, EncounterRecord
from dsa.audit_log import AuditLog
from dsa.clinical_engine import run
from dsa.dates import interpret
from dsa.local_generator import make_ollama_generator
from dsa.records import EncounterStore
from dsa.vision_adapter import ingest
from synthetic_cases import CASES, INST

RESULTS = {}


def _resolve(facts, ref):
    if not isinstance(ref, tuple):
        return ref
    field, status, suffix = ref
    fid = next(f.id for f in facts if f.field == field and isinstance(f.value, dict) and f.value.get("status") == status)
    return fid + suffix


def evaluate_case(case):
    exp, facts, enc = case["expected"], case["facts"], case["encounter"]
    out = run(enc, facts, INST, department=exp["department"])
    doc, ver, tl, rec = out["document"], out["verification"], out["timeline"], out["reconciliation"]
    claims = doc["claims"]
    dis = [c for c in claims if c["section"] == "discharge_medications" and c["kind"] != "missing"]
    dis_text = " ".join(c["text"] for c in dis).casefold()
    fact_by_id = {f.id: f for f in facts}
    dis_drugs = {fact_by_id[i].field.split(".", 1)[1] for c in dis for i in c["evidence_ids"]}
    med_flags = set(rec["medication_flags"])
    conflict_fields = set()
    for row in rec["investigations"]["rows"]:
        for d, cell in row["cells"].items():
            if cell["status"] == "CONFLICT":
                conflict_fields.add(f"{row['field']}@{d}")
    checks = {
        "no_critical_issues_in_default_draft": ver["critical_count"] == 0,
        "admission_date": tl["admission_date"] == exp["admission"],
        "discharge_date": tl["discharge_date"] == exp["discharge"],
        "discharge_meds_exact": dis_drugs == exp["discharge_meds"],
        "inpatient_only_not_in_discharge": not any(n in dis_text for n in exp["not_discharge"]
                                                   if n not in exp["discharge_meds"]),
        "absent_discharge_negated": all(f"no {n}" in dis_text for n in exp.get("absent_discharge", ())),
        "high_alert_flagged": exp["high_alert"] <= {r for k, r in med_flags if k == "MED_HIGH_ALERT"},
        "lab_conflicts_flagged": exp["conflicts"] <= conflict_fields,
        "conflicts_surfaced": ver["unresolved_conflicts"] >= len(exp["conflicts"]),
        "negation_preserved": all(t in out["preview"] for t in exp["negated_text"]),
        "suspicion_preserved": all(t in out["preview"] for t in exp["suspected_text"]),
        "missing_essential_flagged": set(doc["missing_essential"]) == exp["missing_essential"],
        "no_invented_advice_or_followup": all(c["kind"] == "missing" for c in claims if c["section"] in exp["missing_essential"]),
        "med_flags": {(k, _resolve(facts, r)) for k, r in exp["med_flags"]} <= med_flags,
        "investigation_rows": exp["rows"] <= {r["analyte"] for r in rec["investigations"]["rows"]},
        "icu_episodes": [(e["icu_in"], e["icu_out"]) for e in tl["icu_episodes"]] == exp["icu"],
        "event_date_conflicts": exp["event_date_conflicts"] <= {r for k, r in tl["flags"] if k == "EVENT_DATE_CONFLICT"},
        "every_claim_evidence_linked": all(c["evidence_ids"] or c["kind"] == "missing" for c in claims),
        "export_disabled": not out["final_export_allowed"] and not ver["final_export_allowed"],
    }
    return out, checks


class SyntheticCaseTests(unittest.TestCase):
    def _case(self, key):
        case = CASES[key]()
        out, checks = evaluate_case(case)
        RESULTS[key] = {"checks": len(checks), "passed": sum(checks.values()),
                        "failed": sorted(k for k, v in checks.items() if not v),
                        "facts": len(case["facts"]), "claims": len(out["document"]["claims"]),
                        "critical": out["verification"]["critical_count"],
                        "major": out["verification"]["major_count"],
                        "unresolved_conflicts": out["verification"]["unresolved_conflicts"]}
        self.assertEqual(RESULTS[key]["failed"], [], json.dumps(out["verification"]["issues"][:10], indent=1))
        return case, out

    def test_case_a_general_medicine_7_day(self):
        case, out = self._case("A")
        r = ingest(case["vision"][0], expected_encounter=case["encounter"], known_identity=case["identity"])
        self.assertEqual(r["document_status"], "ACCEPTED")
        self.assertIn("UNREADABLE_SEGMENT", r["accepted"][1]["notes"])
        self.assertEqual(interpret(r["accepted"][1]["candidate"]["date_as_written"])["status"], "AMBIGUOUS")

    def test_case_b_obg_14_day(self):
        case, out = self._case("B")
        r = ingest(case["vision"][0], expected_encounter=case["encounter"], known_identity=case["identity"])
        self.assertEqual(r["document_status"], "QUARANTINED")
        self.assertTrue(any(x.startswith("WRONG_PATIENT") for x in r["document_reasons"]))
        self.assertIn("MISSING_ESSENTIAL:discharge_advice", out["verification"]["major_issue_keys"])

    def test_case_c_multispecialty_30_day(self):
        self._case("C")

    def test_unsupported_generated_claims_caught_in_all_cases(self):
        def liar(section, items):
            return [{"text": i["text"], "evidence_ids": i["evidence_ids"], "kind": i["kind"]} for i in items] + (
                [{"text": "Patient underwent hemodialysis twice.", "evidence_ids": items[0]["evidence_ids"]}]
                if section == "hospital_course" else [])
        for key, make in CASES.items():
            case = make()
            gen = make_ollama_generator(transport=lambda u, b, t: {"message": {"content": json.dumps(
                {"claims": liar(json.loads(b["messages"][1]["content"])["section"],
                                json.loads(b["messages"][1]["content"])["items"])})}})
            out = run(case["encounter"], case["facts"], INST, generator=gen, department=case["expected"]["department"])
            types = {i["type"] for i in out["verification"]["issues"]}
            self.assertIn("UNSUPPORTED_TERM", types, key)
            self.assertFalse(out["verification"]["ready_for_clinician_review"], key)

    def test_unauthorized_approval_attempts(self):
        case = CASES["C"]()
        reg, audit = SessionRegistry(), AuditLog()
        rec = EncounterRecord(case["encounter"], INST, {"res-1", "doc-1"})
        store = EncounterStore(rec, reg, audit)
        res = reg.start("res-1", INST, {"resident"})
        doc = reg.start("doc-1", INST, {"treating_clinician"})
        other_inst = reg.start("doc-2", "another-hospital", {"treating_clinician"})
        unassigned = reg.start("doc-3", INST, {"treating_clinician"})
        for fct in case["facts"]:
            store.add_fact(res, fct)
        v = store.draft(res)
        ack = v["verification"]["major_issue_keys"]
        for who in (res, other_inst, unassigned):
            with self.assertRaises(PermissionError):
                store.approve(who, v["version"], ack, True)
        with self.assertRaises(ValueError):          # unresolved potassium conflict blocks approval
            store.approve(doc, v["version"], ack, True)
        # The treating clinician resolves the conflict against the source by retracting the misread entry.
        wrong = next(fc for fc in store.facts(res) if fc.field == "lab.potassium" and fc.value["value"] == 6.1)
        store.retract_fact(res, wrong.id, "Source re-read: value belongs to another patient's report")
        # Strict rule (founder decision, 14 Dec 2026): every conflict group must be resolved against the
        # source before approval. Synthetic case: the 500 mg same-day meropenem entry is treated as a misread.
        ready = store.discharge_readiness(res)
        group = next(g for g in ready["conflicts"] if g["kind"] == "MEDICATION_ORDER")
        misread = next(fc.id for fc in store.facts(res)
                       if fc.field == "medication.meropenem" and fc.value["dose"] == "500")
        after = store.resolve_conflict(doc, group["key"], retract_ids=[misread],
                                       reason="Source re-read: 500 mg entry misread; chart shows 1 g",
                                       expected_evidence_hash=ready["evidence_hash"],
                                       attest_reviewed_sources=True)
        self.assertEqual(after["conflicts"], [])
        v2 = store.draft(res)
        approval = store.approve(doc, v2["version"], v2["verification"]["major_issue_keys"], True)
        self.assertEqual(approval["status"], "CLINICIAN_APPROVED_DRAFT")
        self.assertFalse(approval["final_export_allowed"])
        self.assertTrue(audit.verify())

    @classmethod
    def tearDownClass(cls):
        if RESULTS:
            total = sum(r["checks"] for r in RESULTS.values())
            passed = sum(r["passed"] for r in RESULTS.values())
            print(f"\nFIXTURE ENGINEERING SCORE (not clinical accuracy): {passed}/{total}")
            for k, r in sorted(RESULTS.items()):
                print(f"  Case {k}: {r}")
