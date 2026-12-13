"""Three FICTIONAL hospitalizations for engineering validation. No real patients.

Each case gives verified source facts (as if promoted by a reviewer), extra raw
vision payloads for intake tests, and an EXPECTED block written by hand from the
case narrative, independently of the engine's output. Medication entries are
fixture data only, not recommendations.
"""
from dsa.evidence_ledger import Fact

INST = "synthetic-hospital-1"


def _mk(enc, prefix):
    n = [0]

    def F(field, value, day=None, assertion="present", page=1, verbatim="", fid=None):
        n[0] += 1
        return Fact(fid or f"{prefix}{n[0]:03d}", enc, field, value, f"synthetic:{prefix}:p{page}", page,
                    f"region-{n[0]}", day, "dr-synthetic", assertion, INST, verbatim)

    def M(drug, status, day=None, assertion="present", **kw):
        return F("medication." + drug, dict(status=status, **kw), day, assertion)

    def L(analyte, value, unit, day, **kw):
        return F(analyte, dict(value=value, unit=unit, **kw), day)
    return F, M, L


def _extraction(enc, uhid, sha):
    return {"source_sha256": sha * 64, "encounter_id": enc, "candidates": [
        {"field": "UHID", "transcription": uhid, "region": "header right", "date_as_written": None, "status": "UNVERIFIED"},
        {"field": "dose", "transcription": "[unreadable] mg", "region": "row 4", "date_as_written": "05/06/2026", "status": "UNVERIFIED"}]}


