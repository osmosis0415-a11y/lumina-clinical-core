/* The signed summary as an ABDM health record: an NRCeS "DischargeSummaryRecord" document bundle, FHIR R4, guide version 6.5.0.
   Only confirmed facts go in, in the words of the record. A code is included only when the doctor chose it. */
import {admitted, codes, dateOf, inTime, left, outTime} from './claims.js';
const P = 'https://nrces.in/ndhm/fhir/r4/StructureDefinition/', SCT = 'http://snomed.info/sct', V2 = 'http://terminology.hl7.org/CodeSystem/v2-0203';
const cc = (system, code, display) => ({coding: [{system, code, display}]}), two = n => String(n).padStart(2, '0');
const iso = (d, t) => d && `${d[0]}-${two(d[1])}-${two(d[2])}${t ? `T${two(t[0])}:${two(t[1])}:00+05:30` : ''}`;
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
/* what has to be filled in before a record can be made */
export function needs(c) {
  const i = c.identity; return [[i.name, 'the patient’s name'], [i.abha || i.abha_addr || i.uhid || i.ipno, 'an ABHA number, UHID or IP number'], [i.consultant, 'the consultant’s name'], [i.regno, 'the consultant’s registration number'], [i.hfr, 'the hospital’s facility ID (HFR)'], [dateOf(admitted(c)), 'the full admission date'], [dateOf(left(c)), 'the full discharge date']].filter(x => !x[0]).map(x => x[1]);
}
export function record(c, me, now = new Date()) {
  const miss = needs(c); if (miss.length) throw Error(`To make the ABDM record, fill in ${miss.join(', ')}.`);
  if (!c.approval) throw Error('Sign off the summary first.');
  const i = c.identity, entry = [], when = new Date(now.getTime() + 330 * 6e4).toISOString().slice(0, 19) + '+05:30', final = me.cleared && !c.practice;
  const facts = (...k) => c.facts.filter(f => f.state === 'ok' && k.includes(f.section)), words = f => [f.label, f.value].filter(Boolean).filter((x, n, a) => n || !a[1]?.toLowerCase().includes(x.toLowerCase())).join(': ');
  const add = (type, body, profile = type) => { const id = crypto.randomUUID(); entry.push({fullUrl: 'urn:uuid:' + id, resource: {resourceType: type, id, meta: {versionId: '1', lastUpdated: when, profile: [P + profile]}, ...body}}); return {reference: 'urn:uuid:' + id, display: type}; };
  const comp = add('Composition', {}, 'DischargeSummaryRecord');
  const doctor = add('Practitioner', {identifier: [{type: cc(V2, 'MD', 'Medical License number'), value: i.regno}], name: [{text: i.consultant}]});
  const hospital = add('Organization', {identifier: [{type: cc(V2, 'PRN', 'Provider number'), system: 'https://facility.abdm.gov.in', value: i.hfr}], name: me.hospital});
  const sex = facts('stay').find(f => /^(sex|gender)/i.test(f.label))?.value || i.abha_sex || '', born = dateOf(i.dob);
  const patient = add('Patient', {identifier: [i.abha && {type: cc('https://nrces.in/ndhm/fhir/r4/CodeSystem/ndhm-identifier-type-code', 'ABHA', 'Ayushman Bharat Health Account (ABHA) ID'), system: 'https://healthid.abdm.gov.in', value: i.abha}, (i.uhid || i.ipno || !i.abha) && {type: cc(V2, 'MR', 'Medical record number'), value: i.uhid || i.ipno || i.abha_addr}].filter(Boolean),
    name: [{text: i.name}], ...(i.mobile ? {telecom: [{system: 'phone', value: '+91' + i.mobile.replace(/\D/g, '').slice(-10), use: 'mobile'}]} : {}), gender: /^\s*m/i.test(sex) ? 'male' : /^\s*f/i.test(sex) ? 'female' : /^\s*(o|t)/i.test(sex) ? 'other' : 'unknown', ...(born ? {birthDate: iso(born)} : {})});
  const to = {subject: patient}, dx = codes(i.icd).map(code => ({system: 'http://hl7.org/fhir/sid/icd-10', code}));
  const diagnosis = facts('diagnosis').map((f, n) => add('Condition', {clinicalStatus: cc('http://terminology.hl7.org/CodeSystem/condition-clinical', 'active', 'Active'), code: {...(facts('diagnosis').length === 1 && dx.length ? {coding: dx} : {}), text: words(f)}, ...to}));
  /* with several diagnosis lines the app cannot know which line a code belongs to, so the codes get their own entry */
  if (facts('diagnosis').length > 1 && dx.length) diagnosis.push(add('Condition', {code: {coding: dx, text: `Final diagnosis, coded: ${dx.map(x => x.code).join(', ')}`}, ...to}));
  const visit = add('Encounter', {...(i.ipno ? {identifier: [{value: i.ipno}]} : {}), status: 'finished', class: {system: 'http://terminology.hl7.org/CodeSystem/v3-ActCode', code: 'IMP', display: 'inpatient encounter'}, subject: patient, period: {start: iso(dateOf(admitted(c)), inTime(c)), end: iso(dateOf(left(c)), outTime(c))}, serviceProvider: hospital, ...(diagnosis.length ? {diagnosis: diagnosis.map(condition => ({condition}))} : {})});
  const obs = f => add('Observation', {status: 'final', code: {text: f.label || 'Finding'}, ...to, ...(dateOf(f.date) ? {effectiveDateTime: iso(dateOf(f.date))} : {}), valueString: f.value}), cond = f => add('Condition', {code: {text: words(f)}, ...to}), section = [];
  const put = (title, code, display, refs) => { if (refs.length) section.push({title, code: cc(SCT, code, display), entry: refs}); };
  put('Chief complaints', '422843007', 'Chief complaint section', facts('complaints').map(cond));
  put('Physical examination', '425044008', 'Physical exam section', facts('exam').map(obs));
  put('Allergies', '722446000', 'Allergy record', facts('allergy').map(f => add('AllergyIntolerance', {code: {text: words(f)}, patient})));
  put('Medical history', '1003642006', 'Past medical history section', [...facts('past', 'obstetric', 'menstrual').map(cond), ...diagnosis]);
  put('Family history', '422432008', 'Family history section', facts('family').map(f => add('FamilyMemberHistory', {status: 'completed', patient, relationship: cc('http://terminology.hl7.org/CodeSystem/v3-RoleCode', 'FAMMEMB', 'family member'), condition: [{code: {text: words(f)}}]})));
  const tests = facts('investigations'); if (tests.length) put('Investigations', '721981007', 'Diagnostic studies report', [add('DiagnosticReport', {status: 'final', code: {text: 'Investigations during this stay'}, ...to, encounter: visit, resultsInterpreter: [doctor], result: tests.map(obs), conclusion: 'Results as recorded in the discharge summary. No separate conclusion was recorded.'}, 'DiagnosticReportLab')]);
  put('Procedures', '1003640003', 'History of past procedure section', facts('procedures').filter(f => !/indication/i.test(f.label)).map(f => add('Procedure', {status: /\bnot (done|performed)\b|abandon/i.test(f.value) ? 'not-done' : 'completed', code: {text: words(f)}, ...to, ...(dateOf(f.date) ? {performedDateTime: iso(dateOf(f.date))} : {})})));
  put('Medications', '1003606003', 'Medication history section', facts('dcmeds').map(f => add('MedicationRequest', {status: 'active', intent: 'order', medicationCodeableConcept: {text: words(f)}, ...to, encounter: visit, authoredOn: iso(dateOf(left(c))), requester: doctor, dosageInstruction: [{text: f.value}]})));
  const plan = facts('advice', 'followup'); if (plan.length) put('Care plan', '734163000', 'Care plan', [add('CarePlan', {status: 'active', intent: 'plan', title: 'Advice at discharge', description: plan.map(words).join('\n'), ...to})]);
  const text = c.summary.blocks.map(b => b.title ? `<p><b>${esc(b.title)}</b></p>` : b.line ? `<p>${b.line.map(([t, w]) => w ? `<b>${esc(t)}</b>` : esc(t)).join('')}</p>` : b.table ? `<table>${b.table.map(r => `<tr>${r.map(x => `<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</table>` : b.id ? `<p>${esc(b.id.flat().filter(Boolean).join('   '))}</p>` : '').join('');
  Object.assign(entry[0].resource, {language: 'en-IN', text: {status: 'generated', div: `<div xmlns="http://www.w3.org/1999/xhtml">${final ? '' : '<p><b>NOT CLEARED FOR PATIENT USE</b></p>'}${text}</div>`}, status: final ? 'final' : 'preliminary', type: cc(SCT, '373942005', 'Discharge summary'), subject: patient, encounter: visit, date: when, author: [doctor], title: final ? 'Discharge Summary' : 'Discharge Summary (practice, not cleared for patient use)', custodian: hospital, section});
  return {resourceType: 'Bundle', id: crypto.randomUUID(), meta: {versionId: '1', lastUpdated: when, profile: [P + 'DocumentBundle'], security: [{system: 'http://terminology.hl7.org/CodeSystem/v3-Confidentiality', code: 'V', display: 'very restricted'}]}, identifier: {system: 'urn:ietf:rfc:3986', value: 'urn:uuid:' + crypto.randomUUID()}, type: 'document', timestamp: when, entry};
}
