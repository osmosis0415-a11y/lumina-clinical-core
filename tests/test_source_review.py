import tempfile
import unittest
from pathlib import Path
from copy import deepcopy
from dsa.access_control import EncounterRecord,SessionRegistry
from dsa.source_ingestion import ingest_source
from dsa.multimodal_extraction import MultimodalAdapter
from contracts.ai_gateway_v1 import AIRequest,Scope
from dsa.persistent_records import PersistentEncounterStore
from dsa.evidence_ledger import Fact
from test_source_ingestion import photo,pdf
from test_multimodal_extraction import response

class PreparedReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg=SessionRegistry()
        self.rec=EncounterRecord("case","hospital",{"res"})
        self.res=self.reg.start("res","hospital",{"resident"})
        self.path=Path(self.tmp.name)/"records.sqlite"
        self.store=self.open()

    def open(self):
        return PersistentEncounterStore(self.path,self.rec,self.reg)

    def source(self,multi=True,fn=response):
        s=ingest_source(self.res,self.rec,self.reg,pdf() if multi else photo(6),
                        "application/pdf" if multi else "image/jpeg")
        req=AIRequest(Scope("hospital","case"),"job",s.sha256,len(s.pages),500,"key")
        return s,MultimodalAdapter(fn)(req,"mock-v1",s)["evidence"]

    def review(self,s,e):
        return self.store.review_prepared_source(self.res,s,e)

    def promote(self,s,e,index=0,**kw):
        opts=dict(expected_head=self.store.head(self.res),expected_review_digest=self.review(s,e)["review_digest"],
                  confirmed_pages=list(range(1,len(s.pages)+1)),attest_read_source=True,
                  fact_id="hb",field="lab.hemoglobin",value={"value":9.4,"unit":"g/dL"},
                  clinical_date=None,assertion="present")
        opts.update(kw)
        return self.store.promote_reviewed_source(self.res,s,e,index,**opts)

    def test_repeated_field_on_distinct_pages_is_preserved(self):
        s,e=self.source()
        e["extraction"]["candidates"][1].update(field="lab.hemoglobin",transcription="10.1 g/dL")
        r=self.review(s,e)
        self.assertEqual([x["page"] for x in r["candidates"]],[1,2])
        self.assertTrue(all(not x["flags"] for x in r["candidates"]))
        self.promote(s,e)
        self.promote(s,e,1,fact_id="hb2",value={"value":10.1,"unit":"g/dL"})
        self.assertEqual([f.page for f in self.open().facts(self.res)],[1,2])

    def test_wrong_identity_on_second_page_blocks_whole_document(self):
        self.store.add_fact(self.res,Fact("id","case","patient.uhid","SYN-A","fixture",1,"header",None))
        s,e=self.source()
        e["extraction"]["candidates"][1].update(field="patient.uhid",transcription="SYN-B")
        r=self.review(s,e)
        self.assertEqual(r["document_status"],"QUARANTINED")
        self.assertIn("WRONG_PATIENT_PAGE:2",r["document_reasons"])
        with self.assertRaises(PermissionError):self.promote(s,e)

    def test_inconsistent_identity_without_known_fact(self):
        s,e=self.source()
        for row,v in zip(e["extraction"]["candidates"],["SYN-A","SYN-B"]):
            row.update(field="patient.uhid",transcription=v)
        self.assertEqual(self.review(s,e)["document_status"],"QUARANTINED")

    def test_exact_duplicates_and_location_conflict(self):
        s,e=self.source(False)
        e["extraction"]["candidates"].append(deepcopy(e["extraction"]["candidates"][0]))
        e["anchors"].append(deepcopy(e["anchors"][0]))
        self.assertIn("EXACT_DUPLICATE_CANDIDATE",self.review(s,e)["candidates"][1]["flags"])
        with self.assertRaises(PermissionError): self.promote(s,e,1)
        e["extraction"]["candidates"][1]["transcription"]="7.1 g/dL"
        self.assertTrue(all("CONFLICTING_SAME_LOCATION" in x["flags"] for x in self.review(s,e)["candidates"]))

    def test_duplicate_promotion_survives_restart(self):
        s,e=self.source(False)
        r=self.review(s,e)
        f=self.promote(s,e)
        self.assertEqual(f.verified_by,"res")
        self.store=self.open()
        self.assertIn("ALREADY_PROMOTED_LOCATION",self.review(s,e)["candidates"][0]["flags"])
        with self.assertRaises(PermissionError):self.promote(s,e,fact_id="another")
        with self.assertRaises(ValueError):self.promote(s,e,fact_id="another",expected_review_digest=r["review_digest"])
        self.assertEqual(len(self.store.facts(self.res)),1)

    def test_all_pages_and_uncertainty_require_explicit_review(self):
        s,e=self.source()
        for kw in [dict(confirmed_pages=[1]),dict(attest_read_source=False),dict(acknowledge_uncertainty=False)]:
            with self.assertRaises(ValueError):self.promote(s,e,1,**kw)
        self.promote(s,e,1,acknowledge_uncertainty=True,field="medication.demo",
                     value="[unreadable]",assertion="uncertain")
        self.assertEqual(self.store.facts(self.res)[0].assertion,"uncertain")

    def test_geometry_round_trip_and_bad_binding(self):
        s,e=self.source(False)
        for a,b in zip(self.review(s,e)["candidates"][0]["display_boxes"][0],[.1,.2,.3,.4]):
            self.assertAlmostEqual(a,b)
        bad=deepcopy(e)
        bad["extraction"]["source_sha256"]="b"*64
        bad["anchors"][0][0]["source_sha256"]="b"*64
        with self.assertRaises(PermissionError): self.review(s,bad)
        s,e=self.source()
        e["extraction"]["candidates"].pop()
        e["anchors"].pop()
        with self.assertRaises(ValueError): self.review(s,e)

    def test_stale_revision_and_foreign_session(self):
        s,e=self.source(False)
        with self.assertRaises(ValueError):self.promote(s,e,expected_head=999)
        foreign=self.reg.start("x","other",{"resident"})
        with self.assertRaises(PermissionError):self.store.review_prepared_source(foreign,s,e)
