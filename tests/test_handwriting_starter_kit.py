"""Verify that offline handwriting starter resources stay linked and non-clinical."""
import json
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL_DIR = ROOT / "docs" / "tools"


class _Links(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.hrefs = {}
        self.resources = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "href" in attrs:
            self.hrefs[attrs["href"]] = attrs
        if "src" in attrs:
            self.resources.append(attrs["src"])


class HandwritingStarterKitTests(unittest.TestCase):
    def test_local_navigation_and_downloads(self):
        landing = _Links(TOOL_DIR / "handwriting-collection.html")
        self.assertEqual(landing.resources, [])
        self.assertEqual(set(landing.hrefs), {
            "Lumina_Handwriting_Sample_Sheets.pdf", "Lumina_Handwriting_Labels.json",
            "handwriting-annotator.html",
        })
        for filename in landing.hrefs:
            self.assertTrue((TOOL_DIR / filename).is_file(), filename)
        for filename in ("Lumina_Handwriting_Sample_Sheets.pdf", "Lumina_Handwriting_Labels.json"):
            self.assertIn("download", landing.hrefs[filename])
        annotator = _Links(TOOL_DIR / "handwriting-annotator.html")
        self.assertIn("handwriting-collection.html", annotator.hrefs)
        self.assertNotIn("Lumina_Handwriting_Labels.json", annotator.hrefs)

    def test_separate_empty_references(self):
        labels = json.loads((TOOL_DIR / "Lumina_Handwriting_Labels.json").read_text(encoding="utf-8"))
        self.assertEqual([v["row_id"] for v in labels["train"]], [f"T{i:02}" for i in range(1, 15)])
        self.assertEqual([v["section_id"] for v in labels["held_out_test"]], [f"E{i:02}" for i in range(1, 5)])
        self.assertTrue(all(v["literal_text"] is None for v in labels["train"] + labels["held_out_test"]))
        self.assertTrue(all(not v["printed_prompt"].strip() == "" for v in labels["train"]))
        self.assertEqual(labels["train_page_image"], "")
        self.assertEqual(labels["held_out_page_image"], "")

    def test_pdf_is_present(self):
        self.assertTrue((TOOL_DIR / "Lumina_Handwriting_Sample_Sheets.pdf").read_bytes().startswith(b"%PDF-"))
