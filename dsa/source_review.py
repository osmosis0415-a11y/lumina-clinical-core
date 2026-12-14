"""Trusted server-side synthetic review boundary; no clinical release."""
import hashlib
import json
import unicodedata
from contracts.ai_gateway_v1 import Scope
from contracts.evidence_v2 import validate_evidence
from dsa.multimodal_extraction import validate_source
from dsa.source_ingestion import _inverse
from dsa.vision_adapter import ingest, IDENTITY_ALIASES, _norm_field
from dsa.florence_clinical import OCR_FIELD, clinical_flags, explicit_identity

def _canon(v):
    return json.dumps(v, sort_keys=True, separators=(",",":"), ensure_ascii=False, allow_nan=False)

def _digest(v):
    return hashlib.sha256(_canon(v).encode()).hexdigest()

def _identity(v):
    # Preserve punctuation and Unicode; avoid conflating distinct identifiers.
    return " ".join(unicodedata.normalize("NFC",v).split())

def _identity_key(field):
    return IDENTITY_ALIASES.get(field.strip().casefold()) or IDENTITY_ALIASES.get(_norm_field(field))

def known_from_facts(facts):
    known={}
    for f in facts:
        key=_identity_key(f.field)
        if key and f.assertion=="present" and isinstance(f.value,str) and f.value.strip():
            known.setdefault(key,set()).add(_identity(f.value))
    return known

def _geometry(group):
    return sorted((a["page"],tuple(float(x) for x in a["bbox"])) for a in group)

def _display_box(box,orientation):
    # Encoded-original -> displayed derivative; 6 and 8 are mutual inverses.
    o={6:8,8:6}.get(orientation,orientation)
    l,t,r,b=box
    xs,ys=zip(*[_inverse(x,y,o) for x in (l,r) for y in (t,b)])
    return [min(xs),min(ys),max(xs),max(ys)]

def review_source(record, source, evidence, facts=(), retired=()):
    facts, retired = tuple(facts), tuple(retired)
    validate_source(source,Scope(record.institution,record.encounter),source.sha256,len(source.pages),
                    "pdf" if source.media_type=="application/pdf" else "image")
    validate_evidence(evidence)
    ext=evidence["extraction"]
    if ext["source_sha256"]!=source.sha256 or ext["encounter_id"]!=record.encounter:
        raise PermissionError("EVIDENCE_SOURCE_MISMATCH")
    rows=ext["candidates"]
    groups=evidence["anchors"]
    coverage=set()
    for group in groups:
        if not group or len({a["page"] for a in group})!=1 or any(a["page"]>len(source.pages) for a in group):
            raise ValueError("SINGLE_PAGE_ANCHORS_REQUIRED")
        if len(set(_geometry(group)))!=len(group):
            raise ValueError("DUPLICATE_ANCHOR")
        coverage.add(group[0]["page"])
    if coverage!=set(range(1,len(source.pages)+1)):
        raise ValueError("INCOMPLETE_PAGE_COVERAGE")
    known=known_from_facts(facts)
    identities={}
    pages={i:{"page":i,"identity_status":"REVIEW_REQUIRED","identity_keys":[]} for i in coverage}
    reasons=[]
    if any(len(v)>1 for v in known.values()):
        reasons.append("CONFLICTING_VERIFIED_IDENTITY")
    for c,g in zip(rows,groups):
        key=_identity_key(c["field"])
        raw=c["transcription"]
        if c["field"]==OCR_FIELD:
            labeled=explicit_identity(raw)
            if labeled: key,raw=labeled
        if not key or not raw.strip() or "[unreadable]" in raw.casefold():
            continue
        val=_identity(raw)
        identities.setdefault(key,set()).add(val)
        page=pages[g[0]["page"]]
        if key in known:
            if val not in known[key]:
                reasons.append("WRONG_PATIENT_PAGE:"+str(page["page"]))
                page["identity_status"]="MISMATCH"
            elif page["identity_status"]!="MISMATCH":
                page["identity_status"]="MATCH_FOUND_REVIEW_REQUIRED"
                page["identity_keys"].append(key)
    if any(len(v)>1 for v in identities.values()):
        reasons.append("CONFLICTING_DOCUMENT_IDENTITY")
    entries=[]
    seen={}
    locations={}
    existing={}
    for f in facts+retired:
        if f.source=="sha256:"+source.sha256 and f.anchors:
            existing.setdefault(tuple(_geometry(f.anchors)),[]).append(f.id)
    for i,(c,g) in enumerate(zip(rows,groups)):
        page=g[0]["page"]
        single=ingest({**ext,"candidates":[c]},expected_encounter=record.encounter)
        flags=list(single["quarantined"][0]["reasons"]) if single["quarantined"] else []
        notes=list(single["accepted"][0]["notes"]) if single["accepted"] else []
        if c["field"]==OCR_FIELD:
            notes.extend(clinical_flags(c["transcription"]))
        loc=(_norm_field(c["field"]),tuple(_geometry(g)))
        signature=(loc,c["transcription"],c["date_as_written"])
        if signature in seen:
            flags.append("EXACT_DUPLICATE_CANDIDATE")
        else:
            seen[signature]=i
        locations.setdefault(loc,[]).append(i)
        if loc[1] in existing:
            flags.append("ALREADY_PROMOTED_LOCATION")
        if "[unreadable]" in c["transcription"].casefold() and "UNREADABLE_SEGMENT" not in notes:
            notes.append("UNREADABLE_SEGMENT")
        entries.append({"index":i,"page":page,"candidate":dict(c),"notes":notes,
                        "flags":flags,"existing_fact_ids":existing.get(loc[1],[]),
                        "display_boxes":[_display_box(a["bbox"],source.pages[page-1].orientation) for a in g]})
    for indices in locations.values():
        if len({(rows[i]["transcription"],rows[i]["date_as_written"]) for i in indices})>1:
            for i in indices: entries[i]["flags"].append("CONFLICTING_SAME_LOCATION")
    # Same field at a distinct location or on a different page is not a duplicate.
    digest=_digest({"scope":[record.institution,record.encounter],"evidence":evidence,
                    "derivatives":[p.derivative_sha256 for p in source.pages],
                    "known":{k:sorted(v) for k,v in known.items()},
                    "existing":sorted((f.id for f in facts+retired if f.source=="sha256:"+source.sha256))})
    return {"review_digest":digest,"source_sha256":source.sha256,
            "document_status":"QUARANTINED" if reasons else "REVIEW_REQUIRED",
            "document_reasons":sorted(set(reasons)),"pages":[pages[i] for i in sorted(pages)],
            "candidates":entries,"final_export_allowed":False}
