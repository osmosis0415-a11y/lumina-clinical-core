"""Synthetic longitudinal integration: not clinical validation or treatment guidance."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta
from dataclasses import replace

from synthetic_cases import CASES, INST
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore

class LongitudinalTests(unittest.TestCase):
    def simulate(self,key,days):
        case=CASES[key]()
        enc=case["encounter"]
        exp=case["expected"]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"clinical.sqlite"
            reg=SessionRegistry()
            record=EncounterRecord(enc,INST,{"res","doc","audit"})
            res=reg.start("res",INST,{"resident"})
            doc=reg.start("doc",INST,{"treating_clinician"})
            auditor=reg.start("audit",INST,{"auditor"})
            def reopen():
                return PersistentEncounterStore(path,record,reg,audit_key=b"synthetic-fixture-key-not-secret-123")
            store=reopen()
            start=date.fromisoformat(exp["admission"])
            facts=case["facts"]
            # Admit, then ingest every day in chronological order. Unknown-date
            # records stay undated and are entered at the end.
            for day in range(days):
                iso=(start+timedelta(days=day)).isoformat()
                for f in facts:
                    if f.clinical_date==iso:
                        store.add_fact(res,f)
                sha=hashlib.sha256((enc+iso).encode()).hexdigest()
                # One synthetic anchored daily source, using normal promotion path.
                evidence={"version":2,"anchors":[[{"page":1,"bbox":[0,0,1,1],"source_sha256":sha}]],
                    "extraction":{"source_sha256":sha,"encounter_id":enc,"candidates":[
                    {"field":"daily review","transcription":"Daily chart reviewed","region":"daily note",
                     "date_as_written":iso,"status":"UNVERIFIED"}]}}
                store.promote_candidate_evidence(res,evidence,0,page_count=1,
                    fact_id="daily-"+str(day),field="progress.daily_review",value="Daily chart reviewed",
                    clinical_date=iso,assertion="present")
                if day==days//2:
                    before=store.head(res)
                    store=reopen()
                    self.assertEqual(store.head(res),before)
            for f in facts:
                if f.clinical_date is None:
                    store.add_fact(res,f)
            tl=store.timeline(res)
            self.assertEqual(len(tl["dated"]),days)
            self.assertEqual(tl["admission_date"],exp["admission"])
            self.assertEqual(tl["discharge_date"],exp["discharge"])
            review=store.clinical_review(res)
            self.assertEqual({m["drug"] for m in review["medications"] if m["discharge_entries"]},exp["discharge_meds"])
            self.assertTrue(exp["rows"] <= {r["analyte"] for r in review["investigations"]["rows"]})
            v=store.draft(res,department=exp["department"])
            readiness=store.discharge_readiness(res)
            self.assertEqual(set(readiness["missing_essential"]),exp["missing_essential"])
            self.assertFalse(readiness["clinical_discharge_authorized"])
            with self.assertRaises(ValueError):
                store.approve(doc,v["version"],v["verification"]["major_issue_keys"],True)
            self.assertEqual(reopen().audit_entries(auditor)[-1]["action"],"approval_refused")
            # Explicit fixture-defined transcription corrections. Never choose by
            # numeric magnitude; these are predefined synthetic misread entries.
            wrong=[f.id for f in facts if
                (key=="A" and f.field=="lab.potassium" and f.value["value"]==5.8)
                or (key=="C" and f.field=="lab.potassium" and f.value["value"]==6.1)
                or (key=="C" and f.field=="medication.meropenem" and f.value.get("dose")=="500")
                or (key=="B" and f.field=="procedure.lscs" and f.clinical_date=="2026-04-03")]
            for fid in wrong:
                store.retract_fact(res,fid,"Synthetic source adjudication: designated fixture misread")
            # B has deliberately absent advice and follow-up. Do not generate them.
            v2=store.draft(res,department=exp["department"])
            self.assertEqual(store.discharge_readiness(res)["conflicts"],[])
            self.assertFalse(v2["verification"]["final_export_allowed"])
            if key=="B":
                with self.assertRaises(ValueError):
                    store.approve(doc,v2["version"],v2["verification"]["major_issue_keys"],True)
            else:
                self.assertEqual(v2["verification"]["critical_count"],0,v2["verification"]["issues"])
                approval=store.approve(doc,v2["version"],v2["verification"]["major_issue_keys"],True)
                self.assertFalse(approval["final_export_allowed"])
                self.assertEqual(reopen().approvals(res)[-1]["document_hash"],v2["document"]["document_hash"])
            self.assertEqual(reopen().versions(res)[-1]["version"],2)
            self.assertTrue(all("Synthetic source adjudication" not in str(e) for e in reopen().audit_entries(auditor)))
            print("B03 longitudinal",key,"days",days,"facts",len(store.facts(res)),
                  "claims",len(v2["document"]["claims"]),"critical",v2["verification"]["critical_count"],
                  "approvals",len(store.approvals(res)),"database_bytes",path.stat().st_size)

    def test_7_day(self): self.simulate("A",7)
    def test_14_day(self): self.simulate("B",14)
    def test_30_day(self): self.simulate("C",30)