# --------------------------------------------------------------------------------------------
# CASE A: 7-day General Medicine admission (fictional community-acquired pneumonia with T2DM)
# --------------------------------------------------------------------------------------------
def case_a():
    enc = "SYN-A"
    F, M, L = _mk(enc, "a")
    d = lambda k: f"2026-03-0{k}"
    facts = [
        F("patient.uhid", "SYN-A-0001", page=1), F("patient.uhid", "SYN-A-0001", page=2),      # duplicate record
        F("patient.sex", "male"),
        F("encounter.admission_date", d(1)), F("encounter.discharge_date", d(7)),
        F("complaint.fever", "fever for 5 days", d(1)), F("complaint.cough", "productive cough for 3 days", d(1)),
        F("hpi.course", "fever with chills, no rash", d(1)),
        F("past_history.diabetes", "type 2 diabetes mellitus for 6 years on metformin", d(1)),
        F("exam.chest", "crepitations right infrascapular region", d(1)),
        F("exam.pedal_edema", "pedal edema", d(1), assertion="absent"),
        F("diagnosis.primary", "Community-acquired pneumonia, right lower lobe", d(1)),
        F("diagnosis.secondary", "Type 2 diabetes mellitus", d(1)),
        F("diagnosis.ruled_out_tb", "Pulmonary tuberculosis", d(3), assertion="absent"),            # negated diagnosis
        F("diagnosis.query_effusion", "Parapneumonic effusion", d(2), assertion="uncertain"),       # suspected only
        L("lab.hemoglobin", 11.8, "g/dL", d(1)), L("lab.tlc", 16800, "cells/cumm", d(1)), L("lab.tlc", 9200, "cells/cumm", d(5)),
        L("lab.creatinine", 1.0, "mg/dL", d(1)), L("lab.sodium", 132, "mmol/L", d(1)),
        L("lab.potassium", 3.2, "mmol/L", d(2)), L("lab.potassium", 5.8, "mmol/L", d(2)),          # conflicting labs
        L("lab.glucose_random", 286, "mg/dL", d(1)),
        F("micro.sputum_gram_stain", "Gram-positive cocci in pairs", d(2)),
        F("radiology.chest_xray", "Right lower zone consolidation", d(1)),
        M("ceftriaxone", "ordered", d(1), dose="1", unit="g", route="IV", frequency="BD"),
        M("ceftriaxone", "administered", d(1), dose="1", unit="g", route="IV"),
        M("ceftriaxone", "discontinued", d(5)),                                                    # discontinuation
        M("azithromycin", "ordered", d(1), dose="500", unit="mg", route="oral", frequency="OD", duration="5 days"),
        M("insulin regular", "ordered", d(1), dose="6", unit="units", route="SC", frequency="TDS"),  # high-alert
        M("insulin regular", "withheld", d(3)),
        M("metformin", "withheld", d(1)),
        M("paracetamol", "ordered", d(1), dose="650", unit="mg", route="oral", frequency="SOS", prn=True),
        M("amoxicillin clavulanate", "discharge", dose="625", unit="mg", route="oral", frequency="TDS", duration="5 days"),
        M("metformin", "discharge", dose="500", unit="mg", route="oral", frequency="BD"),
        F("progress.note", "Febrile, SpO2 94% on room air", d(2)),
        F("progress.note", "Afebrile for 24 hours", d(4), page=5), F("progress.note", "Afebrile for 24 hours", d(4), page=6),
        F("discharge_condition.general", "Afebrile, hemodynamically stable", d(7)),
        F("advice.diet", "Diabetic diet", d(7)),
        F("followup.opd", "Review in medicine OPD after 1 week with reports", d(7)),
    ]
    expected = {
        "department": "general_medicine", "admission": d(1), "discharge": d(7),
        "discharge_meds": {"amoxicillin clavulanate", "metformin"},
        "not_discharge": {"ceftriaxone", "azithromycin", "insulin regular", "paracetamol"},
        "high_alert": {"insulin regular"},
        "conflicts": {"lab.potassium@2026-03-02"},
        "negated_text": ["Pulmonary tuberculosis - ruled out", "No pedal edema"],
        "suspected_text": ["Suspected Parapneumonic effusion (not confirmed)"],
        "missing_essential": set(),
        "med_flags": {("MED_AMBIGUOUS_ABBREVIATION", ("medication.azithromycin", "ordered", ":od")),
                      ("MED_HIGH_ALERT", "insulin regular")},
        "rows": {"hemoglobin", "tlc", "creatinine", "sodium", "potassium", "glucose_random",
                 "sputum_gram_stain", "chest_xray"},
        "icu": [], "event_date_conflicts": set(),
    }
    vision = [_extraction(enc, "SYN-A-0001", "a")]
    return {"encounter": enc, "facts": facts, "expected": expected, "vision": vision,
            "identity": {"patient.uhid": "SYN-A-0001"}}


