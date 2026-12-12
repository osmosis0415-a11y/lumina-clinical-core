import unittest
from contracts.extraction_v1 import validate, wrap_local_output
from dsa.local_vision import Candidate
class ContractTests(unittest.TestCase):
    def payload(self):
        return wrap_local_output({"candidates":[Candidate("lab.hb","7","row 1","")],"final_export_allowed":False},original_bytes=b"synthetic",encounter_id="fictional")
    def test_wrap(self):
        p=self.payload()
        self.assertIsNone(p["candidates"][0]["date_as_written"])
        self.assertEqual(p["candidates"][0]["status"],"UNVERIFIED")
        self.assertEqual(len(p["source_sha256"]),64)
    def test_invalid_digest(self):
        p=self.payload();p["source_sha256"]+="\n"
        with self.assertRaises(ValueError): validate(p)
    def test_invalid_status(self):
        p=self.payload();p["candidates"][0]["status"]="VERIFIED"
        with self.assertRaises(ValueError): validate(p)
    def test_empty_identity(self):
        p=self.payload();p["encounter_id"]=" "
        with self.assertRaises(ValueError): validate(p)
    def test_unsafe_flag(self):
        with self.assertRaises(ValueError): wrap_local_output({"candidates":[],"final_export_allowed":True},original_bytes=b"x",encounter_id="fictional")
    def test_missing_region(self):
        with self.assertRaises(ValueError): wrap_local_output({"candidates":[{"field":"x","transcription":"x","date_as_written":None}],"final_export_allowed":False},original_bytes=b"x",encounter_id="fictional")
