"""B04.30: one authorized, read-only recognition review contract.
Server-owned sources and evidence only. No fact writes or release authority.
"""
from dsa.access_control import require
from dsa.dual_extraction import extract_case
from dsa.form_layout import analyze_forms
from dsa.shorthand_review import review_shorthand
from dsa.specialty_review import review_specialty
from dsa.lab_table_review import review_table
from dsa.dual_extraction import _digest

TABLE_REQUIRED={"source_sha256","page","derivative_sha256","panel","x_edges","y_edges","attest_grid"}
TABLE_OPTIONAL={"has_reference_range","has_time_row","occlusions"}

def review_case(principal,record,registry,sources,*,department,tables=(),facts=(),retired=()):
    require(principal,"verify_fact",record,registry)
    if not isinstance(tables,(tuple,list)) or len(tables)>4:raise ValueError("TABLE_REVIEW_LIMIT")
    seen=set()
    for t in tables:
        if not isinstance(t,dict) or not TABLE_REQUIRED<=set(t)<=TABLE_REQUIRED|TABLE_OPTIONAL:
            raise ValueError("INVALID_TABLE_SPEC")
        if not isinstance(t["source_sha256"],str) or type(t["page"]) is not int or not isinstance(t["panel"],str):
            raise ValueError("INVALID_TABLE_IDENTITY")
        key=(t["source_sha256"],t["page"],t["panel"])
        if key in seen:raise ValueError("DUPLICATE_TABLE_SPEC")
        seen.add(key)
    facts,retired=tuple(facts),tuple(retired)
    # Existing modules validate each snapshot. Check exact agreement before use.
    args=(principal,record,registry,sources)
    kw=dict(facts=facts,retired=retired)
    dual=extract_case(*args,**kw);tr=dual["transcript"];digest=tr["digest"]
    form=analyze_forms(*args,**kw)
    shorthand=review_shorthand(*args,**kw)
    specialty=review_specialty(*args,department=department,**kw)
    grids=[review_table(*args,**t,**kw) for t in tables]
    if any(v["transcript_digest"]!=digest for v in [form,shorthand,specialty,*grids]):
        raise ValueError("REVIEW_SNAPSHOT_MISMATCH")
    quarantine=bool(tr["quarantine_reasons"])
    issues=[]
    for item in dual["review"]["missing_or_quarantined_pages"]:
        issues.append({"kind":"SOURCE_PAGE_REVIEW","source":item,"blocking_review":True})
    for item in tr["quarantine_reasons"]:
        issues.append({"kind":"CASE_QUARANTINE","reason":item,"blocking_review":True})
    for item in specialty["department_mismatch_pages"]:
        issues.append({"kind":"DEPARTMENT_MISMATCH","source":item,"blocking_review":True})
    if not quarantine:
        for item in form["discrepancies"]:
            issues.append({"kind":"PROCEDURE_DISCREPANCY","row_ids":[r["row_id"] for r in item["observations"]],"blocking_review":True})
        for row in tr["rows"]:
            if row["flags"] or row["notes"]:
                issues.append({"kind":"SOURCE_ROW_REVIEW","row_ids":[row["id"]],"flags":row["flags"],"notes":row["notes"],"blocking_review":True})
        for row in shorthand["rows"]:
            issues.append({"kind":"SHORTHAND_REVIEW","row_ids":[row["row_id"]],"blocking_review":True})
        for n,grid in enumerate(grids):
            for item in grid["unassigned"]:
                issues.append({"kind":"TABLE_UNASSIGNED_TEXT","table":n,"row_ids":[item["row_id"]],"blocking_review":True})
            for column in grid["columns"]:
                if column["date_status"]!="AS_WRITTEN_REVIEW" or column["time_status"]=="MISSING_OR_UNPARSED_REVIEW":
                    issues.append({"kind":"TABLE_HEADER_REVIEW","table":n,"column":column["column"],"blocking_review":True})
            for row in grid["rows"]:
                if row["label"]["state"]!="UNVERIFIED_TEXT":
                    issues.append({"kind":"TABLE_LABEL_REVIEW","table":n,"row":row["row"],"blocking_review":True})
                for cell in row["values"]:
                    if cell["state"]!="UNVERIFIED_TEXT":
                        issues.append({"kind":"TABLE_CELL_REVIEW","table":n,"row":row["row"],"column":cell["column"],
                            "row_ids":cell["row_ids"],"state":cell["state"],"blocking_review":True})
    # Do not expose interpretive proposals for a globally quarantined case.
    # Raw transcript remains available to the authorized reviewer for resolution.
    result={"version":1,"department":department,"transcript":tr,
            "form_review":None if quarantine else form,
            "dual_proposals":None if quarantine else dual["proposals"],
            "completeness_review":None if quarantine else dual["review"],
            "shorthand_review":None if quarantine else shorthand,
            "specialty_review":None if quarantine else specialty,
            "tables":[] if quarantine else grids,"review_tasks":issues,
            "status":"QUARANTINED" if quarantine else "REVIEW_REQUIRED",
            "clinical_completeness_verified":False,"promotion_allowed":False,"final_export_allowed":False}
    result["review_digest"]=_digest(result)
    require(principal,"verify_fact",record,registry)
    return result
