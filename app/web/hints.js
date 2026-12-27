/* A second look: plain rules that point at likely slips. They never change, block or suggest a treatment.
   Doses are the largest single adult dose that is commonly given, in mg, set high so that only odd ones are flagged.
   A senior clinician or pharmacist should review this list before patient use. */
const DRUGS = [
  ['Pantoprazole', 'pantoprazole|pantop|pantocid|pan', 80], ['Omeprazole', 'omeprazole|omez', 80], ['Rabeprazole', 'rabeprazole|razo|rabez', 60], ['Ranitidine', 'ranitidine|rantac', 300],
  ['Paracetamol', 'paracetamol|pcm|dolo|crocin|calpol', 1000], ['Ibuprofen', 'ibuprofen|brufen', 800], ['Diclofenac', 'diclofenac|voveran', 150], ['Tramadol', 'tramadol', 300],
  ['Ceftriaxone', 'ceftriaxone|monocef', 4000], ['Cefixime', 'cefixime|taxim-?o|zifi', 400], ['Cefotaxime', 'cefotaxime|taxim', 3000], ['Metronidazole', 'metronidazole|metrogyl|flagyl', 2000],
  ['Amoxicillin', 'amoxicillin|amoxycillin|amoxyclav|augmentin|mox', 3000, 'penicillin'], ['Ampicillin', 'ampicillin', 3000, 'penicillin'], ['Piperacillin', 'piperacillin|piptaz|zosyn', 4500, 'penicillin'],
  ['Azithromycin', 'azithromycin|azithral|azee', 2000], ['Ciprofloxacin', 'ciprofloxacin|ciplox', 1000], ['Levofloxacin', 'levofloxacin|levoflox', 1000], ['Doxycycline', 'doxycycline', 300],
  ['Cotrimoxazole', 'cotrimoxazole|co-trimoxazole|septran|bactrim', 1920, 'sulfa'], ['Amikacin', 'amikacin', 1500], ['Ondansetron', 'ondansetron|emeset', 16],
  ['Metformin', 'metformin|glycomet', 1000], ['Glimepiride', 'glimepiride', 8], ['Amlodipine', 'amlodipine|amlong', 10], ['Telmisartan', 'telmisartan|telma', 80], ['Losartan', 'losartan', 150], ['Enalapril', 'enalapril', 40],
  ['Atorvastatin', 'atorvastatin|atorva', 80], ['Metoprolol', 'metoprolol', 400], ['Clopidogrel', 'clopidogrel', 600], ['Aspirin', 'aspirin|ecosprin', 1000], ['Digoxin', 'digoxin', 1],
  ['Levothyroxine', 'levothyroxine|thyroxine|thyronorm|eltroxin', .3], ['Prednisolone', 'prednisolone|wysolone', 100], ['Dexamethasone', 'dexamethasone|dexa', 40], ['Folic acid', 'folic acid|folvite', 5], ['Methotrexate', 'methotrexate|mtx|folitrax', null],
].map(([name, names, max, family]) => ({name, max, family, re: new RegExp(`\\b(?:${names})\\b`, 'i')}));
const LABS = [
  ['Haemoglobin', /^(hb|hgb|ha?emoglobin)$/, 2, 25], ['PCV', /^(pcv|hct|ha?ematocrit)$/, 6, 75], ['Potassium', /^(k|k\+|s?potassium)$/, 1.5, 9.5], ['Sodium', /^(na|na\+|s?sodium)$/, 95, 190],
  ['Creatinine', /^s?(creat|creatinine|cr|erumcreatinine)$/, .1, 30], ['Blood sugar', /^(g?rbs|fbs|ppbs)$/, 10, 1500], ['SpO2', /^spo2$/, 30, 100], ['Pulse', /^(pulse|pr|hr)$/, 20, 260], ['Bilirubin', /^(tb|totalbilirubin)$/, 0, 60],
];
const key = t => String(t).toLowerCase().replace(/[^a-z0-9+]/g, '');
const num = t => { const m = /\d+(?:\.\d+)?/.exec(String(t).replace(/(\d),(?=\d{2,3}(?:\D|$))/g, '$1')); return m ? +m[0] : null; };
const day = t => { const m = /(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})/.exec(t || ''); if (!m || m[2] > 12 || m[1] > 31) return null; return Date.UTC(+m[3] % 100 + 2000, m[2] - 1, +m[1]) / 864e5; };
function dose(text, re) {
  const at = re.exec(text); if (!at || /\/\s*kg|infusion/i.test(text)) return null;
  const m = /^[^+/]{0,30}?(\d+(?:[.,]\d+)?|\.\d+)\s*(mcg|µg|ug|mg|gms?|g)\b/i.exec(text.slice(at.index + at[0].length)); if (!m) return null;
  const n = +m[1].replace(',', m[1].split(',')[1]?.length === 3 ? '' : '.'), u = m[2].toLowerCase();
  return {mg: /^(mcg|µg|ug)$/.test(u) ? n / 1000 : u[0] === 'g' ? n * 1000 : n, said: `${m[1]} ${m[2]}`};
}
/* ways of writing a dose that have caused harm, from the error-prone lists of ISMP and ISMP Canada */
const RISKY = [
  [/(\d)\s*u\b(?!\/)/gi, 'The U can be read as a zero.', '$1 units'], [/(^|[^\d.])(\.\d+\s*(?:mg|mcg|gm?|ml|units?)\b)/gi, 'The dose starts with a decimal point, which is easy to miss.', '$10$2'],
  [/(\d)\.0+(?=\s*(?:mg|mcg|gm?|ml|units?)\b)/gi, 'The “.0” can be read as ten times the dose.', '$1'], [/(\d)\s*(?:µg|μg|ug)\b/gi, 'µg can be read as mg.', '$1 mcg'],
  [/\bq\.?o\.?d\b\.?/gi, 'QOD can be read as daily.', 'every other day'], [/\bq\.?d\b\.?/gi, 'QD can be read as four times a day.', 'daily'],
];
const DRUG_SHORT = /\b(MS|MSO4|MGSO4|MTX|HCT|HCTZ|AZT|CPZ|TXA|PTU)\b/;
/* returns [{ids, text, fix}] */
export function hints(c) {
  const out = [], fs = c.facts.filter(f => f.state !== 'no'), of = (...k) => fs.filter(f => k.includes(f.section)), say = (f, text, fix) => out.push({ids: f.map(f => f.id), text, fix});
  const meds = of('treatment', 'dcmeds'), found = new Map();
  for (const f of meds) for (const d of DRUGS) {
    if (!d.re.test(`${f.label} ${f.value}`)) continue;
    if (d.name === 'Cefotaxime' && DRUGS.find(x => x.name === 'Cefixime').re.test(f.value)) continue;
    found.set(d.name, [...(found.get(d.name) || []), f]);
    const q = dose(f.value, d.re.test(f.value) ? d.re : /^/);
    if (q && d.max && q.mg > d.max) say([f], `${q.said} is more than the usual adult dose of ${d.name.toLowerCase()}. Check the photo.`);
    if (d.name === 'Methotrexate' && /\b(od|bd|tds|tid|qid|daily|once a day|1-0-0|0-0-1|0-1-0|1-0-1|1-1-1)\b/i.test(f.value) && !/week/i.test(f.value)) say([f], 'Methotrexate is usually given once a week, not daily. Check the photo.');
  }
  const bare = meds.filter(f => /^(tab|cap|inj|syp|syr)\.?\s*[a-z][a-z .-]*?\s\d+(\.\d+)?(?![\d.])(?!\s*[-/x\u00d7]\s*\d)/i.test(f.value.trim()) && !/\d\s*(mcg|\u00b5g|ug|mg|gms?|g|ml|iu|units?|u|%|meq|mmol|drops?|puffs?|amps?|vials?|sachets?|tsp|k)\b/i.test(f.value));
  if (bare.length) say(bare, bare.length > 1 ? `${bare.length} medicines have a dose with no unit. Add mg, mcg, g or ml if the sheet shows it.` : 'This dose has no unit. Add mg, mcg, g or ml if the sheet shows it.');
  for (const f of meds) {
    let fix = f.value; const why = [];      // safer wording for the same dose, put in only if the person taps it
    for (const [re, text, to] of RISKY) { const next = fix.replace(re, (...m) => to.replace(/\$(\d)/g, (_, i) => m[i])); if (next !== fix) { why.push(text); fix = next; } }
    if (why.length) say([f], why.join(' '), fix);
    const s = DRUG_SHORT.exec(f.value.toUpperCase()); if (s && (f.section === 'dcmeds' || /^(MS|HCT|AZT|CPZ)$/.test(s[1]))) say([f], `${s[1]} can be taken for another drug. Write the name in full.`);
  }
  const allergy = of('allergy').filter(f => !/\b(nkda|no|nil|not|none)\b/i.test(f.value));
  for (const [family, re, label] of [['penicillin', /penicillin|amox|ampi|augmentin/i, 'penicillin'], ['sulfa', /sul(f|ph)a|septran|cotrimoxazole/i, 'sulfa drugs']]) {
    const a = allergy.find(f => re.test(`${f.label} ${f.value}`));
    if (a) for (const d of DRUGS.filter(d => d.family === family)) for (const f of found.get(d.name) || []) say([f], `The allergy section mentions ${label}. ${d.name} belongs to that group.`);
  }
  for (const a of allergy) for (const d of DRUGS) if (d.re.test(`${a.label} ${a.value}`)) for (const f of found.get(d.name) || []) if (!d.family) say([f], `The allergy section mentions ${d.name.toLowerCase()}.`);
  for (const [name, list] of found) { const home = list.filter(f => f.section === 'dcmeds'); if (home.length > 1) say(home, `${name} is in the discharge medicines ${home.length} times.`); }
  if (of('dcmeds').length && c.pages.every(p => !['queued', 'reading'].includes(p.status))) for (const f of of('past')) if (!/\b(no|not|nil|stopped|discontinued)\b/i.test(f.value)) for (const d of DRUGS) if (d.re.test(f.value) && !(found.get(d.name) || []).some(m => m.section === 'dcmeds')) say([f], `${d.name} is in the past history but not in the discharge medicines. Was it stopped?`);
  const lab = (re, f) => re.test(key(f.label));
  for (const f of of('investigations', 'exam')) {
    for (const [name, re, low, high] of LABS) { const n = lab(re, f) ? num(f.value) : null; if (n != null && (n < low || n > high)) say([f], `${name} ${n} is very unlikely. Check the digits.`); }
    const bp = /^bp$|bloodpressure/.test(key(f.label)) && /(\d{2,3})\s*\/\s*(\d{2,3})/.exec(f.value); if (bp && (+bp[1] <= +bp[2] || +bp[1] > 300)) say([f], 'This blood pressure is very unlikely. Check the digits.');
  }
  for (const h of of('investigations').filter(f => lab(LABS[0][1], f))) for (const p of of('investigations').filter(f => lab(LABS[1][1], f) && key(f.date) === key(h.date))) { const a = num(h.value), b = num(p.value); if (a && b && (b / a < 2 || b / a > 4.2)) say([h, p], `Hb ${a} and PCV ${b} don’t fit together. PCV is usually about three times Hb.`); }
  const stay = re => of('stay').find(f => re.test(key(f.label))), inn = stay(/admi|^doa/), gone = stay(/discharge|^dod/), a = day(inn?.value), z = day(gone?.value || c.identity.dod);
  if (a && z && z < a) say([inn, gone].filter(Boolean), 'The discharge date is before the admission date.');
  if (a && z && z - a > 120) say([inn, gone].filter(Boolean), `That is a stay of ${z - a} days. Check both dates.`);
  if (a) for (const f of of('treatment', 'course', 'procedures')) { const d = day(f.date); if (d && (d < a - 1 || (z && d > z))) say([f], `The date ${f.date} is outside the hospital stay.`); }
  /* the same thing written as done in one place and not done in another */
  const done = new Map();
  for (const f of of('procedures', 'course', 'diagnosis', 'obstetric', 'investigations', 'treatment', 'advice')) for (const part of f.value.replace(/\bb\/l\b|\bbilateral\b/gi, ' ').split(/[/.,;\n]|\band\b|\bwith\b/i)) {
    if (!/\bdone\b/i.test(part)) continue;
    const what = part.toLowerCase().replace(/\b(not|no|done|was|were|is|has|been)\b/g, ' ').replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim(), no = /\bnot\b|\bno\b/i.test(part), was = done.get(what);
    if (!what) continue;
    if (was && was.no !== no) say([was.f, f], `One page says ${what} was done and another says it was NOT done. Find out which is right before the patient leaves.`); else if (!was) done.set(what, {f, no});
  }
  const text = of('menstrual').map(f => `${f.label} ${f.value}`).join(' ; '), lmp = day(/lmp\D{0,12}([\d/.-]+)/i.exec(text)?.[1]), edd = day(/edd\D{0,12}([\d/.-]+)/i.exec(text)?.[1]);
  if (lmp && edd && Math.abs(edd - lmp - 280) > 14) say(of('menstrual').filter(f => /lmp|edd/i.test(f.label + f.value)), 'The EDD is not about 40 weeks after the LMP. Check both dates.');
  return out;
}