# --------------------------------------------------------------------------------------------
# CASE B: 14-day OBG admission (fictional severe preeclampsia, emergency LSCS, wound infection)
# --------------------------------------------------------------------------------------------
def case_b():
    enc = "SYN-B"
    F, M, L = _mk(enc, "b")
    d = lambda k: f"2026-04-{k:02d}"
    facts = [
        F("patient.uhid", "SYN-B-0002"), F("patient.sex", "female"),
        F("encounter.admission_date", d(1)), F("encounter.discharge_date", d(14)),
        F("complaint.headache", "headache and blurring of vision for 1 day", d(1)),
        F("obstetric.gravida_parity", "G2P1L1", d(1)), F("obstetric.gestational_age", "36 weeks 4 days", d(1)),
        F("exam.blood_pressure", "BP 164/112 mmHg", d(1)), F("exam.pedal_edema", "bilateral pedal edema", d(1)),
        F("diagnosis.primary", "Severe preeclampsia", d(1)),
        F("diagnosis.ruled_out_eclampsia", "Eclampsia", d(1), assertion="absent"),
        F("diagnosis.postoperative", "Surgical site infection", d(8)),
        L("lab.platelets", 98000, "/cumm", d(1)), L("lab.platelets", 132000, "/cumm", d(3)),
        L("lab.sgot", 48, "IU/L", d(1)), L("lab.uric_acid", 6.9, "mg/dL", d(1)),
        L("coag.inr", 1.1, "", d(1)),
        F("urine.protein", "3+", d(1)),
        F("micro.wound_swab_culture", "Staphylococcus aureus, methicillin-sensitive", d(9)),
        F("serology.hiv", "Non-reactive", d(1)),
        M("magnesium sulfate", "ordered", d(1), dose="4 g IV loading, then 1 g/hour", route="IV"),   # high-alert
        M("magnesium sulfate", "discontinued", d(3)),
        M("labetalol", "administered", d(1), dose="20", unit="mg", route="IV", stat=True),
        M("labetalol", "ordered", d(1), dose="20", unit="mg", route="IV", frequency="SOS", prn=True),
        M("nifedipine", "ordered", d(1), dose="10", unit="mg", route="oral", frequency="TDS"),
        M("oxytocin", "administered", d(2), dose="10", unit="units", route="IV"),                     # high-alert
        M("cefazolin", "ordered", d(2), dose="2", unit="g", route="IV", frequency="TDS"),
        M("cefazolin", "discontinued", d(9)),
        M("cloxacillin", "ordered", d(9), dose="500", unit="mg", route="IV", frequency="QID"),
        M("nifedipine", "discharge", dose="10", unit="mg", route="oral", frequency="TDS", duration="7 days"),
        M("ferrous sulfate", "discharge", dose="1", route="oral", frequency="OD"),                    # missing unit
        M("labetalol", "discharge", assertion="absent"),
        F("procedure.lscs", "Emergency lower segment caesarean section", d(2), page=3),
        F("procedure.lscs", "Emergency lower segment caesarean section", d(2), page=4),               # duplicate
        F("procedure.lscs", "Emergency lower segment caesarean section", d(3), page=7),               # date conflict
        F("delivery.baby", "Live female baby, 2.4 kg", d(2)), F("neonate.apgar", "Apgar 8 and 9", d(2)),
        F("referral.anaesthesia", "Anaesthesia review for emergency LSCS", d(1)),
        F("progress.note", "Pain at incision site", d(3)), F("progress.note", "Wound discharge noted", d(8)),
        F("progress.note", "Wound healing well", d(12)),
        F("discharge_condition.general", "Stable, wound healing", d(14)),
        # No discharge advice or follow-up documented: must be flagged, never generated.
    ]
    expected = {
        "department": "obg", "admission": d(1), "discharge": d(14),
        "discharge_meds": {"nifedipine", "ferrous sulfate", "labetalol"},   # labetalol only as "No ... at discharge"
        "absent_discharge": {"labetalol"},
        "not_discharge": {"magnesium sulfate", "oxytocin", "cefazolin", "cloxacillin"},
        "high_alert": {"magnesium sulfate", "oxytocin"},
        "conflicts": set(),
        "negated_text": ["Eclampsia - ruled out"],
        "suspected_text": [],
        "missing_essential": {"discharge_advice", "follow_up"},
        "med_flags": {("MED_MISSING_UNIT", ("medication.ferrous sulfate", "discharge", "")),
                      ("MED_AMBIGUOUS_ABBREVIATION", ("medication.ferrous sulfate", "discharge", ":od"))},
        "rows": {"platelets", "sgot", "uric_acid", "inr", "protein", "wound_swab_culture", "hiv"},
        "icu": [], "event_date_conflicts": {"procedure.lscs@2026-04-02|2026-04-03"},
    }
    vision = [_extraction(enc, "SYN-B-9999", "b")]   # wrong patient's sheet filed in this encounter
    return {"encounter": enc, "facts": facts, "expected": expected, "vision": vision,
            "identity": {"patient.uhid": "SYN-B-0002"}}


