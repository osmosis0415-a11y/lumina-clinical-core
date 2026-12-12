# Local clinical intelligence — experimental branch

Synthetic or properly de-identified data only. No clinical release. Existing main deployment is unchanged.

## Development setup
Python 3.10+; install Ollama separately, obtain a compatible local vision model (default candidate qwen3-vl:8b), and run the local service on loopback. Disable cloud model use and external forwarding; inspect the runtime configuration. The adapter is not a complete OCR pipeline and has not been benchmarked.

Run targeted unit tests from repository root:
```sh
python -m unittest discover -s tests -p test_evidence_ledger.py
python -m unittest discover -s tests -p test_local_vision.py
```

Try a synthetic image:
```python
from dsa.local_vision import extract_page
print(extract_page("synthetic.jpg"))
```

## Next integration steps
- Batch capture with file hashes and encounter association verified before extraction.
- Image preprocessing and crop coordinates; independent printed/table OCR.
- Candidate review UI; preserve source image and verbatim text; never infer missing dates.
- Reconcile verified facts into chronological events and generate section-specific narrative with evidence IDs.
- Independent validation and clinician authorization bound to immutable document version.
- Single Firebase Auth session; server-side role and encounter checks; clinical files stay on authorized encrypted local server.
- Correction dataset opt-in, de-identification, evaluation and model rollback.
- Exact department templates and LuminaDox editing; no final export until integration gates pass.
- Do not deploy or merge without review, security testing and approval.

No patient images, credentials or model weights belong in Git.
