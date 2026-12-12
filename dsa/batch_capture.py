"""Local experimental batch capture; no clinical authorization."""
from pathlib import Path
import hashlib
from dsa.local_vision import extract_page, MAX_IMAGE_BYTES

def process_batch(encounter, paths, extractor=extract_page):
    if not encounter or not isinstance(encounter,str):
        raise ValueError("Encounter required")
    paths=list(paths)
    if not paths or len(paths)>100:
        raise ValueError("Use batches of 1–100 images")
    pages=[]; seen=set()
    for path in paths:
        p=Path(path)
        with p.open("rb") as f:
            raw=f.read(MAX_IMAGE_BYTES+1)
        if not raw or len(raw)>MAX_IMAGE_BYTES:
            raise ValueError("Invalid image size")
        digest=hashlib.sha256(raw).hexdigest()
        if digest in seen:
            pages.append({"source":digest,"status":"EXACT_DUPLICATE"})
            continue
        seen.add(digest)
        try:
            result=extractor(p)
            with p.open("rb") as f:
                if hashlib.sha256(f.read(MAX_IMAGE_BYTES+1)).hexdigest()!=digest:
                    raise ValueError("Source changed")
            pages.append({"source":digest,"status":"IDENTITY_REVIEW_REQUIRED","extraction":result})
        except Exception:
            pages.append({"source":digest,"status":"EXTRACTION_FAILED"})
    return {"requested_encounter":encounter,"pages":pages,"final_export_allowed":False}
