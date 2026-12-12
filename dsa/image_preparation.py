"""Experimental local image preparation, preserving original bytes."""
from io import BytesIO
import hashlib

def prepare(raw, max_pixels=24_000_000):
    from PIL import Image, ImageOps, ImageStat
    if not isinstance(raw, bytes) or not raw or len(raw)>12*1024*1024:
        raise ValueError("Invalid image bytes")
    with Image.open(BytesIO(raw)) as source:
        if source.format not in {"JPEG","PNG","WEBP"}:
            raise ValueError("Unsupported format")
        if source.width*source.height>max_pixels:
            raise ValueError("Image exceeds pixel limit")
        if getattr(source,"n_frames",1)!=1:
            raise ValueError("Animated images unsupported")
        image=ImageOps.exif_transpose(source).convert("RGB")
    gray=ImageOps.grayscale(image)
    stats=ImageStat.Stat(gray)
    warnings=[]
    if min(image.size)<700: warnings.append("LOW_RESOLUTION")
    if stats.mean[0]<45: warnings.append("DARK_IMAGE")
    if stats.stddev[0]<12: warnings.append("LOW_CONTRAST")
    # Full-resolution derivative, no cropping or invented detail.
    enhanced=ImageOps.autocontrast(gray, cutoff=0)
    buf=BytesIO()
    enhanced.save(buf,format="PNG")
    derivative=buf.getvalue()
    return {"original_sha256":hashlib.sha256(raw).hexdigest(),
            "derivative_sha256":hashlib.sha256(derivative).hexdigest(),
            "derivative":derivative,"width":image.width,"height":image.height,
            "warnings":warnings,"transform":"exif_transpose_grayscale_autocontrast",
            "status":"REVIEW_REQUIRED"}
