"""Local-only fictional volunteer collection. No patient information or network.
Do not place completed collection or annotation files inside a repository.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from dsa.handwriting_evaluation import read_pixels,_json,_write
from dsa.handwriting_validation import load_manifest,coverage
from dsa.document_vision_benchmark import _box_valid

STRATA=("cursive","mixed","table","degraded","blank","cursive")
OPAQUE=re.compile(r"[A-Za-z0-9_-]{1,64}")
HEX=re.compile(r"[a-f0-9]{64}")

def collection_plan():
    # Assign splits before writing; distinct writers and content per page.
    tasks=[]
    for w in range(1,13):
        for i,stratum in enumerate(STRATA,1):
            sid=f"S{w:02d}-{i:02d}"
            ident=f"FICTION-{w:02d}-{i:02d}"
            day=1+(w*3+i)%28
            decimal=f"{8+w%5}.{(i+w)%10}"
            potassium=f"{3+w%2}.{(i*2+w)%10}"
            if stratum=="blank":
                prompt="Photograph a completely blank fictional sheet; no headers or marks."
            elif stratum=="table":
                prompt=f"Draw a small table with columns Test, {day:02d}/06/2026, {(day%28)+1:02d}/06/2026. Write fictional Hb values {decimal} and 9.1 g/dL and potassium {potassium} and 4.2 mmol/L. Use normal handwriting."
            elif stratum=="mixed":
                prompt=f"Use a typed fictional header UHID {ident}. Handwrite DATE {day:02d}/06/2026, Hb {decimal} g/dL, CRP negative, and a brief fictional progress note in your own usual words."
            elif stratum=="degraded":
                prompt=f"Write UHID {ident}, DATE {day:02d}/06/2026, K {potassium} mmol/L, and 'dose held as documented' in normal handwriting. Photograph with mild uneven light or angle; do not obscure the whole sheet."
            else:
                prompt=f"Write a short fictional ward note in your natural cursive style, using UHID {ident}, DATE {day:02d}/06/2026, Hb {decimal} g/dL and a clear negative symptom statement. Use your own wording; do not invent actual patient details."
            tasks.append({"id":sid,"file":sid+".png","writer":f"W{w:02d}","split":"development" if w<=2 else "heldout",
                "stratum":stratum,"prompt":prompt})
    return {"version":1,"fictional_only":True,"tasks":tasks}

def _load(path,limit=4*1024**2):
    p=Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_size>limit:raise ValueError("INVALID_LOCAL_JSON")
    return json.loads(p.read_bytes())

def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def _role(value):
    return isinstance(value,str) and bool(OPAQUE.fullmatch(value))

def _rows(rows,stratum):
    if not isinstance(rows,list) or len(rows)>200 or (stratum=="blank" and rows) or (stratum!="blank" and not rows):
        raise ValueError("INVALID_ANNOTATION_ROWS")
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"text","bbox"} or not isinstance(row["text"],str) or not row["text"].strip() or len(row["text"])>4000 or not _box_valid(row["bbox"]):
            raise ValueError("INVALID_ANNOTATION_ROW")
    if sum(len(r["text"]) for r in rows)>6000:raise ValueError("ANNOTATION_TEXT_LIMIT")
    return rows

def _annotation(path,sample,writer,stratum,role):
    a=_load(path)
    keys={"version","sample_id","image_sha256","annotator","role","rows","fictional_only"}
    if not isinstance(a,dict) or set(a)!=keys or type(a["version"]) is not int or a["version"]!=1 or a["fictional_only"] is not True:
        raise ValueError("INVALID_ANNOTATION")
    if a["sample_id"]!=sample["id"] or a["image_sha256"]!=sample["sha256"] or a["role"]!=role:
        raise ValueError("ANNOTATION_BINDING_MISMATCH")
    if not _role(a["annotator"]) or a["annotator"]==writer:raise ValueError("INDEPENDENT_ROLE_REQUIRED")
    _rows(a["rows"],stratum)
    return a

def assemble(root,*,attest_fictional_consent=False):
    """Assemble the full preassigned collection from two separately frozen
    transcriptions and an adjudicated third annotation. Technical checks do
    not establish actual consent, independence or clinical readiness."""
    if attest_fictional_consent is not True:raise PermissionError("CONSENT_ATTESTATION_REQUIRED")
    root=Path(root).resolve()
    # Disallow output inside any ordinary Git worktree, including linked worktrees.
    if any((p/".git").exists() for p in (root,*root.parents)):
        raise PermissionError("COLLECTION_MUST_BE_OUTSIDE_REPOSITORY")
    if any((root/name).exists() or (root/name).is_symlink() for name in ("manifest.json","collection-audit.json")):
        raise FileExistsError("COLLECTION_ALREADY_FROZEN")
    tasks=collection_plan()["tasks"];manifest=[];audit=[]
    writers={t["writer"] for t in tasks};role_owners={}
    for task in tasks:
        sid=task["id"];image=root/task["file"]
        if image.is_symlink() or not image.is_file() or image.stat().st_size>12*1024**2:raise ValueError("MISSING_OR_INVALID_IMAGE")
        sample={"id":sid,"file":task["file"],"sha256":_sha(image)}
        read_pixels(root,sample)
        pa,pb,pc=(root/f"{sid}.{suffix}.json" for suffix in ("a","b","adjudicated"))
        a=_annotation(pa,sample,task["writer"],task["stratum"],"transcriber_a")
        b=_annotation(pb,sample,task["writer"],task["stratum"],"transcriber_b")
        c=_load(pc)
        keys={"version","sample_id","image_sha256","annotator","role","rows","fictional_only","annotation_a_sha256","annotation_b_sha256","resolution_note"}
        if not isinstance(c,dict) or set(c)!=keys or type(c["version"]) is not int or c["version"]!=1 or c["fictional_only"] is not True or c["role"]!="adjudicator":
            raise ValueError("INVALID_ADJUDICATION")
        if c["sample_id"]!=sid or c["image_sha256"]!=sample["sha256"] or c["annotation_a_sha256"]!=_sha(pa) or c["annotation_b_sha256"]!=_sha(pb):
            raise ValueError("ADJUDICATION_BINDING_MISMATCH")
        if not _role(c["annotator"]) or len({task["writer"],a["annotator"],b["annotator"],c["annotator"]})!=4:
            raise ValueError("INDEPENDENT_ROLE_REQUIRED")
        for label,person in (("transcriber_a",a["annotator"]),("transcriber_b",b["annotator"]),("adjudicator",c["annotator"])):
            if person in writers or (person in role_owners and role_owners[person]!=label):
                raise ValueError("COLLECTION_ROLE_OVERLAP")
            role_owners[person]=label
        _rows(c["rows"],task["stratum"])
        disagreement=_json(a["rows"])!=_json(b["rows"]) or _json(a["rows"])!=_json(c["rows"])
        note=c["resolution_note"]
        if not isinstance(note,str) or len(note)>1000 or (disagreement and not note.strip()):
            raise ValueError("DISAGREEMENT_REQUIRES_RESOLUTION")
        manifest.append({**sample,"writer":task["writer"],"split":task["split"],"stratum":task["stratum"],
            "transcriber_a":a["annotator"],"transcriber_b":b["annotator"],"adjudicator":c["annotator"],"reference":c["rows"]})
        audit.append({"id":sid,"a_sha256":_sha(pa),"b_sha256":_sha(pb),"adjudicated_sha256":_sha(pc),"disagreement":disagreement})
    obj={"version":1,"fictional_only":True,"no_patient_data":True,"samples":manifest}
    # Validate the complete manifest using the same scorer contract before committing it.
    # Duplicate source hashes and split/role rules must also hold.
    if len({r["sha256"] for r in manifest})!=len(manifest):raise ValueError("DUPLICATE_IMAGE")
    _write(root/"manifest.json",obj)
    digest=_sha(root/"manifest.json")
    checked=load_manifest(root,digest)
    cov=coverage(checked)
    _write(root/"collection-audit.json",{"version":1,"manifest_sha256":digest,"annotations":audit,
        "coverage":cov,"consent_declared":True,"independence_verified":False,"clinical_release_allowed":False})
    return {"manifest_sha256":digest,"coverage":cov}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("plan");a.add_argument("output")
    a=sub.add_parser("assemble");a.add_argument("directory");a.add_argument("--attest-fictional-consent",action="store_true")
    a=p.parse_args()
    if a.command=="plan":_write(a.output,collection_plan())
    else:print(json.dumps(assemble(a.directory,attest_fictional_consent=a.attest_fictional_consent),indent=2))

if __name__=="__main__":main()
