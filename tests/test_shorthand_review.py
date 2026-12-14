import io
import unittest
from PIL import Image
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.shorthand_review import _hints,review_shorthand
from dsa.dual_extraction import build_transcript

class ShorthandTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("resident","demo",{"resident"})
        self.record=EncounterRecord("case","demo",{"resident"});self.counter=0
    def pair(self,texts):
        self.counter+=1;im=Image.new("RGB",(800,1000),"white");im.putpixel((self.counter,0),(0,0,0))
        buf=io.BytesIO();im.save(buf,format="PNG")
        s=ingest_source(self.user,self.record,self.reg,buf.getvalue(),"image/png")
        return s,{"version":2,"extraction":{"source_sha256":s.sha256,"encounter_id":"case",
            "candidates":[{"field":"progress.ocr_line","transcription":t,"region":"line","date_as_written":None,"status":"UNVERIFIED"} for t in texts]},
            "anchors":[[{"page":1,"source_sha256":s.sha256,"bbox":[.1,.05+i*.08,.9,.10+i*.08]}] for i in range(len(texts))]}
    def test_literal_spans_and_longest_match(self):
        text="k/c/o fictional condition; c/o discomfort; O/E"
        hints=_hints(text)
        self.assertEqual([h["literal"] for h in hints],["k/c/o","c/o","O/E"])
        for h in hints:self.assertEqual(text[h["start"]:h["end"]],h["literal"])
    def test_no_substring_or_unit_expansion(self):
        self.assertEqual(_hints("BROAD record 4.2 mmol/L"),[])
    def test_ambiguous_abbreviations(self):
        hints=_hints("NAD PR TLC OD HS")
        self.assertEqual(len(hints),5)
        self.assertTrue(all(len(h["candidate_meanings"])>1 for h in hints))
        self.assertTrue(all(h["status"]=="REVIEW_REQUIRED" for h in hints))
    def test_symbols_and_dose_sequence_never_resolved(self):
        hints=_hints("G3P1L1A1 ⊕ ⊖ ± 1-0-1 ↑ ↓")
        self.assertEqual(len(hints),7)
        self.assertTrue(all(not h["candidate_meanings"] for h in hints))
        self.assertIn("DOSE_OR_SEQUENCE_REVIEW",{h["category"] for h in hints})
        self.assertIn("OBSTETRIC_SCORE_REVIEW",{h["category"] for h in hints})
    def test_negation_scope_not_inferred(self):
        hints=_hints("No fever; medication held")
        self.assertEqual([h["literal"] for h in hints],["No","held"])
        self.assertTrue(all(h["category"]=="NEGATION_SCOPE" for h in hints))
        self.assertTrue(all(not h["candidate_meanings"] for h in hints))
    def test_transcript_preserved_and_review_only(self):
        p=self.pair(["POD 2","BP 110/70","NAD"])
        before=build_transcript(self.user,self.record,self.reg,[p])
        out=review_shorthand(self.user,self.record,self.reg,[p])
        self.assertEqual(before,build_transcript(self.user,self.record,self.reg,[p]))
        self.assertEqual(out["transcript_digest"],before["digest"])
        self.assertEqual(len(out["rows"]),3)
        self.assertEqual(out["rows"][0]["row_id"],before["rows"][0]["id"])
        for k in ("automatic_expansion","assertions_verified","promotion_allowed","final_export_allowed"):self.assertFalse(out[k])
    def test_unreadable_text_excluded(self):
        p=self.pair(["OD [unreadable]"])
        out=review_shorthand(self.user,self.record,self.reg,[p])
        self.assertEqual(out["rows"],[]);self.assertEqual(len(out["excluded_rows"]),1)
    def test_cross_patient_quarantine(self):
        a=self.pair(["UHID FICTION-X","NAD"]);b=self.pair(["UHID FICTION-Y","PR"])
        out=review_shorthand(self.user,self.record,self.reg,[a,b])
        self.assertEqual(out["status"],"QUARANTINED");self.assertEqual(out["rows"],[])
    def test_revoked_access(self):
        p=self.pair(["BP"]);self.reg.end(self.user)
        with self.assertRaises(PermissionError):review_shorthand(self.user,self.record,self.reg,[p])
