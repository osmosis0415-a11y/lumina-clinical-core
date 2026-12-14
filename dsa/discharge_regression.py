"""Fail-closed comparison of completed fictional discharge benchmark reports."""
import json
from pathlib import Path

DURATIONS = (7, 14, 30)

def compare_reports(baseline, candidate):
    """Return engineering regression reasons, never clinical release authority."""
    reasons = []
    for days in DURATIONS:
        old, new = baseline.get(days), candidate.get(days)
        for label, report in (("baseline", old), ("candidate", new)):
            if not isinstance(report, dict):
                raise ValueError(f"{days}: missing {label}")
            if (report.get("complete") is not True or report.get("days") != days
                or report.get("fixture_kind") != "GENERATED_ONLY"
                or report.get("clinical_release_allowed") is not False
                or report.get("B04_eligible") is not False):
                raise ValueError(f"{days}: invalid {label} scope")
            rows = report["rows"]
            if len(rows) != days + 2 or len({r["id"] for r in rows}) != len(rows):
                raise ValueError(f"{days}: incomplete or duplicate pages")
            for count in (report["spatial_numeric_errors"], report["scripted_promoted"],
                          report["draft"]["verification"]["critical_count"]):
                if type(count) is not int or count < 0:
                    raise ValueError(f"{days}: invalid metric")
            if (report["draft"]["verification"]["final_export_allowed"] is not False
                or report["readiness"]["final_export_allowed"] is not False):
                raise ValueError(f"{days}: export safeguard failed")
        if [(r["id"], r["sha256"]) for r in old["rows"]] != [(r["id"], r["sha256"]) for r in new["rows"]]:
            raise ValueError(f"{days}: fixture mismatch")
        if new["draft"]["verification"]["critical_count"]:
            reasons.append(f"{days}: critical draft issues remain")
        if new["spatial_numeric_errors"] > old["spatial_numeric_errors"]:
            reasons.append(f"{days}: numerical regression")
        if new["scripted_promoted"] < old["scripted_promoted"]:
            reasons.append(f"{days}: grounded promotion coverage regression")
    return {"engineering_regression_free": not reasons, "reasons": reasons,
            "B04_eligible": False, "clinical_release_allowed": False}

def load_reports(directory):
    return {days: json.loads((Path(directory) / f"e2e-{days}.json").read_text(encoding="utf-8"))
            for days in DURATIONS}

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    result = compare_reports(load_reports(args.baseline), load_reports(args.candidate))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["engineering_regression_free"] else 1)
