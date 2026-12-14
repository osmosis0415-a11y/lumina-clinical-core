"""Hardened medication chart (MAR) and prescription parser (Correction #5).

Medication safety invariants:
- Explicitly distinguishes ORDER, ADMINISTRATION, WITHHELD, DISCONTINUED,
  and DISCHARGE_INSTRUCTION events.
- NEVER infers ADMINISTRATION from a medication ORDER (requires explicit
  administration evidence such as 'GIVEN', 'ADMINISTERED', or timestamp/sign-off).
- NEVER infers DISCHARGE_INSTRUCTION from an inpatient medication chart (requires
  explicit discharge section/text evidence).
- Preserves ISMP high-alert drug warnings and error-prone abbreviation flags.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from dsa.multimodal.schema import (
    DocumentType,
    EvidenceAnchor,
    MedicationEntry,
    MedicationEventType,
    OrderStatus,
)

HIGH_ALERT_DRUGS: Tuple[str, ...] = (
    "insulin", "heparin", "enoxaparin", "warfarin", "apixaban", "rivaroxaban",
    "morphine", "fentanyl", "pethidine", "tramadol", "potassium chloride", "kcl",
    "magnesium sulfate", "mgso4", "methotrexate", "azathioprine", "cyclosporine",
    "tacrolimus", "digoxin", "amiodarone", "adrenaline", "epinephrine",
    "noradrenaline", "norepinephrine", "dopamine", "dobutamine", "vancomycin",
    "phenytoin", "lithium",
)

ROUTE_MAP: Dict[str, str] = {
    "po": "PO", "oral": "PO", "p/o": "PO",
    "iv": "IV", "i/v": "IV", "intravenous": "IV",
    "im": "IM", "i/m": "IM",
    "sc": "SC", "s/c": "SC", "subcut": "SC", "subcutaneous": "SC",
    "sl": "SL", "sublingual": "SL",
    "topical": "Topical", "l/a": "Topical", "local": "Topical",
    "inh": "Inhalation", "neb": "Nebulization", "pr": "PR", "ng": "NG",
}

FREQ_REGEX = re.compile(
    r"\b(OD|BD|BID|TDS|TID|QID|HS|SOS|PRN|STAT|Q4H|Q6H|Q8H|Q12H|Q24H|QD|QOD|1-0-1|1-1-1|1-0-0|0-0-1|0-1-0)\b",
    re.IGNORECASE,
)
DOSE_REGEX = re.compile(
    r"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>mg|mcg|ug|g|gm|ml|mL|L|IU|units?|U|mEq|mmol|drops?|puffs?|tabs?|caps?)\b",
    re.IGNORECASE,
)
DURATION_REGEX = re.compile(r"\b(?:x|for)\s*(?P<dur>\d+\s*(?:d|day|days|wk|wks|weeks|mo|months))\b", re.IGNORECASE)
DISCONTINUED_REGEX = re.compile(r"\b(stop|stopped|d/c|dc|discontinued|omitted|cancelled)\b", re.IGNORECASE)
HOLD_REGEX = re.compile(r"\b(hold|held|withhold|withheld|paused)\b", re.IGNORECASE)
ADMINISTRATION_REGEX = re.compile(
    r"\b(given|administered|admin\s*at|dose\s*given|signed\s*by\s*nurse)\b|\b\d{1,2}:\d{2}\s*(?:given|adm)\b",
    re.IGNORECASE,
)
DISCHARGE_REGEX = re.compile(
    r"\b(on\s+discharge|discharge\s+med(?:ication)?s?|take\s+home\s+med(?:ication)?s?|at\s+discharge)\b",
    re.IGNORECASE,
)
DATE_REGEX = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|POD[-\s]?\d+)\b", re.IGNORECASE)


def is_high_alert_drug(drug_name: str) -> bool:
    low = drug_name.lower()
    return any(term in low for term in HIGH_ALERT_DRUGS)


def _classify_event_type(
    *,
    text: str,
    explicit_event_type: Optional[str],
    document_type: DocumentType,
    section_name: str,
    safety_notes: List[str],
) -> Tuple[MedicationEventType, bool, bool]:
    """Classify medication event without ever inferring administration or discharge."""
    admin_evidenced = bool(ADMINISTRATION_REGEX.search(text))
    discharge_evidenced = bool(
        DISCHARGE_REGEX.search(text) or "discharge" in section_name.lower()
    )

    if explicit_event_type:
        requested = MedicationEventType(explicit_event_type)
        if requested == MedicationEventType.ADMINISTRATION and not admin_evidenced:
            safety_notes.append("ADMINISTRATION_NOT_EVIDENCED_DOWNGRADED_TO_ORDER")
            return MedicationEventType.ORDER, False, discharge_evidenced
        if requested == MedicationEventType.DISCHARGE_INSTRUCTION:
            if document_type == DocumentType.MEDICATION_CHART and not discharge_evidenced:
                safety_notes.append("INPATIENT_CHART_CANNOT_INFER_DISCHARGE_MEDICATION")
                return MedicationEventType.ORDER, admin_evidenced, False
            if not discharge_evidenced:
                safety_notes.append("DISCHARGE_INSTRUCTION_NOT_EVIDENCED_DOWNGRADED_TO_ORDER")
                return MedicationEventType.ORDER, admin_evidenced, False
        return requested, admin_evidenced, discharge_evidenced

    if DISCONTINUED_REGEX.search(text):
        return MedicationEventType.DISCONTINUED, admin_evidenced, discharge_evidenced
    if HOLD_REGEX.search(text):
        return MedicationEventType.WITHHELD, admin_evidenced, discharge_evidenced
    if discharge_evidenced and document_type != DocumentType.MEDICATION_CHART:
        return MedicationEventType.DISCHARGE_INSTRUCTION, admin_evidenced, True
    if admin_evidenced:
        return MedicationEventType.ADMINISTRATION, True, discharge_evidenced
    # Default for prescribed / active chart lines is ORDER — never ADMINISTRATION
    return MedicationEventType.ORDER, False, False


def parse_medication_line(
    med_id: str,
    raw_line: str,
    anchor: EvidenceAnchor,
    confidence: float = 0.90,
    timing_schedule: Optional[Dict[str, Any]] = None,
    explicit_fields: Optional[Dict[str, Any]] = None,
    document_type: DocumentType = DocumentType.MIXED_OR_UNKNOWN,
    section_name: str = "",
) -> MedicationEntry:
    fields = explicit_fields or {}
    text = raw_line.strip()
    safety_notes: List[str] = []

    dose_val: Optional[str] = fields.get("dose_value")
    dose_unit: Optional[str] = fields.get("dose_unit")
    dose_match = DOSE_REGEX.search(text)
    if dose_val is None and dose_match:
        dose_val = dose_match.group("val")
        dose_unit = dose_unit or dose_match.group("unit")

    route: Optional[str] = fields.get("route")
    if route is None:
        for tok in re.findall(r"[A-Za-z/]+", text):
            if tok.lower() in ROUTE_MAP:
                route = ROUTE_MAP[tok.lower()]
                break

    frequency: Optional[str] = fields.get("frequency")
    freq_match = FREQ_REGEX.search(text)
    if frequency is None and freq_match:
        frequency = freq_match.group(1).upper()

    duration: Optional[str] = fields.get("duration")
    dur_match = DURATION_REGEX.search(text)
    if duration is None and dur_match:
        duration = dur_match.group("dur")

    event_date: Optional[str] = fields.get("event_date_as_written")
    if event_date is None:
        dm = DATE_REGEX.search(text)
        if dm:
            event_date = dm.group(0)

    drug_name_verbatim: str = fields.get("drug_name_verbatim") or (
        text[: dose_match.start()].strip(" ,;-:|") if dose_match else text.split(",")[0].strip()
    ) or text

    event_type, admin_evidenced, discharge_evidenced = _classify_event_type(
        text=text,
        explicit_event_type=fields.get("event_type"),
        document_type=document_type,
        section_name=section_name,
        safety_notes=safety_notes,
    )

    if fields.get("order_status"):
        order_status = OrderStatus(fields["order_status"])
    elif event_type == MedicationEventType.DISCONTINUED or DISCONTINUED_REGEX.search(text):
        order_status = OrderStatus.DISCONTINUED
        safety_notes.append("DISCONTINUED_OR_STOPPED_ORDER_DETECTED")
    elif event_type == MedicationEventType.WITHHELD or HOLD_REGEX.search(text):
        order_status = OrderStatus.HOLD
        safety_notes.append("HOLD_OR_WITHHELD_ORDER_DETECTED")
    elif frequency == "STAT":
        order_status = OrderStatus.STAT
    elif frequency in ("SOS", "PRN"):
        order_status = OrderStatus.PRN
    else:
        order_status = OrderStatus.ACTIVE

    high_alert = is_high_alert_drug(drug_name_verbatim)
    if high_alert:
        safety_notes.append("HIGH_ALERT_MEDICATION_DOUBLE_CHECK_REQUIRED")
    if dose_unit == "U":
        safety_notes.append("ERROR_PRONE_UNIT_ABBREVIATION_U_VERIFY_UNITS_NOT_ZERO")
    if frequency in ("QD", "QOD"):
        safety_notes.append(f"ERROR_PRONE_FREQ_ABBREVIATION_{frequency}_VERIFY_VERBATIM")
    if dose_val and re.match(r"^\d+\.0+$", str(dose_val)):
        safety_notes.append("TRAILING_ZERO_IN_DOSE_VERIFY_DECIMAL")
    if dose_val is None:
        safety_notes.append("MISSING_DOSE_VALUE_REQUIRES_VERIFICATION")
    if route is None:
        safety_notes.append("MISSING_ROUTE_REQUIRES_VERIFICATION")

    return MedicationEntry(
        med_id=med_id,
        drug_name_verbatim=drug_name_verbatim,
        dose_value=str(dose_val) if dose_val is not None else None,
        dose_unit=str(dose_unit) if dose_unit is not None else None,
        route=str(route) if route is not None else None,
        frequency=str(frequency) if frequency is not None else None,
        duration=str(duration) if duration is not None else None,
        event_date_as_written=str(event_date) if event_date is not None else None,
        timing_schedule=timing_schedule or fields.get("timing_schedule") or {},
        event_type=event_type,
        order_status=order_status,
        administration_evidenced=admin_evidenced,
        discharge_instruction_evidenced=discharge_evidenced,
        high_alert_flag=high_alert,
        safety_notes=safety_notes,
        confidence=round(float(confidence), 4),
        requires_review=True,
        verification_status="UNVERIFIED",
        evidence_anchors=[anchor],
    )
