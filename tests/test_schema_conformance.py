"""Full-schema conformance: JSON Schema 2020-12 contracts vs the authoritative Python validators.

Needs the `jsonschema` package (not in the CI baseline; skipped there). Locally:
    python3 -m pip install jsonschema && python3 -m unittest tests.test_schema_conformance

Rules checked:
1. every schema is a valid 2020-12 schema;
2. the schema is NEVER stricter than Python (no input that Python accepts and the schema rejects);
3. every input the schema accepts but Python rejects is in KNOWN_GAPS with a reason; a new
   unlisted gap fails the test so contract drift is noticed.
"""
import copy
import json
import unittest
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
    HAVE_JSONSCHEMA = True
except ImportError:
    HAVE_JSONSCHEMA = False

from contracts.ai_gateway_v1 import AIRequest, BasicPolicy, Scope, validate_result
from contracts.evidence_v2 import validate_evidence
from contracts.extraction_v1 import validate as validate_extraction

try:
    from contracts.model_router_v1 import ModelManifest
except ImportError:
    ModelManifest = None
try:
    from contracts.draft_result_v1 import validate_draft_result
except ImportError:
    validate_draft_result = None

ROOT = Path(__file__).resolve().parents[1] / "contracts"
SHA = "a" * 64

# Accepted by schema, rejected by Python. Reason codes:
# CONTEXT  - needs the request/scope/other fields (not expressible in standalone JSON Schema)
# REPR     - JSON Schema numeric semantics (1.0 is an integer / equals const 1); Python is stricter
# REGEX    - "^...$" lets a trailing newline through in Python-based schema validators (ECMA-262 does not)
# GAP      - expressible in JSON Schema; reported to GPT for the schema owner to decide
KNOWN_GAPS = {
    ("evidence-v2", "anchors=[]"): "CONTEXT",                      # one anchor group per candidate
    ("evidence-v2", "anchors.0.0.bbox=[1,0,0,1]"): "CONTEXT",      # x0 < x1 ordering
    ("evidence-v2", "anchors.0.0.bbox=[0,0,0,1]"): "CONTEXT",      # degenerate box
    ("evidence-v2", "anchors.0.0.source_sha256=foreign"): "CONTEXT",
    ("ai-request-v1", "idempotency_key=k\\n"): "REGEX",
    ("ai-request-v1", "job_id=a\\n"): "REGEX",
    ("ai-result-v1", "tokens=101"): "CONTEXT",                     # <= request.max_tokens
    ("ai-result-v1", "job_id=other"): "CONTEXT",
    ("ai-result-v1", "model=other"): "CONTEXT",
    ("ai-result-v1", "evidence.anchors.0=[]"): "GAP",              # COMPLETED needs non-empty anchor groups
    ("ai-result-v1", "version=1.0"): "REPR",
    ("basic-policy-v1", "token_limit=1.0"): "REPR",
    ("draft-result-v1", "claims={}"): "GAP",                       # COMPLETED needs >= 1 claim
    ("draft-result-v1", "claims.course=[]"): "GAP",
    ("draft-result-v1", "claims.other=section"): "CONTEXT",        # sections come from the department profile
    ("draft-result-v1", "tokens=101"): "CONTEXT",
}


def _mutate(base, path, value):
    obj = copy.deepcopy(base)
    target = obj
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return obj


def _wire_request(w):
    if not isinstance(w, dict) or set(w) != {"version", "scope", "job_id", "source_sha256", "pages", "max_tokens",
                                             "idempotency_key"} or type(w["version"]) is not int or w["version"] != 1:
        raise ValueError("bad wire request")
    if not isinstance(w["scope"], dict) or set(w["scope"]) != {"institution", "encounter"}:
        raise ValueError("bad scope")
    return AIRequest(Scope(w["scope"]["institution"], w["scope"]["encounter"]), w["job_id"], w["source_sha256"],
                     w["pages"], w["max_tokens"], w["idempotency_key"])


