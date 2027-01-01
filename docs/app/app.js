import {call, picture} from './local.js';
import {readUnit} from './units.js';
import {hints} from './hints.js';
import {find, meanings} from './abbr.js';
import {unmentioned} from './labcheck.js';
import {abhaFrom, claimCheck, codes, scheme, suggest} from './claims.js';
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const main = $('#main'), dlg = $('#dlg');
const SECTIONS = {stay: 'Admission details', admdx: 'Admitting diagnosis', diagnosis: 'Final diagnosis', complaints: 'Chief complaints', obstetric: 'Obstetric history', menstrual: 'Menstrual history', past: 'Past and personal history', family: 'Family history', allergy: 'Allergies', exam: 'On examination', investigations: 'Investigations', procedures: 'Operations and procedures', treatment: 'Treatment given', course: 'Course in the hospital', condition: 'Condition at discharge', dcmeds: 'Discharge medicines', advice: 'Discharge advice', followup: 'Follow-up'};
const PATIENT = {name: 'Patient name', ipno: 'IP number', uhid: 'UHID number', ward: 'Ward', dod: 'Discharge date', guardian: 'Husband or guardian', explained_to: 'Summary explained to'};
const TEAM = {dept: 'Department', chief: 'Unit chief', consultant: 'Consultants', pgs: 'Duty postgraduates', emergency: 'Emergency contact', explained_by: 'Summary explained by'};
const CLAIM = {abha: 'ABHA number', abha_addr: 'ABHA address', mobile: 'Mobile number', dob: 'Date of birth', icd: 'ICD-10 code', doatime: 'Time of admission', dodtime: 'Time of discharge', payer: 'Insurer or TPA', policy: 'Policy number', mlc: 'MLC number', regno: 'Consultant’s registration number', hfr: 'Hospital’s facility ID (HFR)'};
const SCHEME = {pmjay: 'PM-JAY ID', pmcase: 'PM-JAY case ID', package: 'Package booked', address: 'Patient’s address', qual: 'Consultant’s qualification', hosp: 'Hospital address, district and scheme code'};
let me = null, c = null, view = 'photos', timer = 0, busy = false;
const typed = new Map();             // text being edited, by fact

