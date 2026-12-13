"""Proposed evidence extension. Unverified only; not an authorization boundary."""
import math
import re
from contracts.extraction_v1 import validate

def validate_evidence(payload):
    if not isinstance(payload, dict) or set(payload) != {"version", "extraction", "anchors"} or payload["version"] != 2:
        raise ValueError("Invalid evidence envelope")
    extraction = validate(payload["extraction"])
    anchors = payload["anchors"]
    if not isinstance(anchors, list) or len(anchors) != len(extraction["candidates"]):
        raise ValueError("Each candidate requires an anchor list")
    for group in anchors:
        if not isinstance(group, list) or len(group) > 32:
            raise ValueError("Invalid anchors")
        for anchor in group:
            if not isinstance(anchor, dict) or set(anchor) != {"page", "bbox", "source_sha256"}:
                raise ValueError("Invalid anchor")
            if anchor["source_sha256"] != extraction["source_sha256"]:
                raise ValueError("Source mismatch")
            if type(anchor["page"]) is not int or not 1 <= anchor["page"] <= 10000:
                raise ValueError("Invalid page")
            box = anchor["bbox"]
            if not isinstance(box, list) or len(box) != 4 or any(type(n) not in (int,float) or not 0 <= n <= 1 for n in box):
                raise ValueError("Invalid normalized geometry")
            if not (box[0] < box[2] and box[1] < box[3]):
                raise ValueError("Degenerate geometry")
    return payload