def cases():
    ext = {"source_sha256": SHA, "encounter_id": "case", "candidates": [
        {"field": "f", "transcription": "t", "region": None, "date_as_written": None, "status": "UNVERIFIED"}]}
    ev = {"version": 2, "extraction": ext, "anchors": [[{"page": 1, "bbox": [0, 0, 1, 1], "source_sha256": SHA}]]}
    wire = {"version": 1, "scope": {"institution": "h", "encounter": "case"}, "job_id": "job", "source_sha256": SHA,
            "pages": 1, "max_tokens": 100, "idempotency_key": "k"}
    req = _wire_request(wire)
    res = {"version": 1, "job_id": "job", "model": "m", "state": "COMPLETED", "tokens": 20, "export_allowed": False,
           "evidence": ev}
    out = {
        "extraction-v1": (validate_extraction, ext, [
            ("source_sha256=upper", ("source_sha256",), "A" * 64), ("source_sha256=newline", ("source_sha256",), SHA + "\n"),
            ("encounter_id=blank", ("encounter_id",), " "), ("encounter_id=long", ("encounter_id",), "x" * 4001),
            ("field=blank", ("candidates", 0, "field"), " "), ("region=empty", ("candidates", 0, "region"), ""),
            ("status=VERIFIED", ("candidates", 0, "status"), "VERIFIED"),
            ("transcription=long", ("candidates", 0, "transcription"), "x" * 4001),
            ("candidates=501", ("candidates",), ext["candidates"] * 501), ("extra=1", ("extra",), 1)]),
        "evidence-v2": (validate_evidence, ev, [
            ("version=true", ("version",), True), ("anchors=[]", ("anchors",), []),
            ("anchors.0.0.page=true", ("anchors", 0, 0, "page"), True), ("anchors.0.0.page=0", ("anchors", 0, 0, "page"), 0),
            ("anchors.0.0.bbox=[1,0,0,1]", ("anchors", 0, 0, "bbox"), [1, 0, 0, 1]),
            ("anchors.0.0.bbox=[0,0,0,1]", ("anchors", 0, 0, "bbox"), [0, 0, 0, 1]),
            ("anchors.0.0.bbox=[0,0,2,1]", ("anchors", 0, 0, "bbox"), [0, 0, 2, 1]),
            ("anchors.0.0.source_sha256=foreign", ("anchors", 0, 0, "source_sha256"), "b" * 64),
            ("anchors.0=33", ("anchors", 0), ev["anchors"][0] * 33)]),
        "ai-request-v1": (_wire_request, wire, [
            ("pages=0", ("pages",), 0), ("pages=true", ("pages",), True), ("pages=101", ("pages",), 101),
            ("max_tokens=100001", ("max_tokens",), 100001), ("job_id=space", ("job_id",), "a b"),
            ("institution=empty", ("scope", "institution"), ""), ("version=2", ("version",), 2),
            ("idempotency_key=k\\n", ("idempotency_key",), "k\n"), ("job_id=a\\n", ("job_id",), "a\n")]),
        "ai-result-v1": (lambda o: validate_result(req, o, authorized_scope=req.scope, approved_model="m"), res, [
            ("tokens=true", ("tokens",), True), ("tokens=101", ("tokens",), 101), ("export=true", ("export_allowed",), True),
            ("state=FAILED+evidence", ("state",), "FAILED"), ("state=RUNNING", ("state",), "RUNNING"),
            ("job_id=other", ("job_id",), "other"), ("model=other", ("model",), "other"),
            ("evidence.anchors.0=[]", ("evidence", "anchors", 0), []), ("version=1.0", ("version",), 1.0)]),
        "basic-policy-v1": (lambda o: BasicPolicy(**o), {"page_limit": 1, "token_limit": 2, "budget_microunits": 3}, [
            ("page_limit=-1", ("page_limit",), -1), ("page_limit=true", ("page_limit",), True),
            ("budget=too_big", ("budget_microunits",), 10**12 + 1), ("token_limit=1.0", ("token_limit",), 1.0)]),
    }
    if ModelManifest is not None:
        man = {"provider": "p", "model": "m", "revision": "r", "media": ["image"], "max_pages": 1, "max_tokens": 1,
               "approved": True}
        out["model-manifest-v1"] = (lambda o: ModelManifest(**dict(o, media=tuple(o["media"]))), man, [
            ("media=[]", ("media",), []), ("media=dup", ("media",), ["image", "image"]), ("media=audio", ("media",), ["audio"]),
            ("approved=1", ("approved",), 1), ("max_pages=0", ("max_pages",), 0), ("revision=space", ("revision",), "r r")])
    if validate_draft_result is not None and (ROOT / "draft-result-v1.schema.json").exists():
        dr = {"version": 1, "job_id": "job", "model": "m", "state": "COMPLETED", "tokens": 20, "export_allowed": False,
              "claims": {"course": [{"text": "x", "evidence_ids": ["f1"]}]}}
        out["draft-result-v1"] = (
            lambda o: validate_draft_result(req, o, authorized_scope=req.scope, approved_model="m", sections=["course"]),
            dr, [("claims={}", ("claims",), {}), ("claims=null", ("claims",), None),
                 ("ids=[]", ("claims", "course", 0, "evidence_ids"), []),
                 ("ids=dup", ("claims", "course", 0, "evidence_ids"), ["f1", "f1"]),
                 ("text=blank", ("claims", "course", 0, "text"), " "), ("kind=conflict", ("claims", "course", 0, "kind"), "conflict"),
                 ("claims.other=section", ("claims", "other"), [{"text": "x", "evidence_ids": ["f1"]}]),
                 ("tokens=101", ("tokens",), 101), ("ids=space", ("claims", "course", 0, "evidence_ids"), ["a b"]),
                 ("claims.course=[]", ("claims", "course"), []),
                 ("abstained+claims", ("state",), "ABSTAINED")])
    return out


@unittest.skipUnless(HAVE_JSONSCHEMA, "jsonschema not installed (not in CI baseline)")
class SchemaConformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = {p.name[:-len(".schema.json")]: json.loads(p.read_text()) for p in ROOT.glob("*.schema.json")}
        cls.registry = Registry().with_resources(
            [(n + ".schema.json", Resource.from_contents(s, default_specification=DRAFT202012)) for n, s in cls.schemas.items()])

    def accepts(self, name, obj):
        return Draft202012Validator(self.schemas[name], registry=self.registry).is_valid(obj)

    def test_schemas_are_valid_2020_12(self):
        for name, schema in self.schemas.items():
            with self.subTest(name=name):
                Draft202012Validator.check_schema(schema)

    def test_schema_never_stricter_and_gaps_are_known(self):
        seen = set()
        for name, (python, base, mutations) in cases().items():
            rows = [("base", base)] + [(label, _mutate(base, path, value)) for label, path, value in mutations]
            for label, obj in rows:
                schema_ok = self.accepts(name, obj)
                try:
                    python(copy.deepcopy(obj))
                    python_ok = True
                except (ValueError, TypeError, KeyError):
                    python_ok = False
                with self.subTest(contract=name, case=label):
                    self.assertFalse(python_ok and not schema_ok, "schema stricter than the authoritative validator")
                    if schema_ok and not python_ok:
                        self.assertIn((name, label), KNOWN_GAPS, "new unlisted schema/validator gap")
                        seen.add((name, label))
        stale = {k for k in KNOWN_GAPS if k[0] in cases()} - seen
        self.assertEqual(stale, set(), "listed gaps no longer occur; update KNOWN_GAPS (schema may have been fixed)")
