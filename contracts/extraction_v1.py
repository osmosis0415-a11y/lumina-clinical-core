"""Shared strict extraction-v1 boundary; never promotes clinical facts."""
import re
from dataclasses import asdict, is_dataclass
import hashlib

def validate(payload):
    if not isinstance(payload,dict) or set(payload)!={"source_sha256","encounter_id","candidates"}:
        raise ValueError("Invalid extraction envelope")
    digest=payload["source_sha256"]
    if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
        raise ValueError("Invalid source digest")
    enc=payload["encounter_id"]
    if not isinstance(enc,str) or not enc.strip() or len(enc)>4000:
        raise ValueError("Invalid encounter")
    rows=payload["candidates"]
    if not isinstance(rows,list) or len(rows)>500:
        raise ValueError("Invalid candidate list")
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"field","transcription","region","date_as_written","status"}:
            raise ValueError("Invalid candidate keys")
        for key in ("field","transcription","region","date_as_written"):
            v=row[key]
            if v is None and key in ("region","date_as_written"): continue
            if not isinstance(v,str) or len(v)>4000 or (key=="field" and not v.strip()):
                raise ValueError("Invalid candidate field type or length")
        if row["status"]!="UNVERIFIED":
            raise ValueError("Invalid candidate status")
    return payload

def wrap_local_output(result, *, original_bytes, encounter_id):
    """Trusted caller binds original bytes and encounter; neither proves identity."""
    if not isinstance(original_bytes,bytes) or not original_bytes or len(original_bytes)>12*1024*1024:
        raise ValueError("Invalid source bytes")
    if not isinstance(result,dict) or not isinstance(result.get("candidates"),list) or len(result["candidates"])>500:
        raise ValueError("Invalid local output")
    if result.get("final_export_allowed") is not False:
        raise ValueError("Unsafe or missing export flag")
    rows=[]
    for item in result["candidates"]:
        row=asdict(item) if is_dataclass(item) else item
        if not isinstance(row,dict) or not {"field","transcription","region","date_as_written"}<=set(row):
            raise ValueError("Incomplete candidate")
        if row.get("status","UNVERIFIED")!="UNVERIFIED":
            raise ValueError("Unexpected approval")
        row={k:row[k] for k in ("field","transcription","region","date_as_written")}
        for k in ("region","date_as_written"):
            if isinstance(row[k],str) and not row[k].strip(): row[k]=None
        rows.append(dict(row,status="UNVERIFIED"))
    return validate({"source_sha256":hashlib.sha256(original_bytes).hexdigest(),"encounter_id":encounter_id,"candidates":rows})
