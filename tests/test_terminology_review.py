import unittest
from dsa.terminology_review import review_token
from dsa.correction_learning import digest

class TerminologyReviewTests(unittest.TestCase):
    def packet(self):
        p={"fictional_only":True,"development_only":True,"activation_allowed":False,
           "records":[{"writer":"w1","reference":[{"text":"erythema"}]}]}
        p["packet_digest"]=digest(p)
        return p

    def test_suggestion_preserves_original(self):
        r=review_token("erytema","dermatology")
        self.assertEqual(r["original"],"erytema")
        self.assertEqual(r["suggestions"][0]["term"],"erythema")
        self.assertFalse(r["automatic_replacement"])
        self.assertFalse(r["clinical_promotion"])

    def test_protected_inputs(self):
        for token in ("Hb 8.7","NIL","negative","no","mg/dL","BP","erythema"):
            self.assertEqual(review_token(token,"dermatology")["suggestions"],[])

    def test_specialty_scope(self):
        self.assertEqual(review_token("erytema","surgery")["suggestions"],[])

    def test_writer_isolation(self):
        p=self.packet()
        a=review_token("erytema","dermatology",writer="w1",correction_packet=p)
        b=review_token("erytema","dermatology",writer="w2",correction_packet=p)
        self.assertIn("writer_reference",a["suggestions"][0]["sources"])
        self.assertNotIn("writer_reference",b["suggestions"][0]["sources"])

    def test_tampered_packet(self):
        p=self.packet()
        p["records"][0]["writer"]="w2"
        with self.assertRaises(ValueError):
            review_token("erytema","dermatology",writer="w2",correction_packet=p)

    def test_no_inferred_pair(self):
        self.assertEqual(review_token("unrelated","dermatology",writer="w1",correction_packet=self.packet())["suggestions"],[])
