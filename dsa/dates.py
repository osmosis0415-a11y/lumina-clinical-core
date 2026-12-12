"""Interpret a date exactly as written, without guessing.

Returns a suggestion for the human reviewer only. Nothing here is written into
a Fact automatically: a reviewer must confirm clinical_date.
"""
import re
from datetime import date

MONTHS = {m: i for i, names in enumerate(
    [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",), ("jun", "june"),
     ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
     ("dec", "december")], start=1) for m in names}
CONVENTIONS = frozenset({"DMY", "MDY"})

_ISO = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")
_NUM = re.compile(r"^\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})(?:\s*[/.\-]\s*(\d{2}|\d{4}))?\s*$")
_DAY_MON = re.compile(r"^\s*(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?(?:\s+(\d{2}|\d{4}))?\s*$")
_MON_DAY = re.compile(r"^\s*([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?(?:\s+(\d{2}|\d{4}))?\s*$")


def _valid(y, m, d):
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _result(text, status, iso=None, candidates=(), note=""):
    return {"text": text, "status": status, "iso": iso, "candidates": sorted(set(c for c in candidates if c)),
            "note": note, "requires_confirmation": True}


def interpret(text, convention=None):
    """Statuses: ISO, UNAMBIGUOUS, CONVENTION_APPLIED, AMBIGUOUS, PARTIAL, INVALID, UNPARSEABLE.

    convention: an institution-declared order ("DMY" or "MDY"). Without it, 03/04/2026
    stays AMBIGUOUS. Two-digit years and missing years are never completed.
    """
    if convention is not None and convention not in CONVENTIONS:
        raise ValueError("Unknown date convention")
    if not isinstance(text, str) or not text.strip() or len(text) > 64:
        return _result(text, "UNPARSEABLE")
    m = _ISO.match(text)
    if m:
        iso = _valid(int(m[1]), int(m[2]), int(m[3]))
        return _result(text, "ISO" if iso else "INVALID", iso, [iso])
    named = _DAY_MON.match(text) or _MON_DAY.match(text)
    if named:
        if named.re is _DAY_MON:
            day, mon, year = named[1], named[2], named[3]
        else:
            mon, day, year = named[1], named[2], named[3]
        month = MONTHS.get(mon.casefold())
        if month is None:
            return _result(text, "UNPARSEABLE")
        if year is None:
            return _result(text, "PARTIAL", note="Year not written")
        if len(year) == 2:
            return _result(text, "PARTIAL", note="Two-digit year; century not assumed")
        iso = _valid(int(year), month, int(day))
        return _result(text, "UNAMBIGUOUS" if iso else "INVALID", iso, [iso])
    m = _NUM.match(text)
    if not m:
        return _result(text, "UNPARSEABLE")
    a, b, year = int(m[1]), int(m[2]), m[3]
    if year is None:
        return _result(text, "PARTIAL", note="Year not written")
    if len(year) == 2:
        return _result(text, "PARTIAL", note="Two-digit year; century not assumed")
    y = int(year)
    dmy, mdy = _valid(y, b, a), _valid(y, a, b)
    options = [x for x in (dmy, mdy) if x]
    if not options:
        return _result(text, "INVALID")
    if len(set(options)) == 1:
        return _result(text, "UNAMBIGUOUS", options[0], options)
    if convention == "DMY":
        return _result(text, "CONVENTION_APPLIED", dmy, options, "Institution convention DMY applied")
    if convention == "MDY":
        return _result(text, "CONVENTION_APPLIED", mdy, options, "Institution convention MDY applied")
    return _result(text, "AMBIGUOUS", None, options, "Day/month order not determinable")


def is_iso(value):
    return isinstance(value, str) and _ISO.match(value) is not None and _valid(*map(int, value.split("-"))) == value