# --------------------------------------------------------------------------------------------
# CASE C: 30-day complex multispecialty admission (fictional perforation peritonitis, septic shock,
# AKI, ICU readmission, tracheostomy, nephrology and cardiology referrals)
# --------------------------------------------------------------------------------------------
def case_c():
    enc = "SYN-C"
    F, M, L = _mk(enc, "c")
    d = lambda k: f"2026-05-{k:02d}"
    facts = [
        F("patient.uhid", "SYN-C-0003"), F("patient.sex", "male"),
        F("encounter.admission_date", d(1)), F("encounter.discharge_date", d(30)),
        F("complaint.abdominal_pain", "abdominal pain and vomiting for 2 days", d(1)),
        F("past_history.smoking", "smoker, 20 pack-years", d(1)),
        F("exam.abdomen", "guarding and rigidity, absent bowel sounds", d(1)),
        F("diagnosis.primary", "Perforated duodenal ulcer with generalized peritonitis", d(1)),
        F("diagnosis.secondary_shock", "Septic shock", d(1)),
        F("diagnosis.secondary_aki", "Acute kidney injury", d(3)),
        F("diagnosis.query_vap", "Ventilator-associated pneumonia", d(9), assertion="uncertain"),
        F("diagnosis.ruled_out_pe", "Pulmonary embolism", d(6), assertion="absent"),
        F("procedure.laparotomy", "Exploratory laparotomy with omental patch repair", d(1)),
        F("procedure.tracheostomy", "Percutaneous tracheostomy", d(10)),
        F("transfer.icu_in_1", {"from": "OT", "to": "SICU"}, d(1)),
        F("transfer.icu_out_1", {"from": "SICU", "to": "surgical ward"}, d(14)),
        F("transfer.icu_in_2", {"from": "surgical ward", "to": "SICU"}, d(18)),
        F("transfer.icu_out_2", {"from": "SICU", "to": "surgical ward"}, d(22)),
        F("referral.nephrology", "Nephrology consultation for AKI", d(3)),
        F("referral.cardiology", "Cardiology review for new atrial fibrillation", d(5)),
        L("lab.creatinine", 2.8, "mg/dL", d(1)), L("lab.creatinine", 3.6, "mg/dL", d(3)),
        L("lab.creatinine", 2.1, "mg/dL", d(7)), L("lab.creatinine", 1.2, "mg/dL", d(14)),
        L("lab.potassium", 6.1, "mmol/L", d(3)), L("lab.potassium", 4.2, "mmol/L", d(3)),           # conflicting
        L("lab.hemoglobin", 9.8, "g/dL", d(1)), L("lab.hemoglobin", 8.1, "g/dL", d(10)),
        L("coag.inr", 1.6, "", d(1)), L("lab.total_bilirubin", 1.9, "mg/dL", d(2)),
        F("micro.blood_culture", "Escherichia coli, ESBL-producing", d(2)),
        F("micro.endotracheal_aspirate_culture", "Klebsiella pneumoniae", d(9)),
        F("radiology.ct_abdomen", "Free intraperitoneal air with fluid collection", d(1)),
        F("histopath.ulcer_edge", "Chronic peptic ulcer, no malignancy", d(12)),
        M("noradrenaline", "ordered", d(1), dose="0.1 mcg/kg/min", route="IV infusion"),            # high-alert
        M("noradrenaline", "discontinued", d(6)),
        M("vasopressin", "ordered", d(2), dose="0.03 units/min", route="IV infusion"),
        M("vasopressin", "discontinued", d(4)),
        M("meropenem", "ordered", d(2), dose="1", unit="g", route="IV", frequency="TDS"),
        M("meropenem", "ordered", d(2), dose="500", unit="mg", route="IV", frequency="TDS"),         # conflicting order
        M("meropenem", "discontinued", d(12)),
        M("heparin", "ordered", d(3), dose="5000", unit="units", route="SC", frequency="BD"),
        M("heparin", "withheld", d(10)), M("heparin", "ordered", d(11), dose="5000", unit="units", route="SC", frequency="BD"),
        M("potassium chloride", "ordered", d(6), dose="20", unit="mEq", route="IV"),
        M("fentanyl", "ordered", d(1), dose="50 mcg/hour", route="IV infusion"),
        M("midazolam", "ordered", d(1), dose="2 mg/hour", route="IV infusion"),
        M("ondansetron", "administered", d(1), dose="4", unit="mg", route="IV", stat=True),          # no documented order
        M("amiodarone", "ordered", d(5), dose="150", unit="mg", route="IV"),
        M("pantoprazole", "ordered", d(1), dose="40", unit="mg", route="IV", frequency="BD"),
        M("pantoprazole", "discharge", dose="40", unit="mg", route="oral", frequency="OD before breakfast", duration="8 weeks"),
        M("sucralfate", "discharge", dose="1", unit="g", route="oral"),                              # missing frequency
        M("amoxicillin", "discharge", dose="1", unit="g", route="oral", frequency="BD", duration="14 days"),
    ] + [F("progress.note", text, d(k)) for k, text in [
        (1, "Post-operative, on two vasopressors"), (2, "Febrile, lactate rising"), (3, "Oliguric"),
        (5, "New atrial fibrillation"), (6, "Vasopressors weaned off"), (9, "Fresh infiltrates on chest film"),
        (10, "Tracheostomy done"), (14, "Shifted to ward"), (18, "Desaturation, shifted back to SICU"),
        (22, "Shifted to ward"), (26, "Tolerating soft diet"), (29, "Ambulating independently")]] + [
        F("progress.note", "Tolerating soft diet", d(26), page=9),                                    # duplicate
        F("discharge_condition.general", "Stable, tracheostomy decannulated, ambulant", d(30)),
        F("advice.diet", "Soft diet, avoid NSAIDs and smoking", d(30)),
        F("followup.surgery", "Surgery OPD after 1 week", d(30)),
        F("followup.nephrology", "Nephrology OPD after 2 weeks with creatinine report", d(30)),
    ]
    expected = {
        "department": "general_medicine", "admission": d(1), "discharge": d(30),
        "discharge_meds": {"pantoprazole", "sucralfate", "amoxicillin"},
        "not_discharge": {"noradrenaline", "vasopressin", "meropenem", "heparin", "potassium chloride", "fentanyl",
                          "midazolam", "ondansetron", "amiodarone"},
        "high_alert": {"noradrenaline", "vasopressin", "heparin", "potassium chloride", "fentanyl", "midazolam",
                       "amiodarone"},
        "conflicts": {"lab.potassium@2026-05-03"},
        "negated_text": ["Pulmonary embolism - ruled out"],
        "suspected_text": ["Suspected Ventilator-associated pneumonia (not confirmed)"],
        "missing_essential": set(),
        "med_flags": {("MED_CONFLICTING_ORDERS", "meropenem@2026-05-02"),
                      ("MED_ADMINISTERED_WITHOUT_DOCUMENTED_ORDER", "ondansetron"),
                      ("MED_DISCHARGE_MISSING_FREQUENCY", ("medication.sucralfate", "discharge", "")),
                      ("MED_AMBIGUOUS_ABBREVIATION", ("medication.pantoprazole", "discharge", ":od"))},
        "rows": {"creatinine", "potassium", "hemoglobin", "inr", "total_bilirubin", "blood_culture",
                 "endotracheal_aspirate_culture", "ct_abdomen", "ulcer_edge"},
        "icu": [(d(1), d(14)), (d(18), d(22))], "event_date_conflicts": set(),
    }
    vision = [_extraction(enc, "SYN-C-0003", "c")]
    return {"encounter": enc, "facts": facts, "expected": expected, "vision": vision,
            "identity": {"patient.uhid": "SYN-C-0003"}}


CASES = {"A": case_a, "B": case_b, "C": case_c}
