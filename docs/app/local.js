/* Everything the server does, done on this device instead. Records are encrypted with the owner's password. */
import {FIRST, SECOND, COURSE, FIRST_SCHEMA, SECOND_SCHEMA, SECTIONS} from './reader.js';

const CRITICAL = new Set(['allergy', 'diagnosis', 'investigations', 'treatment', 'dcmeds', 'procedures']);
const ESSENTIAL = ['allergy', 'diagnosis', 'condition', 'dcmeds', 'advice', 'followup'];
const IDENTITY = {name: 'Patient name', ipno: 'IP number', dept: 'Department', consultant: 'Consultant'};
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
const ownCheck = f => !f.sure || f.second !== 'same' || CRITICAL.has(f.section) || /\d/.test(f.value);
const dateKey = t => { const m = /(\d{1,2})\D+(\d{1,2})(?:\D+(\d{2,4}))?/.exec(t || ''); return m ? (+(m[3] || 0) % 100) * 1e4 + +m[2] * 100 + +m[1] : 0; };
const key3 = f => [f.section, norm(f.label), norm(f.date), norm(f.value)].join('|');
export function confirmed(facts, section) {
  const seen = new Set();
  return facts.filter(f => f.state === 'ok' && f.section === section).map((f, i) => [f, i]).sort((a, b) => dateKey(a[0].date) - dateKey(b[0].date) || a[1] - b[1]).map(x => x[0]).filter(f => !seen.has(key3(f)) && seen.add(key3(f)));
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
  for (const f of facts) if (f.state === 'ok' && ['stay', 'investigations', 'allergy'].includes(f.section)) (groups[[f.section, norm(f.label), norm(f.date)].join('|')] ??= []).push(f);
  for (const g of Object.values(groups)) if (new Set(g.map(f => norm(f.value))).size > 1) out.push(`${g[0].label || SECTIONS[g[0].section]} has different values${g[0].date ? ' on ' + g[0].date : ''}: ${g.map(f => f.value).join(' and ')}. Correct or remove one, or add the time to its label.`);
  const odd = stray(course, facts);
  if (odd.length) out.push(`The hospital course has numbers that are not in the confirmed facts: ${odd.join(', ')}.`);
  return [...out, ...missing(facts, none).map(s => `${SECTIONS[s]}: not found. Add it, or mark it as not documented.`)];
}
function line(f) {
  const v = f.value.trim(), l = f.label.trim();
  return ['dcmeds', 'treatment', 'advice', 'followup', 'diagnosis'].includes(f.section) || !l || norm(v).includes(norm(l)) ? v : `${l}: ${v}`;
}
export function build(identity, facts, course, hospital) {
  const sections = [];
  for (const [k, title] of Object.entries(SECTIONS).slice(1)) {
    const rows = confirmed(facts, k), numbered = k === 'dcmeds' || k === 'treatment';
    if (k === 'investigations') { if (rows.length) sections.push({title, table: [['Test', 'Result', 'Date'], ...rows.map(f => [f.label || 'Test', f.value, f.date || 'Not written'])]}); }
    else if (k === 'course' && course.trim()) sections.push({title, lines: course.split('\n').filter(x => x.trim())});
    else if (rows.length) sections.push({title, lines: rows.map((f, i) => (numbered ? `${i + 1}. ` : '') + (f.date && k !== 'dcmeds' ? `${f.date}: ` : '') + line(f))});
    else if (ESSENTIAL.includes(k)) sections.push({title, lines: ['Not documented in the case sheet']});
  }
  return {hospital, head: [...Object.entries(IDENTITY).map(([k, t]) => [t, identity[k] || '']), ...confirmed(facts, 'stay').map(f => [f.label || 'Detail', f.value])], sections};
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

let vault = null, me = null, cases = new Map(), seen = 0, wrong = 0, abort = null;
const pics = new Map();
function lock() { abort?.abort(); vault = me = null; cases = new Map(); for (const u of pics.values()) URL.revokeObjectURL(u); pics.clear(); }
async function enter(raw) {
  vault = await importKey(raw); me = json(await unseal(vault, await get('me'))); seen = Date.now(); wrong = 0; abort = new AbortController();
  for (const k of await keys()) if (k.startsWith('case:')) {
    const c = json(await unseal(vault, await get(k)));
    if (c.updated < Date.now() - KEEP_DAYS * 864e5) { await erase(c); continue; }
    for (const p of c.pages) if (p.status === 'reading' || p.status === 'queued') p.status = 'new';      // the app was closed while reading
    cases.set(c.id, c);
  }
  return who();
}
async function erase(c) { for (const p of c.pages) await del('page:' + p.id); await del('case:' + c.id); cases.delete(c.id); }
const who = () => ({name: me.name, hospital: me.hospital, reader: !!me.api, free: isFree(), approval: me.approval || '', cleared: !isFree() && (me.approval || '').trim().length >= 10});
const badPassword = pw => pw.length < 12 ? 'Use at least 12 characters.' : new Set(pw).size < 5 ? 'Use a less repetitive password.' : '';
async function checkPassword(pw) {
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
export async function picture(pid, part = 0) {
  const k = pid + part;
  if (!pics.has(k)) { const b = await strip(await photo(pid), part); if (!vault) return ''; pics.set(k, URL.createObjectURL(b)); }
  return pics.get(k);
}

/* ---- AI reading, straight from this device to Anthropic with the owner's own key */
const fail = (message, retry = false, wait = 0) => Object.assign(Error(message), {ai: true, retry, wait});
const base64 = b => new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(b); });
const isFree = () => /^(AIza|AQ\.)/.test(me?.api || '');           // a Google key: free, but Google may use and read what is sent
const models = () => isFree() ? ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'] : MODELS;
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
/* the free plan allows about 15 requests a minute for each model, so requests are spaced out */
const turn = {};
const wait = ms => new Promise(r => setTimeout(r, ms));
async function askGoogle(model, prompt, images, schema) {
  const at = Math.max(Date.now(), turn[model] || 0); turn[model] = at + 4300; await wait(at - Date.now());
  if (!me) throw fail('Locked.');
  const r = await send(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {'x-goog-api-key': me.api}, {contents: [{role: 'user', parts: [...images.map(data => ({inline_data: {mime_type: 'image/jpeg', data}})), {text: prompt}]}], generationConfig: {maxOutputTokens: 16000, ...(schema ? {responseMimeType: 'application/json', responseJsonSchema: schema} : {})}});
  const d = await r.json().catch(() => null), why = JSON.stringify(d?.error || '');
  if (r.status === 429) {
    if (/PerDay/i.test(why)) throw fail('Today’s free Google limit is used up. Read the remaining pages tomorrow.');
    throw fail('The free Google limit for this minute is used up. Try again in a minute.', true, parseFloat(/"retryDelay":"([\d.]+)s"/.exec(why)?.[1]) || 20);
  }
  if (/API_KEY|API key/i.test(why) || r.status === 401 || r.status === 403) throw fail('Google rejected the API key. Check it in Settings.');
  if (r.status === 404 && model !== models()[0]) return askGoogle(models()[0], prompt, images, schema);
  if (r.status >= 500) throw fail('The reading service is busy.', true);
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
export async function readPage(askFirst, askSecond) {
  const first = await askFirst(), facts = (Array.isArray(first?.facts) ? first.facts : []).map(fact).filter(Boolean);
  if (!facts.length) throw fail('No clinical writing was found. Take a closer, brighter photo.');
  try {
    const r = await askSecond(facts.map((f, i) => ({id: i, section: SECTIONS[f.section], label: f.label, date: f.date || null, where: f.where})));   // never the values
    const got = new Map((Array.isArray(r?.items) ? r.items : []).map(i => [i?.id, i?.value]));
    facts.forEach((f, i) => { if (!got.has(i)) return; const other = cut(got.get(i), 600), same = !!other && agree(f.section, f.label, f.value, other); f.second = same ? 'same' : 'differs'; f.alt = same ? '' : other; });
    for (const f of (Array.isArray(r?.missed) ? r.missed : []).map(fact).filter(Boolean)) if (!facts.some(g => g.section === f.section && agree(f.section, f.label, g.value, f.value))) facts.push({...f, second: 'only', sure: false});
  } catch (e) { if (!e.ai || e.retry) throw e; }                 // read once only: every fact then needs its own check
  return {patient: Object.fromEntries(['initials', 'age', 'sex'].map(k => [k, cut(first.patient?.[k], 8)])), facts};
}
/* Google's small models see a whole page less sharply, so they also get its three parts */
const CLOSE_UPS = '\nImage 1 is the whole page. Images 2, 3 and 4 are close-ups of its top, middle and bottom. They overlap, so list each item once.';
async function work(c, p) {
  const mine = abort.signal, live = () => !mine.aborted && cases.get(c.id) === c && c.pages.includes(p) && p.status === 'reading';
  for (let n = 1; ; n++) {
    p.status = 'reading';
    try {
      const b = await photo(p.id), parts = [await strip(b, 1), await strip(b, 2), await strip(b, 3)];
      if (isFree()) c.practice = true;
      const {patient, facts} = await readPage(() => isFree() ? ask(models()[0], FIRST + CLOSE_UPS, [b, ...parts], FIRST_SCHEMA) : ask(models()[0], FIRST, [b], FIRST_SCHEMA), items => ask(models()[1], SECOND + JSON.stringify(items), parts, SECOND_SCHEMA));
      if (!live()) return;
      c.facts = c.facts.filter(f => f.page !== p.id);
      const known = new Set(c.facts.filter(f => f.state !== 'no').map(key3));
      for (const f of facts) if (!(known.has(key3(f)) && f.second === 'same' && f.section !== 'course')) c.facts.push({...f, page: p.id});
      Object.assign(p, {status: 'done', error: '', patient}); c.same = false; break;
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
  Promise.all([next(), next()]).catch(() => {});
}

/* ---- Word */
const x = s => String(s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const wp = (t, o = {}) => `<w:p><w:pPr>${o.key ? '<w:keepNext/>' : ''}${o.line ? '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="000000"/></w:pBdr>' : ''}<w:spacing w:before="${o.b || 0}" w:after="${o.a ?? 60}"/>${o.c ? '<w:jc w:val="center"/>' : ''}</w:pPr><w:r><w:rPr>${o.bold ? '<w:b/>' : ''}<w:sz w:val="${o.s || 22}"/></w:rPr><w:t xml:space="preserve">${x(t)}</w:t></w:r></w:p>`;
const wt = (rows, w, hd) => `<w:tbl><w:tblPr><w:tblW w:w="${w.reduce((a, b) => a + b)}" w:type="dxa"/><w:tblBorders>${['top', 'left', 'bottom', 'right', 'insideH', 'insideV'].map(k => `<w:${k} w:val="single" w:sz="4" w:space="0" w:color="808080"/>`).join('')}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>${w.map(n => `<w:gridCol w:w="${n}"/>`).join('')}</w:tblGrid>${rows.map((r, i) => `<w:tr><w:trPr><w:cantSplit/>${hd && !i ? '<w:tblHeader/>' : ''}</w:trPr>${r.map((c, j) => `<w:tc><w:tcPr><w:tcW w:w="${w[j]}" w:type="dxa"/></w:tcPr>${wp(c, {a: 30, b: 30, bold: hd ? !i : !j})}</w:tc>`).join('')}</w:tr>`).join('')}</w:tbl>`;
async function docx(m, approval, practice) {
  const notice = [approval ? '' : 'DRAFT, not signed off', practice ? 'PRACTICE, read by a free AI service' : '', who().cleared && !practice ? '' : 'NOT CLEARED FOR PATIENT USE'].filter(Boolean).join(' | '), W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"', H = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', T = 'application/vnd.openxmlformats-officedocument.wordprocessingml.', R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships', P = 'http://schemas.openxmlformats.org/package/2006/';
  const body = wp(m.hospital, {bold: 1, s: 30, c: 1}) + wp('DISCHARGE SUMMARY', {bold: 1, s: 28, c: 1, a: 160}) + wt(m.head, [3000, 6638]) + m.sections.map(s => wp(s.title, {bold: 1, s: 24, b: 220, a: 80, line: 1, key: 1}) + (s.table ? wt(s.table, [3400, 4238, 2000], 1) : s.lines.map(l => wp(l)).join(''))).join('') + (approval ? wp(`Signed off in Lumina by ${approval.name} on ${approval.at}`, {bold: 1, b: 360}) : '') + wp('Signature: ____________________     Date: ______________', {b: 280});
  const z = new JSZip();
  z.file('[Content_Types].xml', `${H}<Types xmlns="${P}content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="${T}document.main+xml"/><Override PartName="/word/styles.xml" ContentType="${T}styles+xml"/><Override PartName="/word/header1.xml" ContentType="${T}header+xml"/></Types>`);
  z.file('_rels/.rels', `${H}<Relationships xmlns="${P}relationships"><Relationship Id="rId1" Type="${R}/officeDocument" Target="word/document.xml"/></Relationships>`);
  z.file('word/_rels/document.xml.rels', `${H}<Relationships xmlns="${P}relationships"><Relationship Id="rId1" Type="${R}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="${R}/header" Target="header1.xml"/></Relationships>`);
  z.file('word/header1.xml', `${H}<w:hdr ${W}>${wp(notice, {bold: 1, c: 1})}</w:hdr>`);
  z.file('word/styles.xml', `${H}<w:styles ${W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>`);
  z.file('word/document.xml', `${H}<w:document ${W} xmlns:r="${R}"><w:body>${body}<w:sectPr><w:headerReference w:type="default" r:id="rId2"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="600" w:footer="600" w:gutter="0"/></w:sectPr></w:body></w:document>`);
  return z.generateAsync({type: 'blob', mimeType: T + 'document'});
}

/* ---- backup: the encrypted records as they are, useless without the password */
const b64 = u => { let s = ''; for (let i = 0; i < u.length; i += 32768) s += String.fromCharCode(...u.subarray(i, i + 32768)); return btoa(s); }, unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
async function backup() {
  const a = await get('account'), parts = [`{"lumina":1,"account":${JSON.stringify({salt: b64(a.salt), key: b64(a.key)})},"records":{`]; let n = 0;
  for (const k of await keys()) if (k !== 'account') parts.push(`${n++ ? ',' : ''}${JSON.stringify(k)}:"${b64(await get(k))}"`);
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
const touch = async c => { c.rev++; c.updated = Date.now(); if (vault && cases.get(c.id) === c) await put('case:' + c.id, await seal(vault, c)); };
const summary = c => build(c.identity, c.facts, c.course, me.hospital);
const judged = c => me.api ? c.pages : c.pages.map(p => p.status === 'new' ? {...p, status: 'done'} : p);
function out(c) {
  const done = c.facts.filter(f => f.original != null && f.state !== 'todo'), fixed = done.filter(f => f.state === 'ok' && norm(f.value) !== norm(f.original));
  return structuredClone({id: c.id, status: c.status, rev: c.rev, identity: c.identity, course: c.course, none: c.none, note: c.note, approval: c.approval, facts: c.facts.map(f => ({...f, own_check: ownCheck(f)})),
    pages: c.pages.map(({id, n, status, error, small}) => ({id, n, status, error, small})), blockers: blockers(c.facts, judged(c), c.course, c.none, c.same), missing: missing(c.facts, c.none), different_patients: differ(c.pages) && !c.same,
    summary: c.final || summary(c), accuracy: {checked: done.length, corrected: fixed.length, removed: done.filter(f => f.state === 'no').length, added: c.facts.filter(f => f.second === 'hand').length, corrected_flagged: fixed.filter(f => f.second !== 'same' || !f.sure).length}, consultants: [], consultant: null, can_approve: false, owner: true});
}
export async function call(method, path, b) {
  const [p, query] = path.split('?'), s = p.split('/').slice(1);
  if (p === '/state') return {account: !!(await get('account'))};
  if (p === '/create') {
    if (await get('account')) stop(409, 'This device already has an account.');
    if (badPassword(b.password)) stop(422, badPassword(b.password));
    const raw = crypto.getRandomValues(new Uint8Array(32));
    await put('me', await seal(await importKey(raw), {name: b.name.trim(), hospital: b.hospital.trim(), api: '', approval: ''}));
    await put('account', await wrap(b.password, raw)); navigator.storage?.persist?.().catch(() => {});
    return enter(raw);
  }
  if (p === '/login') return enter(await checkPassword(b.password));
  if (p === '/restore') return restore(b.file, b.password);
  if (p === '/logout') return lock(), {};
  if (p === '/wipe') { await db('readwrite', s => s.clear()); lock(); return {}; }
  if (vault && seen < Date.now() - IDLE_MINUTES * 6e4) lock();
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
  if (p === '/password') { const raw = await checkPassword(b.current); if (badPassword(b.new)) stop(422, badPassword(b.new)); await put('account', await wrap(b.new, raw)); return who(); }
  if (p === '/backup') return backup();
  if (p === '/cases' && method === 'GET') return [...cases.values()].sort((a, b) => b.updated - a.updated).map(c => ({id: c.id, name: c.identity.name, ipno: c.identity.ipno, status: c.status, facts: c.facts.length, left: c.facts.filter(f => f.state === 'todo').length}));
  if (p === '/cases') { const c = {id: id(), status: 'open', rev: 1, identity: {name: b.name.trim(), ipno: b.ipno.trim(), dept: '', consultant: ''}, course: '', none: [], same: false, note: '', approval: null, final: null, facts: [], pages: [], history: [], updated: Date.now()}; cases.set(c.id, c); await touch(c); return {id: c.id}; }
  const c = s[0] === 'cases' ? cases.get(s[1]) : [...cases.values()].find(c => (s[0] === 'facts' ? c.facts : c.pages).some(x => x.id === s[1]));
  if (!c) stop(404, 'This case was not found.');
  if (method === 'GET' && !s[2]) return out(c);
  if (s[2] === 'word') {
    if (c.approval) return docx(c.final, c.approval, c.practice);
    const no = out(c).blockers; if (no.length) stop(422, 'Finish checking before you download. ' + no[0]);
    return docx(summary(c), null, c.practice);
  }
  if (s[2] === 'reopen') { Object.assign(c, {status: 'open', approval: null, final: null, note: b.note || ''}); await touch(c); return out(c); }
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
    const pg = {id: id(), n: Math.max(0, ...c.pages.map(p => p.n)) + 1, status: 'new', error: '', small: side < 900, sha, patient: null};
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
  else if (s[2] === 'facts') { if (b.value.includes('[?]')) stop(422, 'Type what the sheet says in place of [?].'); c.facts.push({id: id(), page: null, section: b.section, label: b.label.trim(), value: b.value.trim(), date: b.date.trim(), original: null, alt: '', part: 0, sure: true, second: 'hand', state: 'ok', ver: 1}); c.none = c.none.filter(x => x !== b.section); }
  else if (s[2] === 'confirm-easy') { const k = new URLSearchParams(query).get('section'); for (const f of c.facts) if (f.section === k && f.state === 'todo' && !ownCheck(f)) change(f, 'ok'); }
  else if (s[2] === 'approve') {
    await checkPassword(b.password);
    if (c.rev !== b.rev) stop(409, 'This case changed. Check it again.');
    const no = out(c).blockers; if (!c.identity.name) no.push('The patient’s name is missing.'); if (no.length) stop(422, no.join(' '));
    c.final = summary(c); c.status = 'approved'; c.note = '';
    c.approval = {name: me.name, at: new Date().toLocaleString('en-GB', {day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit'}).replace(',', '')};
  }
  else stop(404, 'Not found.');
  await touch(c); return out(c);
}
