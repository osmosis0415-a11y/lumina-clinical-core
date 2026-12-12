import unittest
import json
from dsa.local_vision import parse_candidates

class VisionTests(unittest.TestCase):
    def test_model_cannot_verify(self):
        result=parse_candidates(json.dumps({"document_type":"lab","candidates":[
          {"field":"creatinine","transcription":"3.2","region":"row 2","date_as_written":"11/1","status":"VERIFIED"}]}))
        self.assertEqual(result["candidates"][0].status,"UNVERIFIED")
        self.assertFalse(result["final_export_allowed"])
    def test_bad_type(self):
        with self.assertRaises(ValueError):
            parse_candidates('{"document_type":"other","candidates":[]}')
    def test_missing_region(self):
        with self.assertRaises(ValueError):
            parse_candidates('{"document_type":"lab","candidates":[{"field":"Hb","transcription":"7","date_as_written":""}]}')
    def test_unreadable(self):
        r=parse_candidates('{"document_type":"lab","candidates":[{"field":"Hb","transcription":"[unreadable]","region":"row 1","date_as_written":""}]}')
        self.assertEqual(r["candidates"][0].transcription,"[unreadable]")
