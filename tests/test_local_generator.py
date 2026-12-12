"""Local generator adapter tests with a fake transport; no model or network used."""
import json
import unittest
from dsa.local_generator import make_ollama_generator
from dsa.clinical_engine import run
from test_clinical_engine import base_case, ENC


def fake(reply_claims, sink=None):
    def transport(url, body, timeout):
        if sink is not None:
            sink.append(body)
        payload = json.loads(body["messages"][1]["content"])
        claims = reply_claims(payload) if callable(reply_claims) else reply_claims
        return {"message": {"content": json.dumps({"claims": claims})}}
    return transport


class LocalGeneratorTests(unittest.TestCase):
    def test_rejects_non_loopback_and_cloud_models(self):
        with self.assertRaises(ValueError):
            make_ollama_generator(url="http://example.com:11434/api/chat")
        with self.assertRaises(ValueError):
            make_ollama_generator(url="https://127.0.0.1:11434/api/chat")
        with self.assertRaises(ValueError):
            make_ollama_generator(model="qwen3:8b-cloud")

    def test_echo_generator_passes_verifier(self):
        sent = []
        gen = make_ollama_generator(transport=fake(lambda p: p["items"], sent))
        out = run(ENC, base_case(), generator=gen)
        self.assertEqual(out["document"]["generator"], "local")
        self.assertEqual(out["verification"]["critical_count"], 0, out["verification"]["issues"])
        self.assertEqual(sent[0]["options"]["temperature"], 0)

    def test_hallucinating_model_is_caught(self):
        def lie(p):
            return [{"text": i["text"] + " Patient was transfused 2 units.", "evidence_ids": i["evidence_ids"]} for i in p["items"]]
        out = run(ENC, base_case(), generator=make_ollama_generator(transport=fake(lie)))
        types = {i["type"] for i in out["verification"]["issues"]}
        self.assertTrue({"UNSUPPORTED_TERM", "UNSUPPORTED_NUMBER"} <= types)
        self.assertFalse(out["verification"]["ready_for_clinician_review"])

    def test_out_of_section_citation_falls_back(self):
        gen = make_ollama_generator(transport=fake([{"text": "x", "evidence_ids": ["not-here"]}]))
        out = run(ENC, base_case(), generator=gen)
        self.assertEqual(out["document"]["generator"], "deterministic")
        self.assertEqual(out["generator_error"], "ValueError")

    def test_model_unavailable_falls_back(self):
        def down(url, body, timeout):
            raise OSError("connection refused")
        out = run(ENC, base_case(), generator=make_ollama_generator(transport=down))
        self.assertEqual(out["generator_error"], "OSError")
        self.assertEqual(out["verification"]["critical_count"], 0)
