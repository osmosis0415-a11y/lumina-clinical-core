"""Investigation results organised for review, with no interpretation.

Builds a grid: investigation names in rows, dates in columns. Values, units,
reference ranges, specimens and as-written flags are carried only when the
source documents them. No normal/abnormal judgement, no reference ranges added.

Fact convention: field "<namespace>.<analyte>" or "<namespace>.<panel>.<analyte>",
namespace in INVESTIGATION_NAMESPACES. Value is a scalar/text, or
{"value", "unit", "reference_range", "specimen", "collected", "reported", "flag_as_written", "method"}.
"""
from dsa.dates import is_iso
from dsa.evidence_ledger import canonical_value

INVESTIGATION_NAMESPACES = ("lab.", "micro.", "serology.", "histopath.", "radiology.", "urine.", "coag.")
PANELS = {
    "cbc": {"hemoglobin", "haemoglobin", "hb", "wbc", "tlc", "platelets", "platelet_count", "hematocrit", "pcv",
            "neutrophils", "lymphocytes", "mcv", "rbc", "esr"},
    "renal": {"urea", "blood_urea", "bun", "creatinine", "serum_creatinine", "uric_acid", "egfr"},
    "liver": {"bilirubin", "total_bilirubin", "direct_bilirubin", "ast", "sgot", "alt", "sgpt", "alp",
              "albumin", "total_protein", "ggt"},
    "electrolytes": {"sodium", "potassium", "chloride", "bicarbonate", "calcium", "magnesium", "phosphate"},
    "coagulation": {"pt", "inr", "aptt", "fibrinogen", "d_dimer", "bleeding_time", "clotting_time"},
}
NAMESPACE_PANEL = {"micro.": "microbiology", "serology.": "serology", "histopath.": "histopathology",
                   "radiology.": "radiology", "urine.": "urinalysis", "coag.": "coagulation"}
CARRIED = ("unit", "reference_range", "specimen", "flag_as_written", "method")


def is_investigation(field):
    return field.startswith(INVESTIGATION_NAMESPACES)


def classify(field):
    ns = next(n for n in INVESTIGATION_NAMESPACES if field.startswith(n))
    parts = field[len(ns):].split(".")
    if len(parts) > 1:
        return parts[0], ".".join(parts[1:])
    analyte = parts[0]
    if ns in NAMESPACE_PANEL:
        return NAMESPACE_PANEL[ns], analyte
    for panel, names in PANELS.items():
        if analyte in names:
            return panel, analyte
    return "other", analyte


def _result(fact):
    v = fact.value if isinstance(fact.value, dict) else {"value": fact.value}
    flags = []
    basis, column = "clinical_date", fact.clinical_date
    for key in ("collected", "reported"):
        if v.get(key) is not None:
            if not is_iso(v[key]):
                flags.append(("INV_DATE_NOT_ISO", f"{fact.id}:{key}"))
                continue
            basis, column = key, v[key]
            break
    if fact.clinical_date and column and column != fact.clinical_date:
        flags.append(("INV_DATE_BASIS_DIFFERS", fact.id))
    result = {"evidence_id": fact.id, "value": v.get("value"), "assertion": fact.assertion,
              "date": column, "date_basis": basis if column else None, "verbatim": fact.verbatim}
    for k in CARRIED:
        result[k] = v.get(k)
    if isinstance(result["value"], (int, float)) and not isinstance(result["value"], bool) and not result["unit"]:
        flags.append(("INV_MISSING_UNIT", fact.id))
    if result["value"] in (None, ""):
        flags.append(("INV_NO_VALUE", fact.id))
    return result, flags


def build_grid(facts):
    """facts: verified, in-scope Facts. Returns rows, sorted date columns, flags."""
    rows, flags = {}, []
    for f in facts:
        if not is_investigation(f.field):
            continue
        panel, analyte = classify(f.field)
        r, fl = _result(f)
        flags.extend(fl)
        key = (panel, analyte, r["unit"] or "")
        row = rows.setdefault(key, {"panel": panel, "analyte": analyte, "field": f.field, "unit": r["unit"],
                                    "cells": {}, "undated": []})
        if r["date"] is None:
            row["undated"].append(r)
        else:
            row["cells"].setdefault(r["date"], []).append(r)
    units = {}
    for (panel, analyte, unit) in rows:
        units.setdefault((panel, analyte), set()).add(unit)
    for (panel, analyte), u in units.items():
        if len(u) > 1:
            flags.append(("INV_UNIT_MISMATCH", f"{panel}.{analyte}"))
    out_rows, dates = [], set()
    for key in sorted(rows):
        row = rows[key]
        cells = {}
        for d, results in sorted(row["cells"].items()):
            dates.add(d)
            distinct = {(canonical_value(r["value"]), r["assertion"]) for r in results}
            status = "SINGLE" if len(results) == 1 else ("DUPLICATE_AGREEING" if len(distinct) == 1 else "CONFLICT")
            if status == "CONFLICT":
                flags.append(("INV_CONFLICTING_RESULTS", f"{row['field']}@{d}"))
            cells[d] = {"status": status, "results": sorted(results, key=lambda r: r["evidence_id"])}
        out_rows.append(dict(row, cells=cells))
    return {"columns": sorted(dates), "rows": out_rows, "flags": flags}


def grid_table(grid):
    """Plain table (list of lists) for renderers: header row, then one row per investigation."""
    header = ["Panel", "Investigation", "Unit"] + grid["columns"]
    table = [header]
    for row in grid["rows"]:
        line = [row["panel"], row["analyte"], row["unit"] or ""]
        for d in grid["columns"]:
            cell = row["cells"].get(d)
            if cell is None:
                line.append("")
            else:
                vals = " | ".join(str(r["value"]) for r in cell["results"])
                line.append(("CONFLICT: " if cell["status"] == "CONFLICT" else "") + vals)
        table.append(line)
    return table
