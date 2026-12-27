"""Photo handling: everything uploaded is decoded and redrawn, so metadata and hidden content are dropped."""
import io

from PIL import Image, ImageFilter, ImageMath, ImageOps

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


def even(jpeg: bytes):
    """The same picture with shadows lifted: each spot is divided by the brightness of the paper around it."""
    with Image.open(io.BytesIO(jpeg)) as im:
        im = im.convert("RGB")
    small = im.convert("L").resize((max(8, im.width // 16), max(8, im.height // 16)), Image.BOX)
    paper = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)).resize(im.size, Image.BILINEAR)
    lift = lambda band: ImageMath.lambda_eval(
        lambda a: a["convert"](a["min"](a["b"] * 240 / a["max"](a["p"], 45), 255), "L"), b=band, p=paper)
    return _jpeg(Image.merge("RGB", [lift(b) for b in im.split()]), 90)
