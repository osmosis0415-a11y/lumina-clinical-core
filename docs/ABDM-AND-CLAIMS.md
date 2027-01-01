# Insurance claims and ABDM

## Built (branch `feature/claims-abdm`)
- `app/web/claims.js`: claim check against the IRDAI standard discharge summary and, for Ayushman Bharat patients, Annexure 3 of the PM-JAY Claims Adjudication Manual 2.0. ICD-10 suggestions. ABHA card QR reading. It reports only: it never adds a diagnosis or chooses a code.
- `app/web/fhir.js`: the signed summary as an NRCeS `DischargeSummaryRecord` document bundle (guide 6.5.0, FHIR R4).
- Nothing is sent anywhere. Everything runs on the device.

## Limits
- The bundle was checked by script against the published NRCeS 6.5.0 profiles (required fields, fixed values, references) and base FHIR R4B models. The official HL7 validator and the ABDM sandbox have not been run.
- An ABHA number from a card is not verified with ABDM. That needs the M1 APIs.
- Diagnoses, tests and medicines are sent as text. Only doctor-chosen ICD-10 codes are coded; there are no SNOMED CT or LOINC codes yet.
- The bundle has no PDF copy of the summary yet.
- ICD-10 belongs to WHO. Check its licence terms before selling.

## To connect with ABDM
1. Register the company on the ABDM sandbox. The hospital needs a Health Facility Registry ID.
2. Host the server version in `app/lumina`. ABDM needs a secret key and a public callback address, so GitHub Pages cannot do it.
3. M1: create and verify ABHA. M2: link each admission and share records after the patient's consent.
4. Functional testing, a security audit (WASA) by an approved agency, then sandbox exit.
5. NHCX claims, which need M1 in production.

A doctor still checks the facts and signs. The patient still gives consent.