/* a case sheet with its checked mark, drawn once and used on the first screens */
const ART = `<svg viewBox="0 0 170 160" aria-hidden="true"><rect x="38" y="22" width="92" height="120" rx="14" fill="#1c30c4" transform="rotate(8 84 82)"/><g transform="rotate(-6 84 80)"><rect x="34" y="14" width="92" height="122" rx="14" fill="#fff"/><rect x="60" y="6" width="40" height="18" rx="9" fill="#15163a"/><rect x="46" y="58" width="68" height="17" rx="5" fill="#ffd23f"/><g fill="none" stroke="#2f4bff" stroke-width="5" stroke-linecap="round"><path d="M48 43c6-7 9 6 15 0s9 6 15 0 9 5 14 0M50 67c6-7 9 6 15 0s9 6 15 0 9 5 15 0 7 3 10 0M48 91c6-7 9 6 15 0s9 6 14 0M48 113c6-7 9 6 15 0s9 5 12 0"/></g></g><circle cx="126" cy="116" r="29" fill="#8ff0c5"/><path d="M112 117l10 10 19-21" fill="none" stroke="#15163a" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const hello = () => { const h = new Date().getHours(); return h < 5 ? 'Still up' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; };

const say = t => { const m = $('#msg'); m.className = ''; m.textContent = t || ''; m.hidden = !t; if (t) m.scrollIntoView({block: 'nearest'}); };

async function api(method, path, body) {
  try { return await call(method, path, body); } catch (e) {
    if (e.status === 401 && me) { reset(); signIn(); }
    if (!e.status && !e.ai) e = Error(e.name === 'Error' ? e.message : 'Something went wrong on this device. Reload and try again.');
    throw e;
  }
}
/* photos are decrypted one at a time, as they appear */
new MutationObserver(() => { for (const i of document.querySelectorAll('img[data-pic]')) { const p = i.dataset.pic, alt = i.alt; delete i.dataset.pic; i.alt = ''; picture(p, +i.dataset.part || 0).then(u => { if (u) { i.src = u; i.alt = alt; } }).catch(() => {}); } }).observe(document.body, {childList: true, subtree: true});
/* runs one action at a time and shows any error */
let running = Promise.resolve();
function act(fn, button) { return busy ? undefined : running = doAct(fn, button); }
async function doAct(fn, button) {
  busy = true; say(''); if (button) button.disabled = true;
  try { return await fn(); } catch (e) { say(e.message); if (e.status === 409 && c) await refresh().catch(() => {}); } finally { busy = false; if (button?.isConnected) button.disabled = false; }
}
function reset() { me = c = null; clearTimeout(timer); step = null; editing.clear(); typed.clear(); if (dlg.open) dlg.close(); dlg.innerHTML = $('#top').innerHTML = main.innerHTML = ''; }

/* ---- install on the home screen */
let installer = null;
const installed = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone;
const isApple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const installBox = () => installed() ? '' : installer ? '<div class="row"><button data-a="install">Install app</button></div>' : isApple ? '<p class="soft gap">To install: open this page in Safari, tap Share, then Add to Home Screen.</p>' : '';
addEventListener('beforeinstallprompt', e => { e.preventDefault(); installer = e; const b = $('#inst'); if (b) b.innerHTML = installBox(); });
addEventListener('appinstalled', () => { installer = null; const b = $('#inst'); if (b) b.innerHTML = ''; });

/* ---- opening the app */
async function signIn() {
  const {account, bio, open} = await call('GET', '/state');
  if (open) { me = await call('POST', '/login', {}); return home(); }
  main.innerHTML = account ? `<div class="hero top"><div class="hi"><div><h1>Welcome back</h1><p class="soft gap">Your cases are locked on this device.</p></div>${ART}</div>${bio ? '<div class="pick"><button class="pri" data-a="biologin">Open with fingerprint or face</button></div>' : ''}</div>
  <form id="f"><input class="file" autocomplete="username" value="lumina" tabindex="-1" aria-hidden="true"><label>Password<input id="p" type="password" autocomplete="current-password" required></label><label class="tick"><input id="np" type="checkbox"> Don’t ask for the password again on this device</label><button class="${bio ? '' : 'pri'}">Open</button></form><div id="inst">${installBox()}</div><p class="gap"><button class="bare" data-a="forgot">Forgot your password?</button></p>`
  : `<div class="hero top"><div class="hi"><div><h1>Case sheet in. Summary out.</h1></div>${ART}</div><p>Photograph the case sheet, check the facts, download the discharge summary. Your cases stay on this device.</p></div>
  <form id="f"><label>Your name, as it should appear on summaries<input id="sn" autocomplete="name" maxlength="200" required></label><label>Hospital<input id="sh" maxlength="200" required></label><p class="soft">No password for now, so anyone who can open this phone can open your cases. Use made-up practice cases, and set a password in Settings before anything real. Cases you haven’t touched for 30 days are deleted.</p><button class="pri">Start</button></form><div id="inst">${installBox()}</div>
  <h2>Moving from another device?</h2><form id="r"><label>Backup file<input id="rf" type="file" accept=".json,application/json" required></label><label>Its password<input id="rp" type="password" autocomplete="off" required></label><button>Restore backup</button></form>`;
  $('#f').onsubmit = e => { e.preventDefault(); act(async () => { if (account) { const password = $('#p').value, never = $('#np').checked; me = await api('POST', '/login', {password}); if (never) me = await api('POST', '/password', {current: password, off: true}); } else me = await api('POST', '/create', {name: $('#sn').value, hospital: $('#sh').value}); await home(); }, $('#f button')); };
  if ($('#r')) $('#r').onsubmit = e => { e.preventDefault(); act(async () => { me = await api('POST', '/restore', {file: $('#rf').files[0], password: $('#rp').value}); await home(); }, $('#r button')); };
}
const UNIT = {title: 'Name for this unit', ...TEAM, followup: 'Usual follow-up line'};
const unitForm = u => ask(`<h3>${u.id ? 'Edit unit' : 'New unit'}</h3>${u.read ? '<p class="soft">Taken from your file. Check each line before you save.</p>' : ''}${Object.entries(UNIT).map(([k, t]) => `<label>${t}<input data-u="${k}" value="${esc(u[k])}" maxlength="${k === 'emergency' ? 80 : k === 'dept' ? 120 : 200}" autocomplete="off"></label>`).join('')}<div class="row"><button class="pri">Save unit</button>${NO}</div>`, async () => { me = await api('POST', '/units', {id: u.id, ...Object.fromEntries([...dlg.querySelectorAll('[data-u]')].map(i => [i.dataset.u, i.value]))}); settings(); say('Unit saved.'); $('#msg').className = 'good'; });
function settings() {
  header('Settings', true);
  main.innerHTML = `<h1>Settings</h1>
  <h2>AI reading</h2><p>${me.free ? 'Connected to Google Gemini, free plan. <b>Practice sheets only.</b> Google may use what you send, and its staff may read it.' : me.reader ? 'Connected. Photos go straight from this device to Anthropic, using your key.' : 'Not connected. You can type the facts yourself, or add your own API key to have photos read.'}</p>
  <form id="kf"><label>API key<input id="kk" type="password" autocomplete="off" placeholder="${me.reader ? 'Saved' : 'AIza… or sk-ant-…'}" required></label><p class="soft">Google Gemini: free key from aistudio.google.com, for practice sheets only. Anthropic: paid, so set a monthly spending limit first. The key is tested, then kept on this device.${me.open ? ' With no password set, anyone who can open this phone could use it.' : ''}</p><div class="row"><button class="pri">Save key</button>${me.reader ? '<button type="button" data-a="nokey">Remove key</button>' : ''}</div></form>
  <h2>How well it reads</h2><div id="score"></div><div id="beds"></div>${lookup()}
  <h2>Your units</h2><p>Save the department, unit chief, consultants and duty postgraduates once, then fill them in with one tap.</p>
  ${me.units.map(u => `<div class="r"><div><b>${esc(u.title)}</b><br><span class="soft">${esc([u.chief, u.consultant].filter(Boolean).join(', ') || 'No doctors yet')}</span></div><div class="acts"><button class="bare" data-a="editunit" data-i="${u.id}">Edit</button><button class="bare" data-a="dropunit" data-i="${u.id}">Remove</button></div></div>`).join('')}
  <div class="row"><input class="file" id="uw" type="file" accept=".docx"><label class="btn pri" for="uw">Read from an old summary</label><button data-a="editunit">Type it in</button></div><p class="soft gap">Choose a Word file (.docx) of an earlier discharge summary. Only the unit's details are taken. The file is read on this device and is not kept.</p>
  ${me.open ? '' : '<h2>Faster opening</h2>'}${me.open ? '' : me.bio ? '<p>Fingerprint or face unlock is on.</p><div class="row"><button data-a="nobio">Turn it off</button></div>' : '<p>Open Lumina with your fingerprint or face. Anyone who can unlock this phone that way can then open your cases.</p><div class="row"><button data-a="bio">Turn it on</button></div>'}
  <h2>Your details</h2><form id="df"><label>Your name<input id="dn" maxlength="200" value="${esc(me.name)}" required></label><label>Hospital<input id="dh" maxlength="200" value="${esc(me.hospital)}" required></label><label>Reference of the hospital’s written approval<input id="da" maxlength="200" value="${esc(me.approval)}"></label><p class="soft">Until this is filled in and a password is set, every screen and Word file says “Not cleared for patient use”.</p><button>Save details</button></form>
  <h2>Backup</h2><p>Cases exist only on this device. A backup is encrypted and opens only with ${me.open ? 'a password you choose for it' : 'your password'}.</p><div class="row"><button data-a="backup">Save a backup file</button></div>
  <h2>Password</h2>${me.open ? '<p>Off. Anyone who can open this phone can open your cases. Set one before any real patient.</p>' : ''}<form id="pf">${me.open ? '' : '<label>Current password<input id="p" type="password" autocomplete="current-password" required></label>'}<label>New password, at least 12 characters<input id="n" type="password" autocomplete="new-password" minlength="12" required></label><p class="soft">Nobody can reset it. If you forget it, the cases on this device are lost.</p><div class="row"><button>${me.open ? 'Set password' : 'Change password'}</button>${me.open ? '' : '<button type="button" data-a="nopass">Turn password off</button>'}</div></form>
  <h2>Erase</h2><div class="row"><button data-a="forgot">Erase everything on this device</button></div>`;
  const on = (f, fn) => { $(f).onsubmit = e => { e.preventDefault(); act(async () => { me = await fn(); settings(); say(f === '#kf' ? 'The key works and is saved.' : 'Saved.'); $('#msg').className = 'good'; }, $(f + ' button')); }; };
  api('GET', '/score').then(s => { const p = s.all ? Math.floor(100 * s.right / s.all) : 0, el = $('#score'); if (el) el.innerHTML = !s.all ? '<p>Goal: 75% of lines right first time. Your score appears after you check a page read by AI.</p>' : `<p><b>${p}% right first time</b> (${s.right} of ${s.all} lines). Goal: 75%. ${s.all < 100 ? 'Check at least 100 lines before you trust this number.' : p >= 75 ? 'Goal reached on your sheets.' : 'Below the goal.'}</p><progress max="100" value="${p}" aria-label="Lines right first time"></progress><p class="soft">${Object.entries(s.by).sort((a, b) => a[1].right / a[1].all - b[1].right / b[1].all).map(([k, v]) => `${SECTIONS[k]} ${v.right}/${v.all}`).join(', ')}. Lines it missed count as wrong. Every line still needs your check, whatever the score.</p>`; const bd = $('#beds'); if (bd && s.beds) bd.innerHTML = `<h2>Time to discharge</h2><p>Last 7 days: ${s.beds} bed${s.beds > 1 ? 's' : ''} freed, a median of <b>${mins(s.median)}</b> from decision to free bed.</p>`; });
  $('#uw').onchange = e => { const f = e.target.files[0]; e.target.value = ''; if (f) act(async () => { unitForm(await readUnit(f)); }); };
  on('#kf', () => api('POST', '/me', {api: $('#kk').value}));
  on('#df', () => api('POST', '/me', {name: $('#dn').value, hospital: $('#dh').value, approval: $('#da').value}));
  on('#pf', () => api('POST', '/password', {current: $('#p')?.value, new: $('#n').value}));
}
function header(title, back) {
  $('#top').innerHTML = `<div><div class="bar">${back ? '<button class="bare" data-a="home">Back</button>' : ''}<b>${esc(title)}</b>${back ? '<span></span>' : '<span><button class="bare" data-a="settings">Settings</button>' + (me.open ? '' : '<button class="bare" data-a="out">Lock</button>') + '</span>'}</div>
  ${me.free ? '<p class="trial">Free AI reader: practice sheets only, no real patients</p>' : me.cleared ? '' : '<p class="trial">Not cleared for patient use</p>'}
  ${back && c ? `<nav aria-label="Steps">${[['photos', 'Photos'], ['check', 'Check'], ['summary', 'Summary']].map(([k, t]) => `<button data-a="go" data-k="${k}" aria-current="${view === k}">${t}</button>`).join('')}</nav>` : ''}</div>`;
}

/* ---- case list */
const pickers = text => `<div class="pick"><input class="file" id="cam" type="file" accept="image/jpeg,image/png,image/webp" capture="environment"><label class="btn pri" for="cam">${text}</label><input class="file" id="gal" type="file" accept="image/jpeg,image/png,image/webp" multiple><label class="btn" for="gal">Choose photos</label></div>`;
const onPick = fn => { for (const k of ['#cam', '#gal']) if ($(k)) $(k).onchange = e => { const f = [...e.target.files]; e.target.value = ''; if (f.length) act(() => fn(f)); }; };
const when = t => new Date(t).toLocaleString('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
/* from the decision to the free bed */
const STEPS = ['Decision to discharge', 'Summary ready', 'Senior resident reviewed', 'Consultant signed', 'Bills cleared', 'Bed free'];
const mins = n => n < 60 ? `${n} min` : `${Math.floor(n / 60)} h ${n % 60} min`;
const took = s => `${mins(Math.round(((s[5] || Date.now()) - s[0]) / 60000))}${s[5] ? ', bed free' : ' so far'}`;
async function home() {
  clearTimeout(timer); c = null; view = 'photos'; step = null; editing.clear(); typed.clear();
  header(me.hospital);
  const list = await api('GET', '/cases');
  const st = x => x.status === 'approved' ? '<span class="tag fine">Signed off</span>' : x.status === 'submitted' ? (x.yours ? '<span class="tag">Needs your approval</span>' : 'Sent for approval') : x.left ? `<span class="tag">${x.left} to check</span>` : x.facts ? '<span class="tag fine">Ready</span>' : 'Started';
  const open = list.filter(x => x.left || x.yours).length;
  main.innerHTML = `<div class="hero"><div class="hi"><div><h1>${hello()}, ${esc(me.name)}</h1><p class="soft gap">${open ? `${open} case${open > 1 ? 's' : ''} waiting for you.` : list.length ? 'Nothing waiting. Start the next one.' : 'From case sheet to Word file in three steps.'}</p></div>${ART}</div>${pickers('Photograph a case sheet')}</div>
  ${list.length ? `<h2>Your cases</h2>${list.length > 5 ? '<input id="find" type="search" placeholder="Find by name or IP number" aria-label="Find a case">' : ''}<ul class="cases">${list.map(x => `<li><button data-a="case" data-i="${x.id}"><span class="face k${[...x.id].reduce((n, l) => n + l.charCodeAt(0), 0) % 4}" aria-hidden="true">${esc((x.name.trim()[0] || '?').toUpperCase())}</span><span class="mid"><b>${esc(x.name) || 'No name yet'}</b><br><span class="soft">${x.ipno ? `IP ${esc(x.ipno)}, ` : ''}${when(x.updated)}${x.steps?.[0] && !x.steps[5] ? `<br>Discharge: ${took(x.steps)}, next ${STEPS[x.steps.findLastIndex(Boolean) + 1].toLowerCase()}` : ''}</span></span><span>${st(x)}</span></button></li>`).join('')}</ul>` : '<ol class="how"><li>Photograph each page</li><li>Check the facts beside the photo</li><li>Sign off and get the Word file</li></ol>'}`;
  if ($('#find')) $('#find').oninput = e => { const q = e.target.value.trim().toLowerCase(); main.querySelectorAll('.cases li').forEach(li => { li.hidden = !li.innerText.toLowerCase().includes(q); }); };
  onPick(async files => {
    const r = await api('POST', '/cases', {name: '', ipno: ''});
    c = await api('GET', '/cases/' + r.id); view = 'photos'; draw();
    try { await add(files); } finally { if (c?.id === r.id && !c.pages.length) { await api('DELETE', '/cases/' + r.id); await home(); } }
  });
}
async function openCase(id) {
  c = await api('GET', '/cases/' + id); step = null;
  view = c.status !== 'open' ? 'summary' : c.facts.some(f => f.state === 'todo') ? 'check' : c.facts.length ? 'summary' : 'photos';
  draw(); scrollTo(0, 0);
}
async function refresh() { if (c) { c = await api('GET', '/cases/' + c.id); redraw(); } }
const pending = () => c.pages.filter(p => p.status === 'queued' || p.status === 'reading').length;
function draw() {
  if (!c) return;
  notes = hints(c);
  header(c.identity.name || 'New case', true);
  ({photos, check, summary})[view]();
  clearTimeout(timer);
  if (pending()) timer = setTimeout(poll, 1500);
}
const redraw = () => { const y = scrollY; draw(); scrollTo(0, y); };
async function poll() {
  const id = c?.id;
  if (!id) return;
  try {
    const next = await api('GET', '/cases/' + id, {quiet: true});
    if (c?.id !== id) return;
    if (next.rev < c.rev) { timer = setTimeout(poll, 500); return; }          // an answer from before the last tap
    const working = /^(TEXTAREA|INPUT|SELECT)$/.test(document.activeElement?.tagName) || dlg.open || busy || pressing || editing.size;
    if (working || JSON.stringify(next) === JSON.stringify(c)) timer = setTimeout(poll, 1500);
    else { c = next; redraw(); }
  } catch { if (me && c?.id === id) timer = setTimeout(poll, 8000); }
}

/* ---- photos */
const STATE = {new: 'Not read yet', queued: 'Waiting', reading: 'Reading…', done: 'Read'};
const shot = (p, part = 0) => `<img data-pic="${p.id}" data-part="${part}" alt="Page ${p.n}${part ? ', the part where this is written' : ''}">`;
function photos() {
  const lock = c.status !== 'open', n = pending(), bad = c.pages.filter(p => p.status === 'failed' || (p.status === 'new' && me.reader && !adding)), left = c.facts.filter(f => f.state === 'todo').length;
  main.innerHTML = `${lock ? '<h1>Photos</h1><p class="gap">This case is locked. Reopen it from Summary to add pages.</p>' : pickers(c.pages.length ? 'Add the next page' : 'Take a photo')}
  <p id="prog" class="gap" role="status">${n ? `Reading ${n} page${n > 1 ? 's' : ''}. ${me.device ? 'Keep the app open. ' : ''}${left ? 'You can start checking now.' : ''}` : ''}</p>
  ${me.reader || lock ? '' : `<p class="note">Photo reading is off, so you type the facts.${me.device ? ' <button class="bare" data-a="settings">Turn it on</button>' : ''}</p>`}
  ${lock ? '' : '<div class="row"><input class="file" id="lp" type="file" accept="application/pdf,.pdf" multiple><label class="btn" for="lp">Add lab reports (PDF)</label></div><p class="soft">Printed lab PDFs are read on this device, without AI.</p>'}
  ${bad.length && !lock && me.reader ? `<div class="row"><button data-a="read">Read ${bad.length} page${bad.length > 1 ? 's' : ''} ${bad.some(p => p.status === 'failed') ? 'again' : 'now'}</button></div>` : ''}
  <div class="pages">${c.pages.map(p => `<div>${shot(p)}<p>Page ${p.n}. ${esc(p.status === 'failed' ? p.error : p.status === 'new' && !me.reader ? 'Saved' : STATE[p.status])} ${p.small ? '<span class="tag">Low resolution</span>' : ''}${p.light ? ' <span class="soft">Read by the smaller free model, because today’s limit for the best one is used up.</span>' : ''}</p>${lock || p.status === 'reading' ? '' : `<button class="bare" data-a="drop" data-i="${p.id}">Remove</button>`}</div>`).join('')}</div>
  ${c.pages.length && (c.facts.length || !me.reader) ? `<div class="go"><button class="pri" data-a="go" data-k="${left || !me.reader ? 'check' : 'summary'}">${left ? 'Check the facts' : me.reader ? 'Go to summary' : 'Type the facts'}</button></div>` : ''}`;
  onPick(add);
  if ($('#lp')) $('#lp').onchange = e => { const fs = [...e.target.files]; e.target.value = ''; act(() => labs(fs)); };
}
const jpeg = cv => new Promise(r => cv.toBlob(r, 'image/jpeg', .92));
async function shrink(f) {
  let b;
  try { b = await createImageBitmap(f, {imageOrientation: 'from-image'}); } catch { throw Error('That file could not be opened. Use a JPEG or PNG photo.'); }
  const k = Math.min(1, 2576 / Math.max(b.width, b.height)), cv = document.createElement('canvas');
  cv.width = Math.round(b.width * k); cv.height = Math.round(b.height * k);
  cv.getContext('2d').drawImage(b, 0, 0, cv.width, cv.height); b.close();
  return jpeg(cv);
}
/* results from the laboratory's own PDF. The person compares them with the report once, then adds them together */
const bareId = t => String(t || '').toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/^(IP|UHID)+(?=\d)/, '');
const WHY = {scanned: 'is a scan or photo, with no text to read. Add it as a photo instead.', unsupported: 'has a layout this app can’t read yet. Add a photo of it, or type the results.', 'multi-draw': 'holds samples from more than one time. Add them as separate reports.', 'id-conflict': 'names more than one patient. Nothing was added.'};
async function labs(files) {
  const {readPdf, results} = await import('./labpdf.js'), bad = []; let added = 0;
  for (const f of files) {
    let r; try { r = await readPdf(f); } catch (e) { bad.push(`${f.name} could not be opened.`); continue; }
    const list = results(r), ids = {uhid: r.uhid, ipno: r.ip}, clash = Object.keys(ids).find(k => ids[k] && c.identity[k] && bareId(ids[k]) !== bareId(c.identity[k]));
    if (clash) { bad.push(`${f.name} is for a different ${clash === 'uhid' ? 'UHID' : 'IP number'} (${ids[clash]}). Nothing was added.`); continue; }
    if (!list.length) { bad.push(`${f.name} ${WHY[r.reason] || WHY.unsupported}`); continue; }
    const pick = await new Promise(done => {
      dlg.innerHTML = `<h3>Results from ${esc(f.name)}</h3><p>${[r.uhid && `UHID <b>${esc(r.uhid)}</b>`, r.ip && `IP <b>${esc(r.ip)}</b>`].filter(Boolean).join(', ') || '<b>This report shows no patient number.</b>'} ${list[0].date ? `Collected ${esc(list[0].date)}.` : 'No collection date was found.'}</p><p class="soft">Check that it is this patient, and compare the numbers with the report.${r.ambiguous ? ' Some tests appeared twice with different values and were left out.' : ''} Tests with names the app doesn’t know are not listed.</p>${list.map((x, i) => `<label class="tick"><input type="checkbox" data-l="${i}" checked> ${esc(x.label)}: ${esc(x.value)}</label>`).join('')}<div class="row"><button class="pri" id="ok">Add these results</button><button id="no">Cancel</button></div>`;
      $('#ok').onclick = () => { done([...dlg.querySelectorAll('[data-l]')].filter(x => x.checked).map(x => list[x.dataset.l])); dlg.close(); };
      $('#no').onclick = () => dlg.close();
      dlg.addEventListener('close', () => done([]), {once: true}); dlg.showModal();
    });
    for (const x of pick) { c = await api('POST', `/cases/${c.id}/facts`, {section: 'investigations', ...x, ...(me.device ? {src: 'pdf'} : {})}); added++; }
    const fill = Object.fromEntries(Object.entries(ids).filter(([k, v]) => pick.length && v && !c.identity[k]));
    if (Object.keys(fill).length) c = await api('PATCH', '/cases/' + c.id, {identity: {...c.identity, ...fill}});
  }
  redraw(); say([added ? `${added} result${added > 1 ? 's' : ''} added.` : '', ...bad].filter(Boolean).join(' ')); if (added && !bad.length) $('#msg').className = 'good';
}
/* how sharp a photo is: the strength of its finest detail at a fixed size */
async function sharpness(blob) {
  const b = await createImageBitmap(blob), k = 1200 / Math.max(b.width, b.height), w = Math.round(b.width * k), h = Math.round(b.height * k), cv = document.createElement('canvas'); cv.width = w; cv.height = h;
  const x = cv.getContext('2d', {willReadFrequently: true}); x.drawImage(b, 0, 0, w, h); b.close();
  const d = x.getImageData(0, 0, w, h).data, g = i => d[i * 4 + 1]; let s = 0, q = 0, n = 0;
  for (let j = 2; j < h - 2; j += 2) for (let i = 2; i < w - 2; i += 2) { const p = j * w + i, v = 4 * g(p) - g(p - 1) - g(p + 1) - g(p - w) - g(p + w); s += v; q += v * v; n++; }
  return {sharp: q / n - (s / n) ** 2};
}
let adding = false;
/* each page starts being read as soon as it is saved */
async function add(files) {
  const id = c.id, blurred = []; adding = true;
  try {
    for (const [i, f] of files.entries()) {
      let blob = await shrink(f);
      const {sharp} = await sharpness(blob); if (sharp < 14) blurred.push(i + 1);
      if (me.reader && !me.free) blob = await hide(blob, i + 1, files.length);      // it is about to leave the phone, so names go first
      if (!blob) continue;
      if ($('#prog')) $('#prog').textContent = `Saving page ${i + 1} of ${files.length}…`;
      const d = new FormData(); d.append('photo', blob, 'page.jpg');
      try { await api('POST', `/cases/${id}/pages`, d); } catch (e) { if (e.status === 409 && files.length > 1) continue; throw e; }
      if (me.reader) await api('POST', `/cases/${id}/read`);
      await refresh();
    }
  } finally { adding = false; if (me && c) await refresh().catch(() => {}); }
  if (blurred.length) say(files.length === 1 ? 'That photo looks blurred. Take it again for a better reading.' : `Photo${blurred.length > 1 ? 's' : ''} ${blurred.join(', ')} of ${files.length} look${blurred.length > 1 ? '' : 's'} blurred. Take ${blurred.length > 1 ? 'them' : 'it'} again for a better reading.`);
}
const hide = (blob, i, n) => new Promise(async done => {
  const b = await createImageBitmap(blob), boxes = []; let from = null, cur = null;
  dlg.innerHTML = `<h3>${n > 1 ? `Photo ${i} of ${n}: hide` : 'Hide'} names and numbers</h3><p class="soft">Drag over them to black them out before the photo is read.</p><canvas></canvas><div class="row"><button class="pri" id="ok">Use photo</button><button id="un">Undo</button><button id="no">Skip photo</button></div>`;
  const cv = $('canvas', dlg), x = cv.getContext('2d'); cv.width = b.width; cv.height = b.height;
  const paint = () => { x.drawImage(b, 0, 0); x.fillStyle = '#000'; for (const r of cur ? [...boxes, cur] : boxes) x.fillRect(...r); };
  const at = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
  const end = r => { dlg.oncancel = dlg.onclose = null; b.close(); if (dlg.open) dlg.close(); done(r); };
  cv.onpointerdown = e => { cv.setPointerCapture(e.pointerId); from = at(e); };
  cv.onpointermove = e => { if (!from) return; const q = at(e); cur = [Math.min(q[0], from[0]), Math.min(q[1], from[1]), Math.abs(q[0] - from[0]), Math.abs(q[1] - from[1])]; paint(); };
  cv.onpointerup = cv.onpointercancel = () => { if (cur && cur[2] > 8 && cur[3] > 8) boxes.push(cur); from = cur = null; paint(); };
  $('#un', dlg).onclick = () => { boxes.pop(); paint(); };
  $('#no', dlg).onclick = () => end(null); dlg.onclose = () => end(null);
  $('#ok', dlg).onclick = async () => { if (!boxes.length) return end(blob); paint(); end(await jpeg(cv)); };
  paint(); dlg.showModal();
});

/* ---- check: one page at a time, each fact under the part of the photo it came from */
let step = null; const editing = new Set();
const groups = () => c.pages.map(p => { const parts = [1, 2, 3, 0].map(part => ({part, facts: c.facts.filter(f => f.page === p.id && f.part === part)})).filter(g => g.facts.length); return {key: p.id, p, parts, facts: parts.flatMap(g => g.facts)}; }).filter(g => g.facts.length);
const isTodo = f => f.state === 'todo';
let notes = [];                       // what the second look found, worked out again at every draw
const noted = f => notes.filter(n => n.ids.includes(f.id));
const needs = f => f.own_check || noted(f).length > 0;
const gloss = f => { const m = isTodo(f) ? meanings(f) : []; return m.length ? `<p class="means">${m.map(m => `<b>${esc(m.short)}</b> ${m.open ? 'could be' : ':'} ${esc(m.means)}`.replace('</b> :', '</b>:')).join('. ')}</p>` : ''; };
const lookup = () => '<details id="d-abbr"><summary>Look up a short form</summary><input id="ab" maxlength="30" autocomplete="off" autocapitalize="characters" placeholder="For example NVBS" aria-label="Short form"><p id="abo" class="gap" role="status"></p></details>';
document.addEventListener('input', e => { if (e.target.id !== 'ab') return; const all = e.target.value.trim() ? find(e.target.value) : []; $('#abo').textContent = all.length ? [...new Set(all.map(m => m.means.split(' / ').join(', or ')))].join('; ') : e.target.value.trim().length > 1 ? 'Not in the list. Ask the person who wrote it.' : ''; });
const look = f => noted(f).map(n => `<p class="look">${esc(n.text)}</p>${n.fix && c.status === 'open' ? `<button data-a="fix" data-i="${f.id}" data-k="${esc(n.fix)}">Write “${esc(n.fix)}”</button>` : ''}`).join('');
function row(f) {
  const lock = c.status !== 'open', torn = f.value.includes('[?]'), name = `<b>${esc(f.label) || SECTIONS[f.section]}</b>${f.date ? ` <span class="soft">${esc(f.date)}</span>` : ''}`, b = (a, t, k = '') => `<button class="${k}" data-a="${a}" data-i="${f.id}">${t}</button>`;
  if (!lock && (editing.has(f.id) || (isTodo(f) && torn))) return `<div class="r edit"><div>${name}${torn ? ' <span class="tag">Hard to read</span>' : ''}<textarea rows="1" data-v="${f.id}" aria-label="${esc(f.label)}">${esc(typed.get(f.id) ?? f.value)}</textarea><div class="row">${b('save', 'Save', 'pri')}${b('no', 'Remove')}${editing.has(f.id) ? b('stop', 'Cancel', 'bare') : ''}</div></div></div>`;
  if (f.state === 'no') return `<div class="r no"><div><s>${esc(f.label)} ${esc(f.value)}</s></div>${lock ? '' : b('undo', 'Put back', 'bare')}</div>`;
  if (isTodo(f) && f.second === 'differs' && f.alt) return `<div class="r ask"><div>${name} <span class="tag bad">Two readings differ</span><p>${f.vote ? 'A third reading agreed with the first one below. Check it against the photo.' : 'Which one matches the photo?'}</p><div class="pair">${f.vote === 'second' ? b('alt', esc(f.alt), 'likely') + b('ok', esc(f.value)) : b('ok', esc(f.value), f.vote ? 'likely' : '') + b('alt', esc(f.alt))}</div>${gloss(f)}${look(f)}${b('edit', 'Neither, I’ll type it', 'bare')}</div></div>`;
  const own = isTodo(f) && needs(f), tag = !isTodo(f) ? '' : f.second === 'differs' ? 'Second reading could not find this' : f.second === 'only' ? 'Seen only on second reading' : !f.sure ? 'Hard to read' : f.second === 'none' ? 'Read once only' : '';
  return `<div class="r ${own ? 'ask' : f.state}"><div>${name}${tag ? ` <span class="tag">${tag}</span>` : ''}<br>${esc(f.value)}${gloss(f)}${look(f)}</div>${lock ? '' : `<div class="acts">${own ? b('ok', 'Correct', 'pri') : f.state === 'ok' ? '<span class="done" role="img" aria-label="Checked">✓</span>' : ''}${b('edit', 'Edit', 'bare')}</div>`}</div>`;
}
const mix = () => c.different_patients ? '<div class="note err"><b>These pages may belong to different patients.</b> The initials, age or sex are not the same on every page.<div class="row"><button data-a="same">I checked: same patient</button></div></div>' : '';
function check() {
  const gs = groups(), left = gs.filter(g => g.facts.some(isTodo)), lock = c.status !== 'open';
  if (!lock && !me.reader && !left.length) return typeAll();
  const g = lock ? null : gs.find(g => g.key === step) || left[0];
  if (!g) {
    main.innerHTML = `<h1>${pending() ? 'Reading the next page…' : c.facts.length ? 'Everything is checked' : 'Nothing to check yet'}</h1>${mix()}
    ${Object.entries(SECTIONS).map(([k, t]) => { const fs = c.facts.filter(f => f.section === k); return fs.length ? `<h2>${t}</h2>${fs.map(row).join('')}` : ''; }).join('')}
    ${lock ? '' : '<div class="row"><button data-a="more">Add something missing</button></div>'}${pending() ? '' : `<div class="go"><button class="pri" data-a="go" data-k="${c.facts.length ? 'summary' : 'photos'}">${c.facts.length ? 'Go to summary' : 'Go to photos'}</button></div>`}`;
    return;
  }
  step = g.key;
  const mine = g.facts.filter(f => isTodo(f) && (needs(f) || editing.has(f.id))).length, rest = g.facts.filter(f => isTodo(f) && !needs(f)).length, i = gs.indexOf(g);
  const drugs = g.facts.filter(f => isTodo(f) && !needs(f) && f.section === 'treatment').length;
  main.innerHTML = `<p class="soft" role="status">Page ${g.p.n}. ${left.length} page${left.length === 1 ? '' : 's'} left${pending() ? ', more being read' : ''}</p><progress max="${gs.length}" value="${gs.length - left.length}" aria-label="Pages checked"></progress>${mix()}
  ${g.parts.map(x => `<section><div class="shot">${shot(g.p, x.part)}</div>${x.facts.map(row).join('')}</section>`).join('')}
  <div class="row"><button class="bare" data-a="more">Add something missing</button>${i ? `<button class="bare" data-a="step" data-k="${gs[i - 1].key}">Previous page</button>` : ''}</div>${lookup()}
  <div class="go">${mine ? `<button class="pri" data-a="jump">Show the ${mine > 1 ? `next of ${mine} marked items` : 'marked item'}</button>` : `<button class="pri" data-a="match">${rest ? `${rest === g.facts.length ? 'All' : 'The other'} ${rest} ${rest === 1 ? 'matches' : 'match'} the photo${drugs ? `, with ${drugs} medicine${drugs > 1 ? 's' : ''}` : ''}` : 'Next'}</button>`}</div>`;
}
const setFact = (id, state, value) => act(async () => {
  const f = c.facts.find(f => f.id === id);
  c = await api('PATCH', '/facts/' + id, {ver: f.ver, state, ...(value != null ? {value} : {})});
  typed.delete(id); editing.delete(id); redraw();
});
const match = () => act(async () => {
  const rest = groups().find(g => g.key === step).facts.filter(f => isTodo(f) && !needs(f));
  if (rest.length) c = await api('POST', `/cases/${c.id}/confirm`, {facts: rest.map(f => ({id: f.id, ver: f.ver}))});
  step = null;
  if (!c.facts.some(isTodo) && !pending()) view = 'summary';
  draw(); scrollTo(0, 0);
});

/* ---- typing: one item per line */
function parseLine(section, text) {
  const m = ['stay', 'exam', 'investigations'].includes(section) && (/^([^:=]{1,60}?)\s*[:=]\s*(.+)$/.exec(text) || (section === 'investigations' && (/^([A-Za-z][A-Za-z .()/%-]*?)\s+([<>]?\d.*)$/.exec(text) || /^(\S+)\s+(.+)$/.exec(text))));
  return m ? {label: m[1].trim(), value: m[2].trim()} : {label: '', value: text};
}
async function addLines(section, text, date = '') {
  for (const t of text.split('\n').map(t => t.trim()).filter(Boolean)) c = await api('POST', `/cases/${c.id}/facts`, {section, date, ...parseLine(section, t)});
}
const HINT = {exam: 'BP: 110/80\nCVS: S1 S2 heard', procedures: 'Emergency LSCS under spinal', stay: 'Age: 52\nSex: M\nAdmitted: 03/11/26', allergy: 'NKDA', investigations: 'Hb 11.4\nTLC 16,200', treatment: 'Inj Ceftriaxone 1 g IV BD x 5 days', dcmeds: 'Tab Cefixime 200 mg BD x 5 days'};
function typeAll() {
  main.innerHTML = `<h1>Type the facts</h1><p class="gap">One item per line. Leave out what the case sheet doesn’t say.</p>${c.pages.length ? `<div class="strip">${c.pages.map(p => shot(p)).join('')}</div>` : ''}
  ${Object.entries(SECTIONS).map(([k, t]) => `<h2><label for="t-${k}">${t}</label></h2>${c.facts.filter(f => f.section === k).map(row).join('')}<textarea id="t-${k}" data-t="${k}" rows="${HINT[k]?.split('\n').length || 2}" placeholder="${esc(HINT[k])}"></textarea>`).join('')}
  <div class="go"><button class="pri" data-a="go" data-k="summary">Save and go to summary</button></div>`;
}
async function saveTyped() { for (const t of main.querySelectorAll('[data-t]')) if (t.value.trim()) { await addLines(t.dataset.t, t.value); t.value = ''; } }
const addBox = k => ask(`<h3>Add to the case</h3><label>Section<select id="aS">${Object.entries(SECTIONS).map(([v, t]) => `<option value="${v}" ${v === k ? 'selected' : ''}>${t}</option>`).join('')}</select></label><label>What the sheet says, one item per line<textarea id="aV" rows="3" required></textarea></label><label>Date, if written<input id="aD" maxlength="40"></label><div class="row"><button class="pri">Add</button>${NO}</div>`, async () => { await addLines($('#aS').value, $('#aV').value, $('#aD').value); redraw(); });

/* ---- summary */
const fields = o => Object.entries(o).map(([k, t]) => `<label>${t}<input data-id="${k}" value="${esc(c.identity[k])}" autocomplete="off" maxlength="${k === 'dod' ? 40 : /ipno|uhid|ward|emergency/.test(k) || ((k in CLAIM || k in SCHEME) && !['payer', 'address', 'hosp', 'package'].includes(k)) ? 80 : k === 'dept' ? 120 : 200}">${k !== 'dod' ? '' : c.identity.dod ? '</span></span>' : '</span><button type="button" data-a="today">Today</button></span>'}</label>`).join('').replaceAll('<input data-id="dod"', '<span class="with"><span class="grow"><input data-id="dod"');
const runs = r => r.map(([t, w]) => w === 2 ? `<b><u>${esc(t)}</u></b>` : w ? `<b>${esc(t)}</b>` : esc(t)).join('');
function paper(b) {
  if (b.title) return `<p class="mid"><b><u>${esc(b.title)}</u></b></p>`;
  if (b.gap) return '<br>';
  if (b.line) return `<p>${runs(b.line)}</p>`;
  if (b.table) return `<div class="scroll"><table>${b.table.map(r => `<tr>${r.map(v => `<th>${esc(v)}</th>`).join('')}</tr>`).join('')}</table></div>`;
  const [l, m, r, g] = b.id;
  return `<table>${l.map((v, i) => `<tr><th>${esc(v)}</th>${i ? '' : `<th rowspan="3">${m.map(esc).join('<br>')}</th>`}<th>${esc(r[i])}</th></tr>`).join('')}${g ? `<tr><th colspan="3">${esc(g)}</th></tr>` : ''}</table>`;
}
/* insurance and ABHA: what an insurer's desk would ask for. It never stops a summary from being signed */
function claimCard(edit) {
  const r = claimCheck(c), n = r.missing.length + r.warn.length, s = edit ? suggest(c) : [];
  return `<details id="d-claim"><summary>Insurance and ABHA: ${n ? `${n} to look at` : 'complete'}</summary>
  ${edit ? '<div class="row"><input class="file" id="abq" type="file" accept="image/*"><label class="btn pri" for="abq">Photograph the ABHA card</label></div><p class="soft">Fills in the patient’s details from the QR code on the card. It is read on this device, and the photo isn’t kept.</p>' : ''}
  ${r.warn.length ? `<div class="note"><h3>Could hold up the claim</h3><ul>${r.warn.map(w => `<li>${esc(w)}</li>`).join('')}</ul></div>` : ''}
  ${s.length ? `<h3 class="gap">ICD-10 codes for this diagnosis</h3><p class="soft">Suggested from the words of the diagnosis. Tap one only if it is right.</p><div class="chips">${s.map(x => `<button data-a="icd" data-k="${x.code}">${x.code} ${esc(x.name)}${x.general ? ' (general code)' : ''}</button>`).join('')}</div>` : ''}
  ${r.missing.length ? `<h3 class="gap">Missing from the ${scheme(c) ? 'Ayushman Bharat format' : 'insurers’ standard list'}</h3><ul>${r.missing.map(x => `<li><b>${esc(x.label)}:</b> ${esc(x.fix)}</li>`).join('')}</ul>` : '<p class="gap">Everything on the list is there.</p>'}
  ${edit ? `<div class="form two">${fields({...CLAIM, ...(scheme(c) ? SCHEME : {})})}</div><p class="soft gap">What you fill in is printed on the summary, apart from the facility ID. Leave out what doesn’t apply.</p>${scheme(c) ? '' : '<div class="row"><button data-a="pmjay">This is an Ayushman Bharat patient</button></div>'}` : ''}
  ${c.approval ? '<div class="row"><button data-a="abdm">Save ABDM record</button></div><p class="soft">The signed summary in the national health record format, for your hospital’s ABDM-connected software. Saving it doesn’t send it anywhere.</p>' : ''}</details>`;
}
async function abhaCard(file) {
  await import('./jsqr.js');
  let b; try { b = await createImageBitmap(file, {imageOrientation: 'from-image'}); } catch { throw Error('That file could not be opened. Use a JPEG or PNG photo.'); }
  const cv = document.createElement('canvas'), x = cv.getContext('2d', {willReadFrequently: true}); let card = null, other = false;
  for (const [side, crop] of [[1400, 1], [900, 1], [2000, 1], [1200, .6], [600, 1]]) {
    const k = Math.min(1, side / (Math.max(b.width, b.height) * crop)), w = b.width * crop, h = b.height * crop; cv.width = Math.round(w * k); cv.height = Math.round(h * k);
    x.drawImage(b, (b.width - w) / 2, (b.height - h) / 2, w, h, 0, 0, cv.width, cv.height);
    const q = self.jsQR(x.getImageData(0, 0, cv.width, cv.height).data, cv.width, cv.height); if (q) { card = abhaFrom(q.data); if (card) break; other = true; }
  }
  b.close(); if (!card) throw Error(other ? 'That QR code isn’t from an ABHA card.' : 'No QR code was found. Hold the phone closer, keep the card flat and try again.');
  const id = {...c.identity, abha_name: card.name, abha_sex: card.sex}; for (const k of ['abha', 'abha_addr']) id[k] = card[k]; for (const k of ['name', 'mobile', 'dob']) id[k] ||= card[k];
  c = await api('PATCH', '/cases/' + c.id, {identity: id});
  const has = re => c.facts.some(f => f.section === 'stay' && f.state !== 'no' && re.test(f.label)), d = card.dob.split('/').map(Number), now = new Date();
  if (card.sex && !has(/^(sex|gender)/i)) c = await api('POST', `/cases/${c.id}/facts`, {section: 'stay', label: 'Sex', value: card.sex, date: ''});
  if (card.dob && !has(/^age/i)) { const y = now.getFullYear() - d[2] - (now.getMonth() + 1 < d[1] || (now.getMonth() + 1 === d[1] && now.getDate() < d[0])); if (y > 0) c = await api('POST', `/cases/${c.id}/facts`, {section: 'stay', label: 'Age', value: `${y} years`, date: ''}); }
  redraw(); say('Filled in from the ABHA card. Check that it is this patient’s card.'); $('#msg').className = 'good';
}
const routine = u => ['advice', 'followup'].includes(u.section);
/* medicines given by mouth or on the skin in the ward, without their ward dates and durations */
const wardMeds = () => [...new Set(c.facts.filter(f => f.section === 'treatment' && f.state === 'ok').map(f => (/^(tab|cap|syp|syr|susp|oint|cream|gel|drops|t\.|c\.)/i.test(f.value) ? f.value : `${f.label} ${f.value}`).trim()).filter(v => /\b(tab|tablet|cap|capsule|syp|syr|syrup|susp|oint|ointment|cream|gel|drops|sachet|po|p\/o)\b/i.test(v) && !/\b(inj|iv|im|infusion|stat)\b/i.test(v)).map(v => v.replace(/\s*(?:x|for|×)\s*\d+\s*(?:days?|d|weeks?|wks?|\/7)\b\.?/i, '').trim()))];
function summary() {
  const edit = c.status === 'open', s = c.summary, a = c.accuracy, right = a.checked - a.corrected - a.removed, left = c.facts.filter(isTodo).length, kept = [...main.querySelectorAll('details[open]')].map(d => d.id);
  const other = c.blockers.filter(b => !b.includes(': not found.') && !b.includes('not checked yet') && !b.startsWith('No case sheet')), stop = c.blockers.length > 0;
  main.innerHTML = `${c.approval ? `<div class="yay"><svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="31" fill="#8ff0c5"/><path d="M18 33l10 10 19-21" fill="none" stroke="#15163a" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg><div><h1>All done</h1><p>${me.device ? 'Signed off' : 'Approved'} by ${esc(c.approval.name)} on ${esc(c.approval.at)}</p></div></div>` : c.status === 'submitted' ? `<p class="note">${c.can_approve ? 'Waiting for your approval. Compare it with the case sheet first.' : 'Sent to ' + esc(c.consultants.find(u => u.id === c.consultant)?.name || 'the consultant') + ' for approval.'}</p>` : ''}
  ${c.note ? `<div class="note"><b>To change:</b> ${esc(c.note)}</div>` : ''}
  ${edit && (left || !c.facts.length) ? `<div class="note err">${left ? `${left} fact${left > 1 ? 's' : ''} still to check.` : 'No facts yet.'}<div class="row"><button data-a="go" data-k="${left || !me.reader ? 'check' : 'photos'}">${left ? 'Continue checking' : me.reader ? 'Add photos' : 'Type the facts'}</button></div></div>` : ''}
  ${edit && other.length ? `<div class="note err"><ul>${other.map(b => `<li>${esc(b)}</li>`).join('')}</ul><div class="row">${c.pages.some(p => p.status !== 'done') && me.reader ? '<button data-a="go" data-k="photos">Go to photos</button>' : '<button data-a="go" data-k="check">Open the facts</button>'}</div></div>` : ''}
  ${edit && c.facts.length && !left && c.missing.length ? `<div class="note"><b>Not found in the case sheet</b><div class="row">${c.missing.map(k => `<button data-a="more" data-k="${k}">Add ${SECTIONS[k].toLowerCase()}</button>`).join('')}${c.missing.includes('dcmeds') && wardMeds().length ? '<button data-a="home2">Pick from the ward medicines</button>' : ''}</div><div class="row"><button class="pri" data-a="none">None of these are in the sheet</button></div></div>` : ''}
  ${edit && !left ? (q => q.length ? `<div class="note"><h3>Abnormal, and not mentioned</h3><ul>${q.slice(0, 10).map(x => `<li><b>${esc(x.label)}:</b> ${esc(x.value)} (${x.side})</li>`).join('')}</ul><p class="soft gap">These latest results are outside the usual adult range, and the diagnosis and course don’t mention them. Your laboratory’s range may differ.</p></div>` : '')(unmentioned(c)) : ''}
  ${notes.length ? `<div class="note"><h3>Worth a second look</h3><ul>${notes.map(n => { const f = c.facts.find(f => f.id === n.ids[0]); return `<li>${f ? `<b>${esc(f.label || f.value)}:</b> ` : ''}${esc(n.text)}</li>`; }).join('')}</ul><p class="soft gap">Automatic checks. They can be wrong, and they don’t catch everything.</p>${edit ? '<div class="row"><button data-a="go" data-k="check">Open the facts</button></div>' : ''}</div>` : ''}
  ${edit && !left && c.usual?.length ? `<div class="note plain"><h3>Your usual lines</h3><p class="soft">Tap one only if it applies to this patient.</p><div class="chips">${c.usual.map((u, i) => `<button data-a="usual" data-i="${i}">${esc(u.value)}</button>`).join('')}</div>${c.usual.filter(routine).length > 1 ? `<div class="row"><button data-a="usuals">Add all ${c.usual.filter(routine).length} advice and follow-up lines</button></div>` : ''}</div>` : ''}
  ${edit ? `<div class="form two">${fields(PATIENT)}</div><details id="d-team" ${c.identity.dept ? '' : 'open'}><summary>Department and doctors${c.identity.dept ? ': ' + esc(c.identity.dept) : ''}</summary>${me.units?.length ? `<div class="chips">${me.units.map((u, i) => `<button data-a="unit" data-i="${i}">${esc(u.title)}</button>`).join('')}</div>` : ''}<p class="soft gap">Filled in again for you on the next case.${me.device ? ' Save your units in Settings to switch with one tap.' : ''}</p><div class="form two">${fields(TEAM)}</div></details>` : ''}
  ${c.facts.length ? claimCard(edit) : ''}
  <div class="paper">${s.blocks.map(paper).join('')}</div>
  ${edit ? `<details id="d-course"><summary>Write the hospital course as a paragraph</summary><p class="soft">Left empty, the summary lists the course notes by date.</p><textarea id="course" class="gap" rows="6" maxlength="6000" aria-label="Hospital course">${esc(c.course)}</textarea>${me.reader ? '<div class="row"><button data-a="write">Write it from confirmed facts</button></div>' : ''}</details>` : ''}
  ${me.device ? `<details id="d-steps"><summary>Discharge steps${c.steps[0] ? `: ${took(c.steps)}` : ''}</summary><p class="soft">Tap each step as it happens. Tap the last one again to undo it.</p>${STEPS.map((t, i) => `<div class="r"><div>${t}${c.steps[i] ? `<br><span class="soft">${new Date(c.steps[i]).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'})}</span>` : ''}</div><button data-a="stage" data-i="${i}" class="${c.steps[i] ? 'bare' : ''}" ${!i || c.steps[0] ? '' : 'disabled'}>${c.steps[i] ? 'Done' : 'Mark'}</button></div>`).join('')}</details>` : ''}
  <details id="d-more"><summary>More</summary>${a.checked ? `<p><b>Reading accuracy:</b> ${right} of ${a.checked} checked facts were right first time (${Math.round(100 * right / a.checked)}%). ${a.corrected} corrected, ${a.removed} removed, ${a.added} added.${a.corrected ? ` The app had flagged ${a.corrected_flagged} of the ${a.corrected} corrected.` : ''}</p>` : ''}<div class="row">${edit && !stop ? '<button data-a="word">Download draft</button>' : ''}${edit && c.owner ? '<button data-a="del">Delete this case</button>' : ''}</div></details>
  ${edit && !me.device ? `<div class="form"><label>Consultant<select id="who"><option value="">Choose</option>${c.consultants.map(u => `<option value="${u.id}" ${u.id === c.consultant || c.consultants.length === 1 ? 'selected' : ''}>${esc(u.name)}</option>`).join('')}</select></label></div>` : ''}
  <div class="go">${edit ? (me.device ? `<button class="pri" data-a="approve" ${stop ? 'disabled' : ''}>Sign off and download Word</button>` : `<button class="pri" data-a="submit" ${stop ? 'disabled' : ''}>Send for approval</button>`) : `${c.can_approve ? '<button class="pri" data-a="approve">Approve</button>' : `<button class="pri" data-a="word">Download ${c.approval ? 'Word file' : 'draft'}</button>`}<button data-a="reopen">${c.can_approve ? 'Send back' : 'Reopen to edit'}</button>`}</div>`;
  for (const k of kept) if ($('#' + k)) $('#' + k).open = true;
  main.querySelectorAll('[data-id]').forEach(i => i.onchange = () => save({identity: {...c.identity, ...Object.fromEntries([...main.querySelectorAll('[data-id]')].map(x => [x.dataset.id, x.value]))}}));
  if ($('#abq')) $('#abq').onchange = e => { const f = e.target.files[0]; e.target.value = ''; if (f) act(async () => { await saving; await abhaCard(f); }); };
  if ($('#course')) $('#course').onchange = e => save({course: e.target.value});
}
/* saves in order, without redrawing under the person's cursor */
let saving = Promise.resolve();
const save = body => saving = saving.then(async () => { try { say(''); c = await api('PATCH', '/cases/' + c.id, body); stale = true; catchUp(); } catch (e) { say(e.message); } });
const ask = (html, fn) => { dlg.innerHTML = `<form id="q">${html}</form>`; $('#q').onsubmit = e => { e.preventDefault(); if (e.submitter?.value === 'no') return dlg.close(); act(async () => { try { await fn(); } finally { if (dlg.open) dlg.close(); } }); }; dlg.showModal(); };
async function getWord() {
  const u = URL.createObjectURL(await api('GET', `/cases/${c.id}/word`)), a = document.createElement('a');
  a.href = u; a.download = (c.approval ? '' : 'DRAFT ') + 'Discharge summary.docx'; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000);
}

async function saveFile(blob, name) { const u = URL.createObjectURL(blob), a = document.createElement('a'); a.href = u; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000); }
/* ---- buttons */
const NO = '<button value="no" formnovalidate>Cancel</button>';
const DO = {
  install: async () => { const p = installer; installer = null; if (p) { p.prompt(); await p.userChoice; } $('#inst').innerHTML = installBox(); },
  home: () => running.then(() => act(async () => { await saving; await saveTyped(); await home(); })),   /* waits its turn, so a tap on Back is never lost */
  out: () => running.then(() => act(async () => { await saving; await saveTyped(); await api('POST', '/logout'); reset(); await signIn(); })),
  case: d => running.then(() => act(() => openCase(d.i))),
  go: d => running.then(() => act(async () => { await saving; await saveTyped(); view = d.k; step = null; editing.clear(); draw(); scrollTo(0, 0); })),
  read: (d, b) => act(async () => { await api('POST', `/cases/${c.id}/read`); await refresh(); }, b),
  drop: d => ask(`<h3>Remove this page?</h3><p>Its photo and every fact read from it will be deleted.</p><div class="row"><button class="pri">Remove</button>${NO}</div>`, async () => { await api('DELETE', '/pages/' + d.i); await refresh(); }),
  ok: d => setFact(d.i, 'ok'), fix: d => setFact(d.i, 'ok', d.k), alt: d => setFact(d.i, 'ok', c.facts.find(f => f.id === d.i).alt), no: d => setFact(d.i, 'no'), undo: d => setFact(d.i, 'todo'),
  save: d => setFact(d.i, 'ok', $(`[data-v="${d.i}"]`).value), edit: d => { editing.add(d.i); redraw(); $(`[data-v="${d.i}"]`).focus(); }, stop: d => { typed.delete(d.i); editing.delete(d.i); redraw(); },
  unit: d => saving.then(() => act(async () => { const u = me.units[d.i]; c = await api('PATCH', '/cases/' + c.id, {identity: {...c.identity, ...Object.fromEntries(Object.keys(TEAM).map(k => [k, u[k] || '']))}}); redraw(); })),
  usuals: () => act(async () => { for (const u of c.usual.filter(routine)) c = await api('POST', `/cases/${c.id}/facts`, {section: u.section, label: '', value: u.value, date: ''}); redraw(); }),
  home2: () => ask(`<h3>Which go home with the patient?</h3><p class="soft">From the confirmed ward medicines. Tick only what the doctor is continuing. How long to take each is left out, so add it.</p>${wardMeds().map((v, i) => `<div class="pickmed"><input type="checkbox" id="m${i}" aria-label="Continue ${esc(v)}"><input value="${esc(v)}" maxlength="500" aria-label="Medicine as it will be printed"></div>`).join('')}<div class="row"><button class="pri">Add the ticked ones</button>${NO}</div>`, async () => { for (const r of dlg.querySelectorAll('.pickmed')) if (r.children[0].checked && r.children[1].value.trim()) c = await api('POST', `/cases/${c.id}/facts`, {section: 'dcmeds', label: '', value: r.children[1].value.trim(), date: ''}); redraw(); }),
  usual: d => act(async () => { const u = c.usual[d.i]; c = await api('POST', `/cases/${c.id}/facts`, {section: u.section, label: '', value: u.value, date: ''}); redraw(); }),
  icd: d => act(async () => { await saving; c = await api('PATCH', '/cases/' + c.id, {identity: {...c.identity, icd: [...codes(c.identity.icd), d.k].join(', ')}}); redraw(); }),
  pmjay: () => act(async () => { await saving; c = await api('PATCH', '/cases/' + c.id, {identity: {...c.identity, payer: 'Ayushman Bharat (PM-JAY)'}}); redraw(); }),
  abdm: () => act(async () => {
    const {record} = await import('./fhir.js'), u = URL.createObjectURL(new Blob([JSON.stringify(record(c, me), null, 1)], {type: 'application/fhir+json'})), a = document.createElement('a');
    a.href = u; a.download = 'ABDM discharge record.json'; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000);
  }),
  today: () => { const d = new Date(), i = $('[data-id=dod]'), t = $('[data-id=dodtime]'); if (t && !t.value) t.value = [d.getHours(), d.getMinutes()].map(n => String(n).padStart(2, '0')).join(':'); i.value = [d.getDate(), d.getMonth() + 1, d.getFullYear() % 100].map(n => String(n).padStart(2, '0')).join('/'); i.onchange(); },
  stage: d => act(async () => { c = await api('POST', `/cases/${c.id}/step`, {step: +d.i}); redraw(); }),
  jump: () => { const r = main.querySelector('.r.ask, .r.edit'), s = r?.closest('section')?.querySelector('.shot'); if (r) scrollTo({top: r.getBoundingClientRect().top + scrollY - (s ? s.offsetHeight : 0) - 12, behavior: 'smooth'}); },
  match, step: d => { step = d.k; editing.clear(); draw(); scrollTo(0, 0); }, more: d => addBox(d.k),
  same: () => act(async () => { c = await api('PATCH', '/cases/' + c.id, {same_patient: true}); draw(); }),
  none: () => act(async () => { c = await api('PATCH', '/cases/' + c.id, {none: [...c.none, ...c.missing]}); redraw(); }),
  write: (d, b) => act(async () => { b.textContent = 'Writing…'; try { const r = await api('POST', `/cases/${c.id}/course`); ask(`<h3>Check this paragraph</h3><p class="soft">The app checks its numbers, not its wording.</p>${r.stray.length ? `<p class="note err">Not in the confirmed facts: ${esc(r.stray.join(', '))}. Correct these.</p>` : ''}<textarea id="ct" rows="10" aria-label="Paragraph">${esc(r.text)}</textarea><div class="row"><button class="pri">I read it, use it</button>${NO}</div>`, async () => { c = await api('PATCH', '/cases/' + c.id, {course: $('#ct').value}); draw(); }); } finally { b.textContent = 'Write it from confirmed facts'; } }, b),
  submit: () => act(async () => { await saving; if (!$('#who').value) throw Error('Choose a consultant.'); c = await api('POST', `/cases/${c.id}/submit`, {rev: c.rev, consultant: $('#who').value}); draw(); scrollTo(0, 0); }),
  approve: () => saving.then(() => {
    const rev = c.rev;
    if (!c.identity.name) { say('Type the patient’s name first.'); $('[data-id=name]')?.focus(); return; }
    ask(`<h3>${me.device ? 'Sign off as ' + esc(me.name) + '?' : 'Approve this summary?'}</h3><p class="gap">I have compared it with the case sheet and take responsibility for it.</p>${me.device ? '' : '<label>Your password<input id="ap" type="password" autocomplete="current-password" required></label>'}<div class="row"><button class="pri">${me.device ? 'Sign off' : 'Approve'}</button>${NO}</div>`, async () => { c = await api('POST', `/cases/${c.id}/approve`, {rev, ...(me.device ? {} : {password: $('#ap').value})}); draw(); scrollTo(0, 0); if (me.device) await getWord(); });
  }),
  reopen: () => ask(`<h3>${c.can_approve ? 'Send back' : 'Reopen this case?'}</h3>${c.approval ? `<p>This cancels the ${me.device ? 'sign-off' : 'approval'}.</p>` : ''}<label>What needs changing<textarea id="why" maxlength="1000"></textarea></label><div class="row"><button class="pri">${c.can_approve ? 'Send back' : 'Reopen'}</button>${NO}</div>`, async () => { c = await api('POST', `/cases/${c.id}/reopen`, {note: $('#why').value}); draw(); scrollTo(0, 0); }),
  word: (d, b) => act(async () => { await saving; await getWord(); }, b),
  del: () => ask(`<h3>Delete this case?</h3><p>The photos, facts and summary will be deleted. This cannot be undone.</p><div class="row"><button class="pri">Delete</button>${NO}</div>`, async () => { await api('DELETE', '/cases/' + c.id); await home(); }),
  settings: () => running.then(() => { clearTimeout(timer); c = null; settings(); }),
  editunit: d => unitForm(me.units.find(u => u.id === d.i) || {}),
  dropunit: d => ask(`<h3>Remove this unit?</h3><p>Cases already made keep their details.</p><div class="row"><button class="pri">Remove</button>${NO}</div>`, async () => { me = await api('DELETE', '/units', {id: d.i}); settings(); }),
  biologin: () => act(async () => { me = await api('POST', '/bio-login'); await home(); }),
  bio: () => ask(`<h3>Turn on fingerprint or face unlock</h3><label>Your password<input id="bp" type="password" autocomplete="current-password" required></label><div class="row"><button class="pri">Continue</button>${NO}</div>`, async () => { me = await api('POST', '/bio', {password: $('#bp').value}); settings(); say('Fingerprint or face unlock is on.'); $('#msg').className = 'good'; }),
  nobio: () => act(async () => { me = await api('DELETE', '/bio'); settings(); }),
  nokey: () => act(async () => { me = await api('POST', '/me', {api: ''}); settings(); }),
  nopass: () => ask(`<h3>Turn the password off?</h3><p>Anyone who can open this phone will be able to open your cases.</p><label>Current password<input id="op" type="password" autocomplete="current-password" required></label><div class="row"><button class="pri">Turn it off</button>${NO}</div>`, async () => { me = await api('POST', '/password', {current: $('#op').value, off: true}); settings(); say('The password is off.'); $('#msg').className = 'good'; }),
  backup: () => me.open ? ask(`<h3>Choose a password for this backup</h3><p>You need it to restore the file.</p><label>At least 12 characters<input id="kp" type="password" autocomplete="new-password" minlength="12" required></label><div class="row"><button class="pri">Save backup</button>${NO}</div>`, () => DO.savebackup($('#kp').value)) : act(() => DO.savebackup()),
  savebackup: async password => { const d = new Date(); await saveFile(await api('POST', '/backup', {password}), `Lumina backup ${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}.json`); },
  forgot: () => ask(`<h3>Erase everything?</h3><p>A forgotten password cannot be recovered. Every case, photo and setting here will be deleted for good.</p><label>Type ERASE to confirm<input id="er" autocomplete="off" autocapitalize="characters" pattern="ERASE" required></label><div class="row"><button class="pri">Erase</button>${NO}</div>`, async () => { await api('POST', '/wipe'); reset(); await signIn(); }),
};
document.addEventListener('click', e => { const b = e.target.closest('[data-a]'); if (b) DO[b.dataset.a](b.dataset, b); });
main.addEventListener('input', e => { if (e.target.dataset.v) typed.set(e.target.dataset.v, e.target.value); });
addEventListener('beforeunload', e => { if (adding) e.preventDefault(); });
/* the summary redraws once the person leaves a field */
let stale = false, pressing = false;
addEventListener('pointerdown', () => { pressing = true; }, true);
for (const k of ['pointerup', 'pointercancel']) addEventListener(k, () => setTimeout(() => { pressing = false; catchUp(); }, 50), true);   // after the click has landed
function catchUp() {
  if (!stale || pressing || busy || dlg.open || !c || view !== 'summary' || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) return;
  stale = false;
  const who = $('#who')?.value, y = scrollY; draw(); if (who && $('#who')) $('#who').value = who; scrollTo(0, y);
}
main.addEventListener('focusout', () => setTimeout(() => saving.then(catchUp), 50));

/* locks itself after 30 minutes without use */
setInterval(() => { if (me) call('GET', '/me', {quiet: true}).catch(() => { reset(); signIn(); }); }, 30000);
(async () => {
  navigator.serviceWorker?.register('./sw.js').catch(() => {});
  try { await signIn(); } catch (e) { main.innerHTML = '<h1>Lumina Clinical</h1>'; say(e.message); }
})();
