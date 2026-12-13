"""Synthetic BUILD source intake. No provider calls, OCR, upload API or clinical release.

Image anchors use encoded original pixel orientation. PDF anchors use the displayed
(rotated CropBox) page, normalized top-left coordinates. Rendered pixels are not
the PDF byte stream; never substitute derivative hashes for the original digest.
"""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import re
import os
from dsa.access_control import require
from dsa.image_preparation import prepare

MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_PDF_BYTES = 24 * 1024 * 1024
MAX_PAGES = 20
MAX_DERIVATIVES = 48 * 1024 * 1024
PDF_EDGE = 1800
MEDIA = {"image/jpeg":"JPEG", "image/png":"PNG", "image/webp":"WEBP", "application/pdf":"PDF"}

@dataclass(frozen=True)
class Page:
    number: int
    derivative: bytes
    derivative_sha256: str
    width: int
    height: int
    original_width: int
    original_height: int
    orientation: int
    warnings: tuple

@dataclass(frozen=True)
class Source:
    institution: str
    encounter: str
    sha256: str
    media_type: str
    original: bytes
    pages: tuple
    status: str = "REVIEW_REQUIRED"
    final_export_allowed: bool = False

def _page(raw, number):
    p = prepare(raw)
    return Page(number,p["derivative"],p["derivative_sha256"],p["width"],p["height"],
                p["original_width"],p["original_height"],p["orientation"],tuple(p["warnings"]))

def _run(args):
    # Fixed arguments, private temp dir, no shell, no patient text in exception.
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=15, check=True, env={**os.environ,"LC_ALL":"C"})
        if len(p.stdout) > 65536:
            raise ValueError("PDF_METADATA_LIMIT")
        return p.stdout.decode("utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise RuntimeError("PDF_RENDERER_UNAVAILABLE") from exc
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise ValueError("PDF_UNREADABLE_OR_RENDER_FAILED") from exc

def _pdf(raw):
    if not raw.startswith(b"%PDF-"):
        raise ValueError("PDF_SIGNATURE_MISMATCH")
    with TemporaryDirectory(prefix="lumina-source-") as temp:
        source=Path(temp)/"source.pdf"
        source.write_bytes(raw)
        info=_run(["pdfinfo",str(source)])
        n=re.search(r"^Pages:\s+(\d+)\s*$",info,re.M)
        encrypted=re.search(r"^Encrypted:\s+no\s*$",info,re.M)
        if not n or not encrypted or not 1 <= int(n.group(1)) <= MAX_PAGES:
            raise ValueError("PDF_PAGE_LIMIT_OR_ENCRYPTED")
        pages=[]
        total=0
        for i in range(1,int(n.group(1))+1):
            prefix=Path(temp)/"page"
            output=prefix.with_suffix(".png")
            _run(["pdftoppm","-f",str(i),"-l",str(i),"-cropbox","-scale-to",str(PDF_EDGE),
                  "-png","-singlefile",str(source),str(prefix)])
            with output.open("rb") as fp:
                data=fp.read(MAX_IMAGE_BYTES+1)
            output.unlink()
            page=_page(data,i)
            total+=len(page.derivative)
            if total>MAX_DERIVATIVES:
                raise ValueError("DERIVATIVE_BUDGET")
            pages.append(page)
        return tuple(pages)

def ingest_source(principal, record, registry, raw, media_type):
    require(principal,"verify_fact",record,registry)
    if not isinstance(raw,bytes) or not raw or not isinstance(media_type,str) or media_type not in MEDIA:
        raise ValueError("UNSUPPORTED_SOURCE")
    if len(raw) > (MAX_PDF_BYTES if media_type=="application/pdf" else MAX_IMAGE_BYTES):
        raise ValueError("SOURCE_BYTE_LIMIT")
    if media_type=="application/pdf":
        pages=_pdf(raw)
    else:
        from PIL import Image
        from io import BytesIO
        try:
            with Image.open(BytesIO(raw)) as im:
                if im.format != MEDIA[media_type]:
                    raise ValueError("IMAGE_SIGNATURE_MISMATCH")
            pages=(_page(raw,1),)
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError("IMAGE_UNREADABLE") from exc
    return Source(record.institution,record.encounter,sha256(raw).hexdigest(),media_type,raw,pages)

def _inverse(x,y,o):
    return {1:(x,y),2:(1-x,y),3:(1-x,1-y),4:(x,1-y),
            5:(y,x),6:(y,1-x),7:(1-y,1-x),8:(1-y,x)}[o]

def evidence_anchor(principal, record, registry, source, *, page, derivative_sha256, bbox):
    require(principal,"view",record,registry)
    if not isinstance(source,Source) or (source.institution,source.encounter)!=(record.institution,record.encounter):
        raise PermissionError("SOURCE_SCOPE_MISMATCH")
    if type(page) is not int or not 1 <= page <= len(source.pages):
        raise ValueError("PAGE_OUTSIDE_SOURCE")
    p=source.pages[page-1]
    if derivative_sha256!=p.derivative_sha256:
        raise ValueError("DERIVATIVE_HASH_MISMATCH")
    if not isinstance(bbox,(list,tuple)) or len(bbox)!=4 or any(
        type(v) not in (int,float) or not 0<=v<=1 for v in bbox):
        raise ValueError("INVALID_BBOX")
    l,t,r,b=bbox
    if not l<r or not t<b:
        raise ValueError("DEGENERATE_BBOX")
    corners=[_inverse(x,y,p.orientation) for x in (l,r) for y in (t,b)]
    xs,ys=zip(*corners)
    return {"page":page,"bbox":[min(xs),min(ys),max(xs),max(ys)],"source_sha256":source.sha256}
