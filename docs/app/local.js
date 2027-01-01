/* Everything the server does, done on this device instead. Records are encrypted with the owner's password. */
import {FIRST, SECOND, CLOSE_UPS, COURSE, FIRST_SCHEMA, SECOND_SCHEMA, SECTIONS, IDENTITY, USUAL, CLAIM, PANELS} from './reader.js';

const CRITICAL = new Set(['allergy', 'admdx', 'diagnosis', 'investigations', 'treatment', 'dcmeds', 'procedures']);
const ESSENTIAL = ['allergy', 'diagnosis', 'condition', 'dcmeds', 'advice', 'followup'];
const MODELS = ['claude-opus-5-6', 'claude-sonnet-5-6'], KEEP_DAYS = 30, IDLE_MINUTES = 30, MAX_PAGES = 60;
const stop = (status, message) => { throw Object.assign(Error(message), {status}); };
const id = () => crypto.randomUUID().replaceAll('-', '');

/* ---- clinical rules: the same as lumina/clinical.py (tests/test_pages.py compares the two) */
export const norm = t => String(t ?? '').toLowerCase().replace(/[^\p{L}\p{N}_.]+/gu, ' ').trim();
export const numbers = t => (String(t ?? '').replace(/(?<=\d),(?=\d{2,3}(?:\D|$))/g, '').match(/\d+(?:\.\d+)?/g) || []).map(n => String(+n));
const words = t => String(t).toLowerCase().replace(/[^a-z%]+/g, ' ').trim().split(' ').filter(Boolean);
const NEG = /\b(no|not|nil|non|never|without|absent|negative|denies|nkda)\b/;
function similar(a, b) {
  let row = Array.from({length: b.length + 1}, (_, i) => i);
  for (let i = 1; i <= a.length; i++) { const next = [i]; for (let j = 1; j <= b.length; j++) next.push(Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] !== b[j - 1]))); row = next; }
  return 1 - row[b.length] / Math.max(a.length, b.length, 1);
}
export function agree(section, label, first, second) {
  if (numbers(first).join() !== numbers(second).join() || NEG.test(norm(first)) !== NEG.test(norm(second))) return false;
  const a = words(first), b = words(second), l = words(label), eq = (x, y) => x.join(' ') === y.join(' ');
  if (eq(a, b) || eq([...l, ...a], b) || eq(a, [...l, ...b])) return true;
  if (CRITICAL.has(section)) return a.length === b.length && a.every((x, i) => x === b[i] || (Math.min(x.length, b[i].length) > 4 && similar(x, b[i]) >= .85));
  return similar(a.join(' ').slice(0, 600), b.join(' ').slice(0, 600)) >= .6;
}
const OWN = new Set(['allergy', 'dcmeds']);
const ownCheck = f => !f.sure || f.second !== 'same' || OWN.has(f.section);
const dateKey = t => { const m = /(\d{1,2})\D+(\d{1,2})(?:\D+(\d{2,4}))?/.exec(t || ''); return m ? (+(m[3] || 0) % 100) * 1e4 + +m[2] * 100 + +m[1] : 0; };
const key3 = f => [f.section, norm(f.label), norm(f.date), norm(f.value)].join('|');
const BY_DATE = ['investigations', 'procedures', 'treatment', 'course'];
const ymd = t => { const k = dateKey(t); return [Math.floor(k / 1e4), Math.floor(k / 100) % 100, k % 100]; };
/* a date written without its year takes the year of the nearest full date in the case */
function withYear(text, facts) {
  let [y, m, d] = ymd(text);
  if (m && !y) { let best = null; for (const [fy, fm] of facts.map(f => ymd(f.date)).filter(k => k[0])) for (const s of [-1, 0, 1]) { const gap = Math.abs((fy + s) * 12 + m - (fy * 12 + fm)); if (!best || gap < best[0] || (gap === best[0] && fy + s < best[1])) best = [gap, fy + s]; } y = best ? best[1] : 0; }
  return y * 1e4 + m * 100 + d;
}
export function confirmed(facts, section) {
  const seen = new Set(), undated = f => ymd(f.date)[1] ? 0 : 1, order = (a, b) => BY_DATE.includes(section) ? undated(a) - undated(b) || withYear(a.date, facts) - withYear(b.date, facts) : 0;
  return facts.filter(f => f.state === 'ok' && f.section === section).map((f, i) => [f, i]).sort((a, b) => order(a[0], b[0]) || a[1] - b[1]).map(x => x[0]).filter(f => !seen.has(key3(f)) && seen.add(key3(f)));
}
const differ = pages => ['initials', 'age', 'sex'].some(k => new Set(pages.map(p => String(p.patient?.[k] || '').toUpperCase().replace(/[^A-Z0-9]/g, '')).filter(Boolean)).size > 1);
export function stray(course, facts) {
  const have = new Set(facts.filter(f => f.state === 'ok').flatMap(f => numbers(`${f.value} ${f.date} ${f.label}`)));
  return [...new Set(numbers(course))].filter(n => !have.has(n));
}
const missing = (facts, none) => ESSENTIAL.filter(s => !facts.some(f => f.section === s && f.state !== 'no') && !none.includes(s));
export function blockers(facts, pages, course, none, samePatient) {
  const out = [], left = facts.filter(f => f.state === 'todo').length, groups = {};
  if (!facts.length) out.push('No case sheet has been read yet.');
  if (left) out.push(`${left} fact${left > 1 ? 's are' : ' is'} not checked yet.`);
  if (pages.some(p => p.status !== 'done')) out.push('Some pages have not been read.');
  if (differ(pages) && !samePatient) out.push('The pages may belong to different patients.');
  for (const f of facts) if (f.state === 'ok' && norm(f.label) && ['stay', 'investigations', 'allergy'].includes(f.section)) (groups[[f.section, norm(f.label), norm(f.date)].join('|')] ??= []).push(f);
  for (const g of Object.values(groups)) if (new Set(g.map(f => norm(f.value))).size > 1) out.push(`${g[0].label || SECTIONS[g[0].section]} has different values${g[0].date ? ' on ' + g[0].date : ''}: ${g.map(f => f.value).join(' and ')}. Correct or remove one, or add the time to its label.`);
  const odd = stray(course, facts);
  if (odd.length) out.push(`The hospital course has numbers that are not in the confirmed facts: ${odd.join(', ')}.`);
  return [...out, ...missing(facts, none).map(s => `${SECTIONS[s]}: not found. Add it, or mark it as not documented.`)];
}
const PLAIN = ['dcmeds', 'treatment', 'advice', 'followup', 'admdx', 'diagnosis'];
function line(f) {
  const v = f.value.trim(), l = f.label.trim();
  const said = ['allergy', 'condition'].includes(f.section) && /^(allerg|condition|status)/.test(norm(l));
  return PLAIN.includes(f.section) || said || !l || norm(v).includes(norm(l)) ? v : `${l}: ${v}`;
}
const dated = f => (f.date && f.section !== 'dcmeds' ? `${f.date}: ` : '') + line(f);
function testOf(label, value) {
  const again = /^(repeat|rpt)\b[\s:.-]*/i.exec(label.trim()), key = label.trim().slice(again ? again[0].length : 0).toLowerCase().replace(/[^a-z0-9:+-]/g, '');
  if (key === 'ct' && !/\d\s*(min|sec|m\b|s\b|'|")/.test(value.toLowerCase())) return [null, false];      // a CT scan, not a clotting time
  for (const [p, [, cols]] of PANELS.entries()) for (const [c, [, names]] of cols.entries()) if (names.includes(key)) return [[p, c], !!again];
  return [null, false];
}
/* one row for one day however its date is written; a repeat test gets its own row */
function dayOf(f, again) {
  const plain = /^\d{1,2}\D\d{1,2}(\D\d{2,4})?$/.test(f.date.trim()), date = plain ? f.date.trim().replace(/\D/g, '/') : f.date.trim();
  return [`${plain ? dateKey(date) : date}|${again ? 1 : 0}`, again ? (date ? `${date} (repeat)` : 'Repeat, no date') : date || 'No date'];
}
/* heading and cell texts for one test; units move into the heading only when that is certain */
function column(title, units, values) {
  const parts = values.map(v => /^([<>]?\s*\d[\d,]*(?:\.\d+)?)\s*([^\d\s.,/x-].*|\/[a-z].*)$/.exec(v.trim()));
  if (parts.every(Boolean) && new Set(parts.map(p => p[2].toLowerCase())).size === 1) return [`${title}(${parts[0][2]})`, parts.map(p => p[1])];
  if (values.every(v => /^[<>]?\s*\d[\d,]*(\.\d+)?$/.test(v.trim()))) {
    const found = values.map(v => +numbers(v)[0]), fits = units.filter(([, low, high]) => found.every(n => low <= n && n <= high));
    if (fits.length === 1) return [`${title}(${fits[0][0]})`, values];
  }
  return [title, values];
}
/* adds the usual unit to a vital sign written as a bare number */
function vitalUnit(f) {
  const v = f.value.trim(), l = norm(f.label), n = +v; let u = '';
  if (/^\d{2,3}\s*\/\s*\d{2,3}$/.test(v) && l.startsWith('bp')) u = ' mmHg';
  else if (/^\d{1,3}(\.\d+)?$/.test(v)) {
    if (/^(pulse|pr|hr)\b/.test(l) && n >= 20 && n <= 260) u = ' bpm';
    else if (/^rr\b/.test(l) && n >= 4 && n <= 90) u = ' cpm';
    else if (l.startsWith('spo2') && n >= 30 && n <= 100) u = '%';
    else if (/^temp/.test(l) && ((n >= 90 && n <= 110) || (n >= 30 && n <= 44))) u = n >= 90 ? ' \u00b0F' : ' \u00b0C';
    else if (l.startsWith('grbs') && n >= 40 && n <= 1500) u = ' mg/dL';
  }
  return {...f, value: v + u};
}
/* blood group, then one dated table for each panel, then every other result on its own line */
function results(rows) {
  const out = [], rest = [], grids = {}, names = new Map();
  for (const f of rows) {
    const [at, again] = testOf(f.label, f.value);
    if (/\bblood (group|grouping)\b/.test(norm(f.label))) out.push({line: [[`BLOOD GROUP: ${f.value}`, 1]]});
    else if (at) { const days = grids[at[0]] ??= new Map(), [d, name] = dayOf(f, again); if (!names.has(d)) names.set(d, name); if (!days.has(d)) days.set(d, {}); const cell = days.get(d)[at[1]] ??= []; if (!cell.includes(f.value)) cell.push(f.value); }
    else rest.push({line: [[(f.date ? `${f.date} ` : '') + line(f), 1]]});
  }
  for (const p of Object.keys(grids).map(Number).sort((a, b) => a - b)) {
    const order = [...new Set([...grids[p].keys()].flatMap(k => [k.slice(0, -1) + '0', k.slice(0, -1) + '1']).filter(k => grids[p].has(k)))], days = order.map(k => grids[p].get(k)), [title, cols] = PANELS[p], used = [...new Set(days.flatMap(r => Object.keys(r).map(Number)))].sort((a, b) => a - b);
    const columns = used.map(c => { const [head, texts] = column(cols[c][0], cols[c][2], days.flatMap(r => r[c] || [])); let i = 0; return [head, ...days.map(r => (r[c] || []).map(() => texts[i++]).join(' / '))]; });
    if (title) out.push({gap: 1}, {line: [[title, 1]]});
    out.push({table: ['DATE', ...order.map(k => names.get(k))].map((d, i) => [d, ...columns.map(c => c[i])])});
  }
  return [...out, ...(Object.keys(grids).length ? [{gap: 1}] : []), ...rest];
}
const VITALS = ['temp|temperature', 'pulse|pr|hr', 'bp', 'rr', 'spo2', 'grbs'];
const SYSTEMS = ['pallor|icterus|cyanosis|clubbing|lymph[a-z]*|(o)?edema|built|gcs', 'breast|spine|thyroid', 'cvs|heart', 'rs|chest|lungs', 'cns', 'pa|per abdomen|abdomen|p a', 'auscultation|fhr|fhs|ctg|admission ctg|nst', 'ps|per speculum|p s',
  'pv|per vaginal|per vaginum|p v|pelvic', 'pr|per rectal|p r', 'le|local|l e|wound'];
const ranked = (list, groups) => { const r = f => { const i = groups.findIndex(g => new RegExp(`^(${g})\\b`).test(norm(f.label))); return i < 0 ? groups.length : i; }; return list.map((f, i) => [f, r(f), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(x => x[0]); };
export function build(identity, facts, course, hospital) {
  const who = Object.fromEntries(Object.keys(IDENTITY).map(k => [k, String(identity[k] || '').trim()])), stay = confirmed(facts, 'stay'), out = [];
  const take = re => { const i = stay.findIndex(f => re.test(norm(f.label))); return i < 0 ? '' : stay.splice(i, 1)[0].value; };
  const items = k => { const a = confirmed(facts, k).map(dated); return a.length || !ESSENTIAL.includes(k) ? a : ['Not documented in the case sheet']; };
  const section = (title, list, bold = 0) => list.forEach((x, i) => out.push({line: i ? [[x, bold]] : [[`${title}: `, 1], [x, bold]]}));
  const under = (title, list) => { if (list.length) out.push({gap: 1}, {line: [[`${title}:`, 1]]}, ...list.map(x => ({line: [[x, 1]]}))); };
  if (who.dept) { const d = who.dept.toUpperCase(); out.push({title: d.includes('DEPARTMENT') ? d : `DEPARTMENT OF ${d}`}); }
  const husband = /obg|obst|gyn/.test(who.dept.toLowerCase()) ? 'HUSBAND NAME' : 'GUARDIAN NAME';
  out.push({id: [[`NAME: ${who.name}`, `AGE: ${take(/^age/)}`, `SEX: ${take(/^(sex|gender)/)}`], [`IP. NO: ${who.ipno}`, `UHID NO: ${who.uhid}`], [`WARD: ${who.ward}`, `DOA: ${take(/admi|^doa/)}`, `DOD: ${take(/discharge|^dod/) || who.dod}`], who.guardian ? `${husband}: ${who.guardian}` : '']});
  out.push({title: 'DISCHARGE SUMMARY'});
  for (const [k, t] of [['chief', 'ADMITTING UNIT CHIEF'], ['consultant', 'ADMITTING CONSULTANT']]) if (who[k]) out.push({line: [[`${t}: ${who[k]}`, 1]]});
  const extra = CLAIM.filter(([k]) => who[k]).map(([k, t]) => `${t}: ${who[k]}`); if (extra.length) out.push({line: [[extra.join('   '), 1]]});
  for (const f of stay) out.push({line: [[line(f), 0]]});
  for (const [t, k, b] of [['ADMITTING DIAGNOSIS', 'admdx', 1], ['FINAL DIAGNOSIS', 'diagnosis', 1], ['Chief complaints', 'complaints', 0], ['OBSTETRIC HISTORY', 'obstetric', 0], ['MENSTRUAL HISTORY', 'menstrual', 0], ['PAST HISTORY', 'past', 0], ['FAMILY HISTORY', 'family', 0], ['ALLERGIES', 'allergy', 1]]) { section(t, items(k), b); if (k === 'diagnosis' && who.icd) out.push({line: [[`ICD-10: ${who.icd}`, 1]]}); }
  const exam = confirmed(facts, 'exam'), vital = ranked(exam.filter(f => /^(pulse|pr|hr|bp|temp|temperature|rr|spo2|grbs)\b/.test(norm(f.label))), VITALS), general = exam.filter(f => !vital.includes(f) && /^(general|ge|gc|)$|general/.test(norm(f.label)));
  if (exam.length) {
    out.push({line: [['ON EXAMINATION: ', 1], [general.map(f => f.value).join(' '), 0]]});
    if (vital.length) out.push({line: [[vital.map(f => dated(vitalUnit(f))).join('   '), 1]]});
    for (const f of ranked(exam.filter(f => !vital.includes(f) && !general.includes(f)), SYSTEMS)) out.push({line: [[`${f.label}: `, 1], [(f.date ? `${f.date}: ` : '') + f.value, 0]]});
  }
  const tests = confirmed(facts, 'investigations');
  if (tests.length) out.push({line: [['INVESTIGATIONS:', 2]]}, ...results(tests));
  const done = confirmed(facts, 'procedures');
  if (done.length) {
    const why = done.filter(f => norm(f.label).includes('indication'));
    out.push({gap: 1});
    section('INDICATION', why.map(f => f.value), 1);
    section('OPERATION DONE', done.filter(f => !why.includes(f)).map(f => (f.date ? `${f.date}: ` : '') + (/^(operation|procedure|surgery)/.test(norm(f.label)) ? f.value : line(f))), 1);
  }
  under('TREATMENT', confirmed(facts, 'treatment').map(dated));
  const own = course.split('\n').filter(x => x.trim()), text = own.length ? own : confirmed(facts, 'course').map(dated);
  if (text.length) { out.push({gap: 1}); section('COURSE IN THE HOSPITAL', text); }
  out.push({gap: 1}); section('CONDITION AT DISCHARGE', items('condition'), 1);
  const meds = confirmed(facts, 'dcmeds').map(line), advice = confirmed(facts, 'advice').map(dated);
  under('ADVICE ON DISCHARGE', [...(meds.length ? meds : ['Medicines: not documented in the case sheet']), ...(advice.length ? advice : ['Advice: not documented in the case sheet'])]);
  out.push({gap: 1});
  if (who.emergency) out.push({line: [[`IN CASE OF EMERGENCY CONTACT: ${who.emergency}`, 1]]});
  section('FOLLOW UP', items('followup'), 1);
  out.push({gap: 1});
  for (const [k, t] of [['pgs', 'DUTY POST GRADUATES'], ['consultant', 'SIGNATURE OF CONSULTANTS'], ['chief', 'SIGNATURE OF UNIT CHIEF'], ['explained_by', 'SUMMARY EXPLAINED BY'], ['explained_to', 'SUMMARY EXPLAINED TO']]) if (who[k] || k === 'consultant') out.push({line: [[`${t}: ${who[k]}`, 1]]});
  if (who.pmjay) for (const x of ['NAME AND SIGNATURE OF PMAM:', 'NAME AND SIGNATURE OR THUMB IMPRESSION OF PATIENT OR ATTENDANT:']) out.push({line: [[x, 1]]});
  return {hospital, blocks: out};
}

/* ---- encrypted storage */
let dbp;
const store = () => dbp ??= new Promise((ok, no) => { const r = indexedDB.open('lumina-clinical', 1); r.onupgradeneeded = () => r.result.createObjectStore('k'); r.onsuccess = () => ok(r.result); r.onerror = () => no(Error('This browser is blocking storage. Turn off private browsing and try again.')); });
const db = async (mode, fn) => { const t = (await store()).transaction('k', mode), r = fn(t.objectStore('k')); return new Promise((ok, no) => { t.oncomplete = () => ok(r?.result); t.onabort = t.onerror = () => no(Error('This could not be saved. The phone may be out of space.')); }); };
const get = k => db('readonly', s => s.get(k)), put = (k, v) => db('readwrite', s => s.put(v, k)), del = k => db('readwrite', s => s.delete(k)), keys = () => db('readonly', s => s.getAllKeys());
const bytes = v => v instanceof Uint8Array ? v : new TextEncoder().encode(JSON.stringify(v));
async function seal(key, v) { const iv = crypto.getRandomValues(new Uint8Array(12)), d = new Uint8Array(await crypto.subtle.encrypt({name: 'AES-GCM', iv}, key, bytes(v))), out = new Uint8Array(12 + d.length); out.set(iv); out.set(d, 12); return out; }
const unseal = async (key, b) => new Uint8Array(await crypto.subtle.decrypt({name: 'AES-GCM', iv: b.slice(0, 12)}, key, b.slice(12)));
const json = b => JSON.parse(new TextDecoder().decode(b));
async function fromPassword(pw, salt) {
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({name: 'PBKDF2', hash: 'SHA-256', salt, iterations: 600000}, base, {name: 'AES-GCM', length: 256}, false, ['encrypt', 'decrypt']);
}
const importKey = raw => crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt', 'decrypt']);
async function wrap(pw, raw) { const salt = crypto.getRandomValues(new Uint8Array(16)); return {salt, key: await seal(await fromPassword(pw, salt), raw)}; }
async function unwrap(pw, a) { try { return await unseal(await fromPassword(pw, a.salt), a.key); } catch { return null; } }

/* without a password the key lies beside the data, so anyone holding the unlocked phone can open the cases */
let open = false, hasBio = false, vault = null, me = null, cases = new Map(), seen = 0, wrong = 0, abort = null;
const pics = new Map();
function lock() { abort?.abort(); vault = me = null; cases = new Map(); for (const u of pics.values()) URL.revokeObjectURL(u); pics.clear(); }
async function enter(raw) {
  vault = await importKey(raw); me = json(await unseal(vault, await get('me'))); hasBio = !!(await get('bio')); open = !!(await get('account'))?.open; seen = Date.now(); wrong = 0; abort = new AbortController();
  for (const k of await keys()) if (k.startsWith('case:')) {
    const c = json(await unseal(vault, await get(k)));
    if (c.updated < Date.now() - KEEP_DAYS * 864e5) { await erase(c); continue; }
    for (const p of c.pages) if (p.status === 'reading' || p.status === 'queued') p.status = 'new';      // the app was closed while reading
    cases.set(c.id, c);
  }
  return who();
}
async function erase(c) { for (const p of c.pages) await del('page:' + p.id); await del('case:' + c.id); cases.delete(c.id); }
const who = () => ({device: true, open, name: me.name, hospital: me.hospital, bio: hasBio, reader: !!me.api, free: isFree(), units: me.units || [], approval: me.approval || '', cleared: !isFree() && !open && (me.approval || '').trim().length >= 10});
const badPassword = pw => pw.length < 12 ? 'Use at least 12 characters.' : new Set(pw).size < 5 ? 'Use a less repetitive password.' : '';
/* fingerprint or face: the phone's own secure key wraps the same data key. The password always still works */
const wrapKey = async (secret, use) => crypto.subtle.deriveKey({name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(32), info: new TextEncoder().encode('lumina unlock')}, await crypto.subtle.importKey('raw', secret, 'HKDF', false, ['deriveKey']), {name: 'AES-GCM', length: 256}, false, use);
const NO_BIO = 'This device or browser cannot open Lumina with a fingerprint or face. Keep using your password.';
async function askBio(rec) {
  let r;
  try { r = await navigator.credentials.get({publicKey: {challenge: crypto.getRandomValues(new Uint8Array(32)), allowCredentials: [{type: 'public-key', id: rec.id}], userVerification: 'required', extensions: {prf: {eval: {first: rec.salt}}}}}); } catch { stop(403, 'Not recognised, or cancelled. Use your password.'); }
  return r.getClientExtensionResults().prf?.results?.first || stop(422, NO_BIO);
}
async function addBio(pw) {
  const raw = await checkPassword(pw), rec = {salt: crypto.getRandomValues(new Uint8Array(32))};
  if (!window.PublicKeyCredential) stop(422, NO_BIO);
  let k;
  try { k = await navigator.credentials.create({publicKey: {challenge: crypto.getRandomValues(new Uint8Array(32)), rp: {name: 'Lumina Clinical'}, user: {id: crypto.getRandomValues(new Uint8Array(16)), name: 'Lumina on this device', displayName: me.name}, pubKeyCredParams: [{type: 'public-key', alg: -7}, {type: 'public-key', alg: -257}], authenticatorSelection: {authenticatorAttachment: 'platform', userVerification: 'required', residentKey: 'preferred'}, extensions: {prf: {}}}}); } catch { stop(422, 'Fingerprint or face unlock was cancelled or is not set up on this device.'); }
  if (!k.getClientExtensionResults().prf?.enabled) stop(422, NO_BIO);
  rec.id = new Uint8Array(k.rawId); rec.key = await seal(await wrapKey(await askBio(rec), ['encrypt']), raw);
  await put('bio', rec); hasBio = true;
}
async function bioLogin() {
  const rec = await get('bio'); if (!rec) stop(403, 'Use your password.');
  let raw; const secret = await askBio(rec);
  try { raw = await unseal(await wrapKey(secret, ['decrypt']), rec.key); } catch { stop(403, 'Use your password.'); }
  return enter(raw);
}
async function checkPassword(pw) {
  const plain = (await get('account'))?.open; if (plain) return plain;
  if (wrong >= 5) await new Promise(r => setTimeout(r, 5000));
  const raw = await unwrap(pw, await get('account'));
  if (!raw) { wrong++; stop(403, 'That password is wrong.'); }
  return raw;
}

/* ---- photos */
const photo = async pid => new Blob([await unseal(vault, await get('page:' + pid))], {type: 'image/jpeg'});
async function strip(blob, part) {
  if (!part) return blob;
  const [a, z] = [[0, .4], [.3, .7], [.6, 1]][part - 1], b = await createImageBitmap(blob), cv = document.createElement('canvas');
  cv.width = b.width; cv.height = Math.round(b.height * (z - a)); cv.getContext('2d').drawImage(b, 0, -Math.round(b.height * a)); b.close();
  return new Promise(r => cv.toBlob(r, 'image/jpeg', .9));
}
/* the same picture with shadows lifted: each spot is divided by the brightness of the paper around it. Same steps as lumina/images.py */
export async function even(blob) {
  const b = await createImageBitmap(blob), w = b.width, h = b.height, sw = Math.max(8, w >> 4), sh = Math.max(8, h >> 4);
  const make = (w, h) => { const cv = document.createElement('canvas'); cv.width = w; cv.height = h; return [cv, cv.getContext('2d', {willReadFrequently: true})]; };
  const [cv, x] = make(w, h), [sc, sx] = make(sw, sh); x.drawImage(b, 0, 0); sx.imageSmoothingQuality = 'high'; sx.drawImage(b, 0, 0, sw, sh); b.close();
  const s = sx.getImageData(0, 0, sw, sh), grey = new Float32Array(sw * sh), at = (a, i, j) => a[Math.min(sh - 1, Math.max(0, j)) * sw + Math.min(sw - 1, Math.max(0, i))];
  for (let i = 0; i < grey.length; i++) grey[i] = .299 * s.data[i * 4] + .587 * s.data[i * 4 + 1] + .114 * s.data[i * 4 + 2];
  let g = new Float32Array(grey.length);
  for (let j = 0; j < sh; j++) for (let i = 0; i < sw; i++) { let m = 0; for (let v = -2; v < 3; v++) for (let u = -2; u < 3; u++) m = Math.max(m, at(grey, i + u, j + v)); g[j * sw + i] = m; }      // paper, not ink
  for (let n = 0; n < 2; n++) { const o = new Float32Array(g.length); for (let j = 0; j < sh; j++) for (let i = 0; i < sw; i++) { let t = 0; for (let v = -2; v < 3; v++) for (let u = -2; u < 3; u++) t += at(g, i + u, j + v); o[j * sw + i] = t / 25; } g = o; }
  for (let i = 0; i < g.length; i++) { s.data[i * 4] = s.data[i * 4 + 1] = s.data[i * 4 + 2] = g[i]; s.data[i * 4 + 3] = 255; }
  sx.putImageData(s, 0, 0);
  const [, px] = make(w, h); px.imageSmoothingQuality = 'high'; px.drawImage(sc, 0, 0, w, h);
  const im = x.getImageData(0, 0, w, h), d = im.data, p = px.getImageData(0, 0, w, h).data;
  for (let i = 0; i < d.length; i += 4) { const k = 240 / Math.max(45, p[i]); d[i] *= k; d[i + 1] *= k; d[i + 2] *= k; }
  x.putImageData(im, 0, 0);
  return new Promise(r => cv.toBlob(r, 'image/jpeg', .92));
}
export async function picture(pid, part = 0) {
  const k = pid + part;
  if (!pics.has(k)) { const b = await strip(await photo(pid), part); if (!vault) return ''; pics.set(k, URL.createObjectURL(b)); }
  return pics.get(k);
}

/* ---- AI reading, straight from this device to Anthropic with the owner's own key */
const fail = (message, retry = false, wait = 0) => Object.assign(Error(message), {ai: true, retry, wait});
const base64 = b => new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(b); });
const isFree = () => /^(AIza|AQ\.)/.test(me?.api || '');           // a Google key: free, but Google may use and read what is sent
/* strongest first. The next one takes over when a model's free limit for the day is used up, it is overloaded, or Google has retired it */
const FREE = ['gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'], rest = new Map();
const models = (seen = {}) => isFree() ? [{role: 'first', seen}, {role: 'second', seen}] : MODELS;
const parse = text => { try { return JSON.parse(text); } catch { throw fail('The reading came back incomplete.', true); } };
async function send(url, headers, body) {
  try { return await fetch(url, {method: 'POST', signal: abort.signal, headers: {'content-type': 'application/json', ...headers}, body: JSON.stringify(body)}); }
  catch { throw fail('The reading service could not be reached. Check your internet.', true); }
}
const ask = async (model, prompt, images = [], schema) => (isFree() ? askGoogle : askAnthropic)(model, prompt, await Promise.all(images.map(base64)), schema);
async function askAnthropic(model, prompt, images, schema) {
  const r = await send('https://api.anthropic.com/v1/messages', {'x-api-key': me.api, 'anthropic-version': '2023-06-01', 'anthropic-dangerous-direct-browser-access': 'true'}, {model, max_tokens: 16000, messages: [{role: 'user', content: [...images.map(data => ({type: 'image', source: {type: 'base64', media_type: 'image/jpeg', data}})), {type: 'text', text: prompt}]}], ...(schema ? {output_config: {format: {type: 'json_schema', schema}}} : {})});
  if ([408, 409, 429].includes(r.status) || r.status >= 500) throw fail('The reading service is busy, or your key’s limit is reached.', true, +r.headers.get('retry-after') || 0);
  if (r.status === 401 || r.status === 403) throw fail('Anthropic rejected the API key. Check it in Settings.');
  if (!r.ok) throw fail('The reading service could not accept this. Check that your Anthropic account has credit.');
  const d = await r.json().catch(() => null), text = (d?.content || []).filter(b => b.type === 'text').map(b => b.text).join('');
  if (d?.stop_reason === 'refusal') throw fail('The reading service declined this page.');
  if (d?.stop_reason === 'max_tokens') throw fail('This page has too much writing to read at once. Photograph it in two halves.');
  return schema ? parse(text) : text.trim();
}
/* the free plan allows only a few requests a minute for each model, so requests are spaced out */
const turn = {};
const wait = ms => new Promise(r => setTimeout(r, ms));
async function askGoogle({role, seen}, prompt, images, schema) {
  const open = FREE.filter(m => (rest.get(m) || 0) < Date.now()), other = role === 'second' ? open.filter(m => m !== seen.first) : open;      // the second reading should come from another model
  let last = fail('The free Google service is busy, or today’s limit is used up. Try again later.');
  for (const model of other.length ? other : open) {
    try { const got = await askModel(model, prompt, images, schema); seen[role] = model; return got; }
    catch (e) { if (!e.skip) throw e; rest.set(model, Date.now() + e.skip * 60000); last = e; }
  }
  throw last;
}
async function askModel(model, prompt, images, schema) {
  const at = Math.max(Date.now(), turn[model] || 0); turn[model] = at + (/lite/.test(model) ? 4300 : 7000); await wait(at - Date.now());
  if (!me) throw fail('Locked.');
  const r = await send(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {'x-goog-api-key': me.api}, {contents: [{role: 'user', parts: [...images.map(data => ({inline_data: {mime_type: 'image/jpeg', data}})), {text: prompt}]}], generationConfig: {maxOutputTokens: 32000, ...(schema ? {responseMimeType: 'application/json', responseJsonSchema: schema} : {})}});
  const d = await r.json().catch(() => null), why = JSON.stringify(d?.error || '');
  if (r.status === 429) {
    if (/PerDay|limit: 0\b/i.test(why)) throw Object.assign(fail('Today’s free Google limit is used up. Read the remaining pages tomorrow.'), {skip: 120});
    throw fail('The free Google limit for this minute is used up. Try again in a minute.', true, parseFloat(/"retryDelay":"([\d.]+)s"/.exec(why)?.[1]) || 20);
  }
  if (/API_KEY|API key/i.test(why) || r.status === 401 || r.status === 403) throw fail('Google rejected the API key. Check it in Settings.');
  if (r.status === 404) throw Object.assign(fail('Google’s free models have changed. The app needs an update.'), {skip: 1440});
  if (r.status >= 500) throw Object.assign(fail('The reading service is busy.', true), {skip: 3});
  if (!r.ok) throw fail(`Google could not accept this request (code ${r.status}).`);
  const c = d?.candidates?.[0], text = (c?.content?.parts || []).filter(p => !p.thought).map(p => p.text || '').join('');
  if (c?.finishReason === 'MAX_TOKENS') throw fail('This page has too much writing to read at once. Photograph it in two halves.');
  if (!text) throw fail('The reading service declined this page.');
  return schema ? parse(text) : text.trim();
}
const cut = (v, n) => v == null ? '' : String(v).trim().slice(0, n);
function fact(o) {
  const value = cut(o?.value, 600);
  return value && Object.hasOwn(SECTIONS, o.section) ? {id: id(), section: o.section, label: cut(o.label, 80), value, original: value, date: cut(o.date, 40), where: cut(o.where, 120), alt: '', part: [1, 2, 3].includes(o.part) ? o.part : 0, sure: o.sure === true && !value.includes('[?]'), second: 'none', state: 'todo', ver: 1} : null;
}
/* where two readings differ, a third looks again without seeing either. Two against one names the likelier answer; the person still decides */
async function third(facts, askThird) {
  const open = facts.filter(f => f.second === 'differs').slice(0, 40); if (!open.length || !askThird) return;
  let r; try { r = await askThird(open.map(({section, label, date, where}, id) => ({id, section: SECTIONS[section], label, date: date || null, where}))); } catch { return; }      // it only helps; the page is already read
  for (const i of Array.isArray(r?.items) ? r.items : []) {
    const f = open[i?.id], v = cut(i?.value, 600); if (!f || !v) continue;
    if (agree(f.section, f.label, f.value, v)) { if (f.alt) f.vote = 'first'; else f.second = 'same'; }
    else if (f.alt && agree(f.section, f.label, f.alt, v)) f.vote = 'second';
  }
}
export async function readPage(askFirst, askSecond, askThird) {
  const first = await askFirst(), facts = (Array.isArray(first?.facts) ? first.facts : []).map(fact).filter(Boolean);
  if (!facts.length) throw fail('No clinical writing was found. Take a closer, brighter photo.');
  try {
    const r = await askSecond(facts.map((f, i) => ({id: i, section: SECTIONS[f.section], label: f.label, date: f.date || null, where: f.where})));   // never the values
    const got = new Map((Array.isArray(r?.items) ? r.items : []).map(i => [i?.id, i?.value]));
    facts.forEach((f, i) => { if (!got.has(i)) return; const other = cut(got.get(i), 600), same = !!other && agree(f.section, f.label, f.value, other); f.second = same ? 'same' : 'differs'; f.alt = same ? '' : other; });
    await third(facts, askThird);
    for (const f of (Array.isArray(r?.missed) ? r.missed : []).map(fact).filter(Boolean)) if (!facts.some(g => g.section === f.section && agree(f.section, f.label, g.value, f.value))) facts.push({...f, second: 'only', sure: false});
  } catch (e) { if (!e.ai || e.retry) throw e; }                 // read once only: every fact then needs its own check
  return {patient: Object.fromEntries(['initials', 'age', 'sex'].map(k => [k, cut(first.patient?.[k], 8)])), facts};
}
/* the whole page as photographed, then its three parts, larger and with shadows lifted */
async function work(c, p) {
  const mine = abort.signal, live = () => !mine.aborted && cases.get(c.id) === c && c.pages.includes(p) && p.status === 'reading';
  for (let n = 1; ; n++) {
    p.status = 'reading';
    try {
      const b = await photo(p.id), parts = [await strip(b, 1), await strip(b, 2), await strip(b, 3)], lit = [];
      for (const s of parts) lit.push(await even(s));
      if (isFree()) c.practice = true;
      const seen = {}, [one, two] = models(seen);
      const {patient, facts} = await readPage(() => ask(one, FIRST + CLOSE_UPS, [b, ...lit], FIRST_SCHEMA), items => ask(two, SECOND + JSON.stringify(items), lit, SECOND_SCHEMA), items => ask(one, SECOND + JSON.stringify(items), parts, SECOND_SCHEMA));
      if (!live()) return;
      c.facts = c.facts.filter(f => f.page !== p.id);
      const known = new Set(c.facts.filter(f => f.state !== 'no').map(key3));
      for (const f of facts) if (!(known.has(key3(f)) && f.second === 'same' && f.section !== 'course')) c.facts.push({...f, page: p.id});
      parts.forEach((b, i) => { if (!pics.has(p.id + (i + 1))) pics.set(p.id + (i + 1), URL.createObjectURL(b)); });      // ready before they are looked at
      Object.assign(p, {status: 'done', error: '', patient, light: isFree() && /lite/.test(seen.first)}); c.same = false; break;
    } catch (e) {
      if (!live()) return;
      if ((e.ai ? e.retry : true) && n < 3) { await new Promise(r => setTimeout(r, Math.max(e.wait || 0, 5 * 3 ** (n - 1)) * 1000)); if (!live()) return; continue; }
      p.status = 'failed'; p.error = e.ai ? e.message : 'This page could not be read. Try again.'; break;
    }
  }
  await touch(c);
}
async function readAll(c) {
  const q = c.pages.filter(p => p.status === 'new' || p.status === 'failed'); for (const p of q) { p.status = 'queued'; p.error = ''; }
  await touch(c);
  const next = async () => { for (let p; (p = q.shift());) if (vault && c.pages.includes(p)) await work(c, p); };
  Promise.all([next(), next(), next(), next()]).catch(() => {});
}

/* ---- Word */
const x = s => String(s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
/* the same layout as lumina/word.py; runs are [text, weight]: 0 plain, 1 bold, 2 bold and underlined */
const wp = (runs, align = 'both', keep = '') => `<w:p><w:pPr>${keep && '<w:keepNext/>'}<w:jc w:val="${align}"/></w:pPr>${runs.map(([t, w]) => `<w:r>${w ? `<w:rPr><w:b/>${w === 2 ? '<w:u w:val="single"/>' : ''}</w:rPr>` : ''}<w:t xml:space="preserve">${x(t)}</w:t></w:r>`).join('')}</w:p>`;
const cell = (w, inner, extra = '') => `<w:tc><w:tcPr><w:tcW w:w="${w}" w:type="dxa"/>${extra}</w:tcPr>${inner}</w:tc>`;
const wt = (widths, rows) => `<w:tbl><w:tblPr><w:tblW w:w="${widths.reduce((a, b) => a + b)}" w:type="dxa"/><w:tblBorders>${['top', 'left', 'bottom', 'right', 'insideH', 'insideV'].map(k => `<w:${k} w:val="single" w:sz="4" w:space="0" w:color="000000"/>`).join('')}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>${widths.map(w => `<w:gridCol w:w="${w}"/>`).join('')}</w:tblGrid>${rows.map(r => `<w:tr><w:trPr><w:cantSplit/></w:trPr>${r}</w:tr>`).join('')}</w:tbl>`;
const strong = t => wp([[t, 1]], 'left');
function block(b, i, all) {
  if (b.title) return wp([[b.title, 2]], 'center');
  if (b.gap) return wp([]);
  if (b.line) return wp(b.line, 'both', all[i + 1]?.table ? 'keep' : '');      // a heading stays with its table
  if (b.table) { const n = b.table[0].length, w = Math.floor(Math.min(10780 / n, 1814)); return wt(Array(n).fill(w), b.table.map(r => r.map(t => cell(w, strong(t))).join(''))); }
  const [l, m, r, g] = b.id, W = [2851, 3460, 3154];
  return wt(W, [...l.map((t, i) => cell(W[0], strong(t)) + cell(W[1], i ? wp([]) : m.map(strong).join(''), i ? '<w:vMerge/>' : '<w:vMerge w:val="restart"/>') + cell(W[2], strong(r[i]))), ...(g ? [cell(9465, strong(g), '<w:gridSpan w:val="3"/>')] : [])]);
}
async function docx(m, approval, practice) {
  const notice = [approval ? '' : 'DRAFT, not signed off', practice ? 'PRACTICE, read by a free AI service' : '', who().cleared && !practice ? '' : 'NOT CLEARED FOR PATIENT USE'].filter(Boolean).join(' | '), W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"', H = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', T = 'application/vnd.openxmlformats-officedocument.wordprocessingml.', R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships', P = 'http://schemas.openxmlformats.org/package/2006/';
  const body = wp([]).repeat(3) + m.blocks.map(block).join('') + (approval ? wp([]) + wp([[`Signed off in Lumina by ${approval.name} on ${approval.at}`, 1]]) : '');      // the first lines leave room for the letterhead
  const z = new JSZip();
  z.file('[Content_Types].xml', `${H}<Types xmlns="${P}content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="${T}document.main+xml"/><Override PartName="/word/styles.xml" ContentType="${T}styles+xml"/><Override PartName="/word/header1.xml" ContentType="${T}header+xml"/></Types>`, {createFolders: false});
  z.file('_rels/.rels', `${H}<Relationships xmlns="${P}relationships"><Relationship Id="rId1" Type="${R}/officeDocument" Target="word/document.xml"/></Relationships>`, {createFolders: false});
  z.file('word/_rels/document.xml.rels', `${H}<Relationships xmlns="${P}relationships"><Relationship Id="rId1" Type="${R}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="${R}/header" Target="header1.xml"/></Relationships>`, {createFolders: false});
  z.file('word/header1.xml', `${H}<w:hdr ${W}>${wp([[notice, 1]], 'center')}</w:hdr>`, {createFolders: false});
  z.file('word/styles.xml', `${H}<w:styles ${W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>`, {createFolders: false});
  z.file('word/document.xml', `${H}<w:document ${W} xmlns:r="${R}"><w:body>${body}<w:sectPr><w:headerReference w:type="default" r:id="rId2"/><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>`, {createFolders: false});
  return z.generateAsync({type: 'blob', mimeType: T + 'document'});
}

/* ---- backup: the encrypted records as they are, useless without the password */
const b64 = u => { let s = ''; for (let i = 0; i < u.length; i += 32768) s += String.fromCharCode(...u.subarray(i, i + 32768)); return btoa(s); }, unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
async function backup(pw) {
  const kept = await get('account'), a = kept.open ? await wrap(pw, kept.open) : kept, parts = [`{"lumina":1,"account":${JSON.stringify({salt: b64(a.salt), key: b64(a.key)})},"records":{`]; let n = 0;
  for (const k of await keys()) if (k !== 'account' && k !== 'bio') parts.push(`${n++ ? ',' : ''}${JSON.stringify(k)}:"${b64(await get(k))}"`);
  return new Blob([...parts, '}}'], {type: 'application/json'});
}
async function restore(file, pw) {
  if (await get('account')) stop(409, 'This device already has an account.');
  let d, raw, account; try { d = JSON.parse(await file.text()); account = {salt: unb64(d.account.salt), key: unb64(d.account.key)}; if (d.lumina !== 1 || !d.records.me) throw 0; } catch { stop(422, 'This is not a Lumina backup file.'); }
  raw = await unwrap(pw, account); if (!raw) stop(403, 'That password does not open this backup.');
  for (const [k, v] of Object.entries(d.records)) if (/^(me|case:\w+|page:\w+)$/.test(k)) await put(k, unb64(v));
  await put('account', account);                                 // last, so a half-finished restore is not taken as complete
  return enter(raw);
}

/* ---- the calls the screens make */
const UNIT = ['title', ...USUAL, 'followup'];
const touch = async c => { c.rev++; c.updated = Date.now(); if (vault && cases.get(c.id) === c) await put('case:' + c.id, await seal(vault, c)); };
const summary = c => build(c.identity, c.facts, c.course, me.hospital);
const judged = c => me.api ? c.pages : c.pages.map(p => p.status === 'new' ? {...p, status: 'done'} : p);
/* the lines this doctor adds most often, learnt from earlier cases on this device */
function usualLines(c) {
  const count = new Map(), have = new Set(c.facts.filter(f => f.state !== 'no').map(f => norm(f.value)));
  for (const o of cases.values()) if (o !== c) for (const f of new Map(o.facts.filter(f => f.state === 'ok' && ['advice', 'followup', 'condition'].includes(f.section) && f.value.length <= 90).map(f => [norm(f.value), f])).values()) {
    const k = f.section + norm(f.value), n = count.get(k) || {section: f.section, value: f.value, n: 0}; n.n++; count.set(k, n);
  }
  const unit = (me.units || []).find(u => u.followup && u.dept === c.identity.dept && u.chief === c.identity.chief);
  if (unit) { const k = 'followup' + norm(unit.followup); count.set(k, {section: 'followup', value: unit.followup, n: 999}); }
  return [...count.values()].filter(u => u.n > 1 && !have.has(norm(u.value))).sort((a, b) => b.n - a.n).slice(0, 8);
}
/* how the reader has done over every case on this device. A line it missed counts against it; advice typed at the end does not */
function score() {
  const by = {}; let right = 0, all = 0;
  for (const c of cases.values()) {
    if (!c.facts.some(f => f.original != null)) continue;
    const home = c.facts.some(f => f.original != null && f.section === 'dcmeds');      // medicines chosen by the doctor were not missed by the reader
    for (const f of c.facts) {
      const read = f.original != null; if (f.state === 'todo' || (!read && (f.second !== 'hand' || f.state === 'no' || ['advice', 'followup', 'condition', ...(home ? [] : ['dcmeds'])].includes(f.section)))) continue;
      const good = read && f.state === 'ok' && norm(f.value) === norm(f.original), s = by[f.section] ??= {right: 0, all: 0}; s.all++; all++; if (good) { s.right++; right++; }
    }
  }
  const beds = [...cases.values()].map(c => c.steps || []).filter(s => s[0] && s[5] > Date.now() - 7 * 864e5).map(s => Math.round((s[5] - s[0]) / 6e4)).sort((a, b) => a - b), m = beds.length >> 1;
  return {right, all, by, beds: beds.length, median: beds.length ? beds.length % 2 ? beds[m] : Math.round((beds[m - 1] + beds[m]) / 2) : null};
}
function out(c) {
  const done = c.facts.filter(f => f.original != null && f.state !== 'todo'), fixed = done.filter(f => f.state === 'ok' && norm(f.value) !== norm(f.original));
  return structuredClone({id: c.id, status: c.status, rev: c.rev, identity: c.identity, course: c.course, none: c.none, note: c.note, steps: c.steps || [], practice: !!c.practice, approval: c.approval, facts: c.facts.map(f => ({...f, own_check: ownCheck(f)})),
    pages: c.pages.map(({id, n, status, error, small, light}) => ({id, n, status, error, small, light})), blockers: blockers(c.facts, judged(c), c.course, c.none, c.same), missing: missing(c.facts, c.none), different_patients: differ(c.pages) && !c.same,
    summary: c.final?.blocks ? c.final : summary(c), accuracy: {checked: done.length, corrected: fixed.length, removed: done.filter(f => f.state === 'no').length, added: c.facts.filter(f => f.second === 'hand').length, corrected_flagged: fixed.filter(f => f.second !== 'same' || !f.sure).length}, usual: c.status === 'open' ? usualLines(c) : [], consultants: [], consultant: null, can_approve: false, owner: true});
}
export async function call(method, path, b) {
  const [p, query] = path.split('?'), s = p.split('/').slice(1);
  if (p === '/state') return {account: !!(await get('account')), open: !!(await get('account'))?.open, bio: !!(await get('bio'))};
  if (p === '/bio-login') return bioLogin();
  if (p === '/create') {
    if (await get('account')) stop(409, 'This device already has an account.');
    if (b.password && badPassword(b.password)) stop(422, badPassword(b.password));
    const raw = crypto.getRandomValues(new Uint8Array(32));
    await put('me', await seal(await importKey(raw), {name: b.name.trim(), hospital: b.hospital.trim(), api: '', approval: ''}));
    await put('account', b.password ? await wrap(b.password, raw) : {open: raw}); navigator.storage?.persist?.().catch(() => {});
    return enter(raw);
  }
  if (p === '/login') return enter(await checkPassword(b.password));
  if (p === '/restore') return restore(b.file, b.password);
  if (p === '/logout') return lock(), {};
  if (p === '/wipe') { await db('readwrite', s => s.clear()); lock(); return {}; }
  if (vault && !open && seen < Date.now() - IDLE_MINUTES * 6e4) lock();
  if (!vault) stop(401, 'Enter your password to continue.');
  if (!b?.quiet) seen = Date.now();
  if (p === '/me' && method === 'GET') return who();
  if (p === '/me') {
    const old = me.api, key = b.api?.trim();
    if (key && !/^(sk-ant-|AIza|AQ\.)\S{20,}$/.test(key)) stop(422, 'That does not look like an API key. Google keys start with AIza or AQ. and Anthropic keys start with sk-ant-.');
    for (const k of ['name', 'hospital', 'approval', 'api']) if (b[k] != null) me[k] = b[k].trim();
    if (key) try { await ask(models()[0], 'Reply with the word OK.'); } catch (e) { me.api = old; throw e; }        // proves the key works before it is kept
    await put('me', await seal(vault, me)); return who();
  }
  if (p === '/score') return score();
  if (p === '/units') {
    const list = [...(me.units || [])], clean = Object.fromEntries(UNIT.map(k => [k, String(b[k] || '').trim().slice(0, 400)])), i = list.findIndex(u => u.id === b.id);
    if (method === 'DELETE') me.units = list.filter(u => u.id !== b.id);
    else { if (!clean.title) clean.title = clean.dept || 'My unit'; if (i < 0) list.push({id: id(), ...clean}); else list[i] = {id: b.id, ...clean}; me.units = list.slice(0, 40); }
    await put('me', await seal(vault, me)); return who();
  }
  if (p === '/password') {
    const raw = await checkPassword(b.current);
    if (b.off) { await put('account', {open: raw}); await del('bio'); hasBio = false; open = true; return who(); }
    if (badPassword(b.new)) stop(422, badPassword(b.new));
    await put('account', await wrap(b.new, raw)); open = false; seen = Date.now(); return who();
  }
  if (p === '/bio') { if (method === 'DELETE') { await del('bio'); hasBio = false; } else await addBio(b.password); return who(); }
  if (p === '/backup') { if (open && badPassword(b?.password || '')) stop(422, badPassword(b?.password || '')); return backup(b?.password); }
  if (p === '/cases' && method === 'GET') return [...cases.values()].sort((a, b) => b.updated - a.updated).map(c => ({id: c.id, name: c.identity.name, ipno: c.identity.ipno, updated: c.updated, status: c.status, facts: c.facts.length, left: c.facts.filter(f => f.state === 'todo').length, steps: c.steps || []}));
  if (p === '/cases') { const usual = [...cases.values()].sort((a, b) => b.updated - a.updated)[0]?.identity, c = {id: id(), status: 'open', rev: 1, identity: {name: b.name.trim(), ipno: b.ipno.trim(), ...Object.fromEntries(USUAL.map(k => [k, usual?.[k] || '']))}, course: '', none: [], same: false, note: '', approval: null, final: null, facts: [], pages: [], history: [], updated: Date.now()}; cases.set(c.id, c); await touch(c); return {id: c.id}; }
  const c = s[0] === 'cases' ? cases.get(s[1]) : [...cases.values()].find(c => (s[0] === 'facts' ? c.facts : c.pages).some(x => x.id === s[1]));
  if (!c) stop(404, 'This case was not found.');
  if (method === 'GET' && !s[2]) return out(c);
  if (s[2] === 'word') {
    if (c.approval) return docx(c.final?.blocks ? c.final : summary(c), c.approval, c.practice);
    const no = out(c).blockers; if (no.length) stop(422, 'Finish checking before you download. ' + no[0]);
    return docx(summary(c), null, c.practice);
  }
  if (s[2] === 'reopen') { Object.assign(c, {status: 'open', approval: null, final: null, note: b.note || ''}); await touch(c); return out(c); }
  if (s[2] === 'step') {                                          // also after sign-off: bills and the bed come later
    const t = c.steps ??= [], i = b.step; if (!(i >= 0 && i < 6) || (i && !t[0])) stop(422, 'Mark the decision to discharge first.');
    if (t[i]) { if (i === t.findLastIndex(Boolean)) t[i] = null; } else t[i] = Date.now();
    await touch(c); return out(c);
  }
  if (c.status !== 'open') stop(409, 'This case is locked. Reopen it to make changes.');
  const change = (f, state, n = {}) => {
    const v = {...f, ...Object.fromEntries(Object.entries(n).filter(e => e[1] != null).map(([k, t]) => [k, t.trim()]))};
    if (state === 'ok' && (!v.value || v.value.includes('[?]'))) stop(422, 'Part of this could not be read. Type what the sheet says, or remove it.');
    c.history.push({fact: f.id, at: Date.now(), state, before: f.value}); Object.assign(f, v, {state, ver: f.ver + 1});
  };
  if (s[0] === 'facts') { const f = c.facts.find(f => f.id === s[1]); if (f.ver !== b.ver) stop(409, 'This fact changed. The latest version is now shown.'); change(f, b.state, {value: b.value}); }
  else if (s[0] === 'pages') { c.pages = c.pages.filter(p => p.id !== s[1]); c.facts = c.facts.filter(f => f.page !== s[1]); c.same = false; await del('page:' + s[1]); }
  else if (!s[2] && method === 'DELETE') { await erase(c); return {}; }
  else if (!s[2]) { if (b.identity) c.identity = b.identity; if (b.course != null) c.course = b.course.slice(0, 6000); if (b.none) c.none = b.none; if (b.same_patient != null) c.same = b.same_patient; }
  else if (s[2] === 'pages') {
    const data = new Uint8Array(await b.get('photo').arrayBuffer()), bm = await createImageBitmap(b.get('photo')), side = Math.min(bm.width, bm.height), sha = b64(new Uint8Array(await crypto.subtle.digest('SHA-256', data))); bm.close();
    if (side < 400) stop(422, 'This photo is too small to read. Take it again, closer.');
    if (c.pages.some(p => p.sha === sha)) stop(409, 'This photo is already in the case.');
    if (c.pages.length >= MAX_PAGES) stop(422, `A case can have ${MAX_PAGES} pages.`);
    const pg = {id: id(), n: Math.max(0, ...c.pages.map(p => p.n)) + 1, status: 'new', error: '', small: side < 1200, sha, patient: null};
    await put('page:' + pg.id, await seal(vault, data)); c.pages.push(pg);
  }
  else if (s[2] === 'read' || s[2] === 'course') {
    if (!me.api) stop(422, 'Add an API key in Settings first.');
    if (s[2] === 'read') { await readAll(c); return {}; }
    if (c.facts.some(f => f.state === 'todo')) stop(422, 'Check every fact first.');
    const use = ['complaints', 'investigations', 'procedures', 'treatment', 'course', 'condition'].flatMap(k => confirmed(c.facts, k).map(f => ({section: SECTIONS[k], date: f.date || null, label: f.label, text: f.value})));
    if (!use.length) stop(422, 'There are no confirmed facts to write from.');
    const text = await ask(models()[isFree() ? 0 : 1], COURSE + JSON.stringify(use)); return {text, stray: stray(text, c.facts)};
  }
  else if (s[2] === 'facts') { if (b.value.includes('[?]')) stop(422, 'Type what the sheet says in place of [?].'); c.facts.push({id: id(), page: null, section: b.section, label: b.label.trim(), value: b.value.trim(), date: b.date.trim(), original: null, alt: '', part: 0, sure: true, second: b.src === 'pdf' ? 'pdf' : 'hand', state: 'ok', ver: 1}); c.none = c.none.filter(x => x !== b.section); }
  else if (s[2] === 'confirm') {
    const fs = b.facts.map(r => [c.facts.find(f => f.id === r.id), r.ver]);
    if (fs.some(([f, v]) => !f || f.ver !== v || f.state !== 'todo')) stop(409, 'Something changed. The latest version is now shown.');
    if (fs.some(([f]) => ownCheck(f) || !f.value || f.value.includes('[?]'))) stop(422, 'Allergies, discharge medicines and doubtful readings are checked one at a time.');
    for (const [f] of fs) change(f, 'ok');
  }
  else if (s[2] === 'approve') {
    if (c.rev !== b.rev) stop(409, 'This case changed. Check it again.');
    const no = out(c).blockers; if (!c.identity.name) no.push('The patient’s name is missing.'); if (no.length) stop(422, no.join(' '));
    c.final = summary(c); c.status = 'approved'; c.note = ''; if (c.steps?.[0]) c.steps[1] ??= Date.now();
    c.approval = {name: me.name, at: new Date().toLocaleString('en-GB', {day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit'}).replace(',', '')};
  }
  else stop(404, 'Not found.');
  await touch(c); return out(c);
}
