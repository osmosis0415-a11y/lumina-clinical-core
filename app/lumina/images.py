"""Photo handling: everything uploaded is decoded and redrawn, so metadata and hidden content are dropped."""
import io

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 64_000_000
MAX_BYTES, EDGE = 12 * 1024 * 1024, 2576
STRIPS = {1: (0, .4), 2: (.3, .7), 3: (.6, 1)}


class BadImage(ValueError):
    pass


def _jpeg(im, quality=88):
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return out.getvalue()


def clean(data: bytes):
    if len(data) > MAX_BYTES:
        raise BadImage("This photo is over 12 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > Image.MAX_IMAGE_PIXELS:
                raise BadImage("This photo is too large.")
            im = ImageOps.exif_transpose(im).convert("RGB")
    except BadImage:
        raise
    except Exception as exc:
        raise BadImage("This file is not a JPEG, PNG or WebP photo.") from exc
    if min(im.size) < 400:
        raise BadImage("This photo is too small to read. Take it again, closer.")
    im.thumbnail((EDGE, EDGE), Image.LANCZOS)
    return _jpeg(im), im.width, im.height


def strip(jpeg: bytes, part: int):
    if part not in STRIPS:
        return jpeg
    with Image.open(io.BytesIO(jpeg)) as im:
        a, b = STRIPS[part]
        return _jpeg(im.crop((0, int(im.height * a), im.width, int(im.height * b))), 90)
