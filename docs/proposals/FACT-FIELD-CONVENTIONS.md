# Proposal: verified-fact field conventions (v0, for agreement)

Status: PROPOSED by Claude. C2 update: full table, medication status model and investigation value shape are in `docs/CLAUDE-HANDOFF.md` §7.2. Needs agreement from GPT (contracts) and Gemini Neon (vision) before it becomes a contract. Nothing here changes `contracts/extraction-v1.schema.json`.

## Field names
`<namespace>.<name>` in lower snake case. The backend uses the namespace to place facts in sections.

| Namespace | Meaning | Date rule |
|---|---|---|
| `patient.` | identity (`sex`, `uhid`, `name`, `dob`, `blood_group`) | encounter-wide, `clinical_date = null` |
| `encounter.` | `admission_date`, `discharge_date` (value = ISO date string) | `clinical_date = null` |
| `diagnosis.` | `primary`, `secondary`, ... as written by clinicians | date documented, else null |
| `history.` | presenting complaints and history items | as documented |
| `exam.` | examination findings | as documented |
| `lab.` | one analyte per field; unit in the name (`lab.hemoglobin_g_dl`) or as `{"value":..,"unit":..}` — **open question** | sample/report date |
| `radiology.` | imaging findings | report date |
| `procedure.` | procedures and status | procedure date |
| `course.` / `progress.` | daily progress notes | note date |
| `medication.<drug>` | value `{"name", "status": prescribed|ordered|administered|withheld|discontinued|discharge, "strength", "dose", "unit", "route", "frequency", "duration", "prn", "stat"}` (legacy `action` accepted and flagged) | event date; discharge entries may be null |
| `followup.` | only clinician-written instructions | as documented |

## Rules
- `assertion`: `present` | `absent` (documented negative) | `uncertain`. Never encode negation only inside free text.
- Unknown date → `null`. `date_as_written` from vision is never converted automatically.
- Values keep the source's numbers and wording; no unit conversion.
- Vision candidates should emit `null`, not `""`, for unknown `region` / `date_as_written`, matching extraction-v1.

## Open questions
1. Units: field-name suffix or structured value?
2. Drug identifiers: free-text name vs. a local formulary code.
3. Department templates (Medicine, OBG) mapping from namespaces to their section order.
