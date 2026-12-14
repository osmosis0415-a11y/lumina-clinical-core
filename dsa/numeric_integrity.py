"""Clinical numeric transcription checks, not medical range or dose advice."""
import re
from decimal import Decimal,InvalidOperation
from dsa.trocr_comparison import numeric_tokens
from dsa.vision_metrics import iou

# Deliberately reject comma/grouping, exponent, separated decimal and leading-dot.
# A reviewer can use an uncertain assertion instead of guessing.
READBACK=re.compile(r"([+-]?\d+(?:\.\d+)?) ([A-Za-z%µμ][A-Za-z0-9%µμ/^. -]{0,63})",re.ASCII)
AMBIGUOUS=re.compile(r"\d\s+\.\s*\d|\d[.,]\s+\d|\d\s+[,]\s*\d|\d,\d|(?<![\w.])\.\d|\d\s+[0-9]")

def verify_readback(value,assertion,readback,*,ambiguous=False):
    """Compare explicit reviewer readback to chosen structured value.
    Readback is human input, not extracted automatically from OCR. No unit conversion.
    """
    if assertion=="uncertain":
        if isinstance(value,dict) and ("value" in value or "unit" in value):
            raise ValueError("UNCERTAIN_NUMERIC_REQUIRES_UNSTRUCTURED_VALUE")
        return
    structured=isinstance(value,dict) and ("value" in value or "unit" in value)
    if not structured and not ambiguous:return
    if not isinstance(readback,str) or not readback.strip() or len(readback)>4000:
        raise ValueError("EXPLICIT_NUMERIC_READBACK_REQUIRED")
    if AMBIGUOUS.search(readback) or any(c.isdecimal() and not c.isascii() for c in readback):raise ValueError("AMBIGUOUS_NUMERIC_READBACK")
    if not structured:
        if not isinstance(value,str) or value!=readback:
            raise ValueError("READBACK_VALUE_MISMATCH")
        return
    if set(value)!={"value","unit"} or type(value["value"]) not in (int,float) or not isinstance(value["unit"],str):
        raise ValueError("INVALID_STRUCTURED_NUMERIC_VALUE")
    m=READBACK.fullmatch(readback)
    if not m or m.group(2)!=value["unit"]:
        raise ValueError("READBACK_UNIT_OR_FORMAT_MISMATCH")
    try:
        chosen=Decimal(str(value["value"]))
        if not chosen.is_finite() or Decimal(m.group(1))!=chosen:
            raise ValueError("READBACK_VALUE_MISMATCH")
    except InvalidOperation as exc:
        raise ValueError("INVALID_NUMERIC_VALUE") from exc

def spatial_numeric_errors(reference,predictions):
    """One-to-one geometry-first association; independent of text match.
    Counts omissions, added numeric rows and wrong token sequence. Strict row
    text mismatches additionally detect units/labels, without inferring semantics.
    """
    pairs=[]
    for i,a in enumerate(reference):
        for j,b in enumerate(predictions):
            if b["bbox"] is not None:
                v=iou(a["bbox"],b["bbox"])
                if v>=.5:pairs.append((-v,i,j))
    matched={};used=set()
    for _,i,j in sorted(pairs):
        if i not in matched and j not in used:matched[i]=j;used.add(j)
    errors=[];total=0
    for i,a in enumerate(reference):
        nums=numeric_tokens(a["text"])
        if not nums:continue
        total+=1
        if i not in matched:
            errors.append({"reference_index":i,"prediction_index":None,"kind":"MISSING_REGION"})
            continue
        j=matched[i];b=predictions[j]["text"]
        if nums!=numeric_tokens(b):
            errors.append({"reference_index":i,"prediction_index":j,"kind":"NUMERIC_SEQUENCE_MISMATCH"})
        elif " ".join(a["text"].split())!=" ".join(b.split()):
            errors.append({"reference_index":i,"prediction_index":j,"kind":"LABEL_UNIT_OR_TEXT_MISMATCH"})
    for j,b in enumerate(predictions):
        if j not in used and numeric_tokens(b["text"]):
            errors.append({"reference_index":None,"prediction_index":j,"kind":"EXTRA_NUMERIC_REGION"})
    # Matched nonnumeric reference with invented numeric content.
    for i,j in matched.items():
        if not numeric_tokens(reference[i]["text"]) and numeric_tokens(predictions[j]["text"]):
            errors.append({"reference_index":i,"prediction_index":j,"kind":"INVENTED_NUMERIC_CONTENT"})
    return {"reference_numeric_rows":total,"errors":errors,"error_count":len(errors)}
