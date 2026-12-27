import {call, picture} from './local.js';
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const main = $('#main'), dlg = $('#dlg');
const SECTIONS = {stay: 'Admission details', allergy: 'Allergies', diagnosis: 'Diagnosis', complaints: 'Presenting complaints and history', past: 'Past, personal and family history', exam: 'Examination', investigations: 'Investigations', procedures: 'Procedures and operations', treatment: 'Treatment given', course: 'Course in hospital', condition: 'Condition at discharge', dcmeds: 'Discharge medicines', advice: 'Discharge advice', followup: 'Follow-up'};
const IDENTITY = {name: 'Patient name', ipno: 'IP number', dept: 'Department', consultant: 'Consultant'};
let me = null, c = null, view = 'photos', timer = 0, busy = false, onlyLeft = false, addTo = 'stay';
let waiting = [];                 // photos on this phone, not uploaded yet; kept in memory only
const open = new Map(), typed = new Map();

const say = t => { const m = $('#msg'); m.className = ''; m.textContent = t || ''; m.hidden = !t; if (t) m.scrollIntoView({block: 'nearest'}); };

async function api(method, path, body) {
  try { return await call(method, path, body); } catch (e) {
    if (e.status === 401 && me) { reset(); signIn(); }
    if (!e.status && !e.ai) e = Error(e.name === 'Error' ? e.message : 'Something went wrong on this device. Reload and try again.');
    throw e;
  }
}
/* photos are decrypted one at a time, as they appear */
new MutationObserver(() => { for (const i of document.querySelectorAll('img[data-pic]')) { const p = i.dataset.pic; delete i.dataset.pic; picture(p, +i.dataset.part || 0).then(u => { if (u) i.src = u; }).catch(() => {}); } }).observe(document.body, {childList: true, subtree: true});
/* runs one action at a time and shows any error */
let running = Promise.resolve();
function act(fn, button) { return busy ? undefined : running = doAct(fn, button); }
async function doAct(fn, button) {
  busy = true; say(''); if (button) button.disabled = true;
  try { return await fn(); } catch (e) { say(e.message); if (e.status === 409 && c) await refresh().catch(() => {}); } finally { busy = false; if (button?.isConnected) button.disabled = false; }
}
function reset() { me = c = null; clearTimeout(timer); waiting.forEach(w => URL.revokeObjectURL(w.url)); waiting = []; open.clear(); typed.clear(); if (dlg.open) dlg.close(); dlg.innerHTML = $('#top').innerHTML = main.innerHTML = ''; }

/* ---- install on the home screen */
let installer = null;
const installed = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone;
const isApple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const installBox = () => installed() ? '' : installer ? '<div class="row"><button data-a="install">Install app</button></div>' : isApple ? '<p class="soft gap">To install: open this page in Safari, tap Share, then Add to Home Screen.</p>' : '';
addEventListener('beforeinstallprompt', e => { e.preventDefault(); installer = e; const b = $('#inst'); if (b) b.innerHTML = installBox(); });
addEventListener('appinstalled', () => { installer = null; const b = $('#inst'); if (b) b.innerHTML = ''; });

/* ---- opening the app */
async function signIn() {
  const {account} = await call('GET', '/state');
  main.innerHTML = account ? `<h1>Lumina Clinical</h1><p class="gap">Enter your password to open the cases on this device.</p>
  <form id="f"><input class="file" autocomplete="username" value="lumina" tabindex="-1" aria-hidden="true"><label>Password<input id="p" type="password" autocomplete="current-password" required></label><button class="pri">Open</button></form><div id="inst">${installBox()}</div><p class="gap"><button class="bare" data-a="forgot">Forgot your password?</button></p>`
  : `<h1>Lumina Clinical</h1><p class="gap">Turn case sheet photos into a checked discharge summary. Everything is kept on this device only, locked with your password.</p>
  <form id="f"><label>Your name, as it should appear on summaries<input id="sn" autocomplete="name" maxlength="200" required></label><label>Hospital<input id="sh" maxlength="200" required></label><input class="file" autocomplete="username" value="lumina" tabindex="-1" aria-hidden="true"><label>New password, at least 12 characters<input id="sp" type="password" autocomplete="new-password" minlength="12" required></label><p class="note">Nobody can reset this password. If you forget it, the cases on this device are lost. Cases you haven’t touched for 30 days are deleted.</p><button class="pri">Create account</button></form><div id="inst">${installBox()}</div>
  <h2>Moving from another device?</h2><form id="r"><label>Backup file<input id="rf" type="file" accept=".json,application/json" required></label><label>Its password<input id="rp" type="password" autocomplete="off" required></label><button>Restore backup</button></form>`;
  $('#f').onsubmit = e => { e.preventDefault(); act(async () => { me = account ? await api('POST', '/login', {password: $('#p').value}) : await api('POST', '/create', {name: $('#sn').value, hospital: $('#sh').value, password: $('#sp').value}); await home(); }, $('#f button')); };
  if ($('#r')) $('#r').onsubmit = e => { e.preventDefault(); act(async () => { me = await api('POST', '/restore', {file: $('#rf').files[0], password: $('#rp').value}); await home(); }, $('#r button')); };
}
function settings() {
  header('Settings', true);
  main.innerHTML = `<h1>Settings</h1>
  <h2>AI reading</h2><p>${me.free ? 'Connected to Google Gemini, free plan. <b>Practice sheets only.</b> Google may use what you send, and its staff may read it.' : me.reader ? 'Connected. Photos go straight from this device to Anthropic, using your key.' : 'Not connected. You can type the facts yourself, or add your own API key to have photos read.'}</p>
  <form id="kf"><label>API key<input id="kk" type="password" autocomplete="off" placeholder="${me.reader ? 'Saved' : 'AIza… or sk-ant-…'}" required></label><p class="soft">Google Gemini: free key from aistudio.google.com, for practice sheets only. Anthropic: paid, so set a monthly spending limit first. The key is tested, then stored encrypted on this device.</p><div class="row"><button class="pri">Save key</button>${me.reader ? '<button type="button" data-a="nokey">Remove key</button>' : ''}</div></form>
  <h2>Your details</h2><form id="df"><label>Your name<input id="dn" maxlength="200" value="${esc(me.name)}" required></label><label>Hospital<input id="dh" maxlength="200" value="${esc(me.hospital)}" required></label><label>Reference of the hospital’s written approval<input id="da" maxlength="200" value="${esc(me.approval)}"></label><p class="soft">Until this is filled in, every screen and Word file says “Not cleared for patient use”.</p><button>Save details</button></form>
  <h2>Backup</h2><p>Cases exist only on this device. A backup is encrypted and opens only with your password.</p><div class="row"><button data-a="backup">Save a backup file</button></div>
  <h2>Change password</h2><form id="pf"><label>Current password<input id="p" type="password" autocomplete="current-password" required></label><label>New password<input id="n" type="password" autocomplete="new-password" minlength="12" required></label><button>Change password</button></form>
  <h2>Erase</h2><div class="row"><button data-a="forgot">Erase everything on this device</button></div>`;
  const on = (f, fn) => { $(f).onsubmit = e => { e.preventDefault(); act(async () => { me = await fn(); settings(); say(f === '#kf' ? 'The key works and is saved.' : 'Saved.'); $('#msg').className = 'good'; }, $(f + ' button')); }; };
  on('#kf', () => api('POST', '/me', {api: $('#kk').value}));
  on('#df', () => api('POST', '/me', {name: $('#dn').value, hospital: $('#dh').value, approval: $('#da').value}));
  on('#pf', () => api('POST', '/password', {current: $('#p').value, new: $('#n').value}));
}
function header(title, back) {
  $('#top').innerHTML = `<div><div class="bar">${back ? '<button class="bare" data-a="home">Back</button>' : ''}<b>${esc(title)}</b>${back ? '<span></span>' : '<span><button class="bare" data-a="settings">Settings</button><button class="bare" data-a="out">Lock</button></span>'}</div>
  ${me.free ? '<p class="trial">Free AI reader: practice sheets only. Never photograph a real patient’s sheet with it.</p>' : me.cleared ? '' : '<p class="trial">Not cleared for patient use yet. The hospital’s written approval has not been recorded.</p>'}
  ${back && c ? `<nav aria-label="Steps">${[['photos', 'Photos'], ['check', 'Check'], ['summary', 'Summary']].map(([k, t]) => `<button data-a="go" data-k="${k}" aria-current="${view === k}">${t}</button>`).join('')}</nav>` : ''}</div>`;
}

/* ---- case list */
async function home() {
  clearTimeout(timer); c = null; view = 'photos'; open.clear(); typed.clear();
  waiting.forEach(w => URL.revokeObjectURL(w.url)); waiting = [];
  header(me.hospital);
  const list = await api('GET', '/cases');
  const st = x => x.status === 'approved' ? 'Signed off' : x.status === 'submitted' ? (x.yours ? '<span class="tag">Needs your approval</span>' : 'Sent for approval') : x.left ? `${x.left} to check` : x.facts ? 'All checked' : 'New';
  main.innerHTML = `<h1>Cases</h1><div class="row"><button class="pri" data-a="new">New case</button></div>
  ${list.length ? `<ul class="cases">${list.map(x => `<li><button data-a="case" data-i="${x.id}"><span><b>${esc(x.name) || 'No name yet'}</b>${x.ipno ? `<br><span class="soft">IP ${esc(x.ipno)}</span>` : ''}</span><span>${st(x)}</span></button></li>`).join('')}</ul>` : '<p class="gap">No cases yet. Start one and photograph the case sheet.</p>'}`;
}
async function openCase(id) { c = await api('GET', '/cases/' + id); view = c.can_approve || c.status !== 'open' ? 'summary' : c.facts.length ? 'check' : 'photos'; draw(); scrollTo(0, 0); }
async function refresh() { if (c) { c = await api('GET', '/cases/' + c.id); draw(); } }
function draw() {
  if (!c) return;
  header(c.identity.name || 'New case', true);
  ({photos, check, summary})[view]();
  clearTimeout(timer);
  if (c.pages.some(p => p.status === 'queued' || p.status === 'reading')) timer = setTimeout(poll, 3000);
}
async function poll() {
  const id = c?.id;
  if (!id) return;
  try {
    const next = await api('GET', '/cases/' + id, {quiet: true});
    if (c?.id !== id) return;
    const typing = /^(TEXTAREA|INPUT|SELECT)$/.test(document.activeElement?.tagName) || dlg.open || busy;
    if (typing) timer = setTimeout(poll, 3000);
    else { const was = c.pages.some(p => p.status !== 'done'); c = next; if (view === 'photos' && was && c.pages.every(p => p.status === 'done') && !waiting.length) view = 'check'; draw(); }
  } catch { if (me && c?.id === id) timer = setTimeout(poll, 8000); }
}

/* ---- photos */
const STATE = {new: 'Saved, not read yet', queued: 'Waiting. Keep the app open', reading: 'Being read. Keep the app open', done: 'Read twice'};
function photos() {
  const lock = c.status !== 'open', unread = c.pages.filter(p => p.status === 'new' || p.status === 'failed').length, n = waiting.length + unread;
  main.innerHTML = `<h1>Case sheet photos</h1>${lock ? '<p class="gap">This case is locked. Reopen it from Summary to add pages.</p>' : `
  <p class="gap">Photograph each page flat, in good light. Black out the name and numbers before you save.</p>
  <div class="row"><input class="file" id="cam" type="file" accept="image/jpeg,image/png,image/webp" capture="environment"><label class="btn ${n ? '' : 'pri'}" for="cam">Take a photo</label><input class="file" id="gal" type="file" accept="image/jpeg,image/png,image/webp" multiple><label class="btn" for="gal">Choose photos</label></div>
  ${me.reader ? '' : `<p class="note">AI reading is off. Save the photos, then type the facts yourself in Check. To turn it on, add an API key in Settings.</p>`}
  ${(me.reader ? n : waiting.length) ? `<div class="row"><button class="pri" data-a="read">${me.reader ? 'Read' : 'Save'} ${me.reader ? n : waiting.length} page${(me.reader ? n : waiting.length) > 1 ? 's' : ''}</button></div>` : ''}`}
  <p id="prog" class="soft gap" role="status"></p>
  <div class="pages">${waiting.map((w, i) => `<div><img src="${w.url}" alt="Photo ${i + 1}, not saved"><p>Not saved yet</p><button data-a="hide" data-i="${i}">Hide details</button><button data-a="unwait" data-i="${i}">Remove</button></div>`).join('')}
  ${c.pages.map(p => `<div><img data-pic="${p.id}" alt="Page ${p.n}"><p>Page ${p.n}. ${esc(p.status === 'failed' ? p.error : p.status === 'new' && !me.reader ? 'Saved' : STATE[p.status])} ${p.small ? '<span class="tag">Low resolution</span>' : ''}</p>${lock || p.status === 'reading' ? '' : `<button data-a="drop" data-i="${p.id}">Remove</button>`}</div>`).join('')}</div>`;
  for (const id of ['#cam', '#gal']) if ($(id)) $(id).onchange = e => act(() => pick([...e.target.files]));
}
async function bitmap(b) {
  try { return await createImageBitmap(b, {imageOrientation: 'from-image'}); } catch { throw Error('That file could not be opened. Use a JPEG or PNG photo.'); }
}
const jpeg = cv => new Promise(r => cv.toBlob(r, 'image/jpeg', .92));
async function pick(files) {
  for (const f of files) {
    const b = await bitmap(f), k = Math.min(1, 2576 / Math.max(b.width, b.height)), cv = document.createElement('canvas');
    cv.width = Math.round(b.width * k); cv.height = Math.round(b.height * k);
    cv.getContext('2d').drawImage(b, 0, 0, cv.width, cv.height); b.close();
    const blob = await jpeg(cv);
    waiting.push({blob, url: URL.createObjectURL(blob)});
  }
  draw();
  if (files.length === 1) hide(waiting.length - 1);
}
async function hide(i) {
  const w = waiting[i], b = await bitmap(w.blob), boxes = []; let from = null, cur = null;
  dlg.innerHTML = `<h3>Hide details</h3><p class="soft">Drag over the name, phone and ID numbers to black them out. The hidden parts are removed for good, before the photo is saved.</p><canvas></canvas><div class="row"><button class="pri" id="ok">Use photo</button><button id="un">Undo</button></div>`;
  const cv = $('canvas', dlg), x = cv.getContext('2d'); cv.width = b.width; cv.height = b.height;
  const paint = () => { x.drawImage(b, 0, 0); x.fillStyle = '#000'; for (const r of cur ? [...boxes, cur] : boxes) x.fillRect(...r); };
  const at = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
  cv.onpointerdown = e => { cv.setPointerCapture(e.pointerId); from = at(e); };
  cv.onpointermove = e => { if (!from) return; const q = at(e); cur = [Math.min(q[0], from[0]), Math.min(q[1], from[1]), Math.abs(q[0] - from[0]), Math.abs(q[1] - from[1])]; paint(); };
  cv.onpointerup = cv.onpointercancel = () => { if (cur && cur[2] > 8 && cur[3] > 8) boxes.push(cur); from = cur = null; paint(); };
  $('#un', dlg).onclick = () => { boxes.pop(); paint(); };
  $('#ok', dlg).onclick = async () => { if (boxes.length) { paint(); w.blob = await jpeg(cv); URL.revokeObjectURL(w.url); w.url = URL.createObjectURL(w.blob); } b.close(); dlg.close(); draw(); };
  paint(); dlg.showModal();
}
async function readAll() {
  const total = waiting.length;
  while (waiting.length) {
    $('#prog').textContent = `Saving ${total - waiting.length + 1} of ${total}.`;
    const f = new FormData(); f.append('photo', waiting[0].blob, 'page.jpg');
    try { await api('POST', `/cases/${c.id}/pages`, f); } catch (e) { if (e.status !== 409) { await refresh().catch(() => {}); throw e; } }
    URL.revokeObjectURL(waiting.shift().url);
  }
  if (me.reader) await api('POST', `/cases/${c.id}/read`);
  await refresh();
}

/* ---- check */
const VERY = {differs: '<span class="tag bad">Two readings differ</span>', only: '<span class="tag">Found only on second reading</span>', none: '<span class="tag">Read once only</span>'};
const isOpen = f => open.get(f.id) ?? (f.state === 'todo' && (!f.sure || f.second === 'differs' || f.second === 'only'));
function card(f) {
  const p = c.pages.find(p => p.id === f.page), lock = c.status !== 'open', b = (a, t, k = '') => `<button class="${k}" data-a="${a}" data-i="${f.id}">${t}</button>`;
  if (f.state === 'no') return `<div class="f no"><div class="top"><s>${esc(f.label)}: ${esc(f.value)}</s></div>${lock ? '' : `<div class="row">${b('undo', 'Put back')}</div>`}</div>`;
  return `<div class="f ${f.state}"><div class="top"><b>${esc(f.label) || 'Note'}</b>${f.date ? `<span>${esc(f.date)}</span>` : ''}${p ? `<span class="soft">Page ${p.n}</span>` : ''}${f.state === 'ok' ? '<span>Checked</span>' : (f.sure ? '' : '<span class="tag">Hard to read</span>') + (VERY[f.second] || '')}</div>
  ${f.state === 'ok' ? `<p>${esc(f.value)}</p>` : `<textarea rows="1" data-v="${f.id}" aria-label="${esc(f.label)}">${esc(typed.get(f.id) ?? f.value)}</textarea>`}
  ${f.state === 'todo' && f.second === 'differs' ? (f.alt ? `<button class="alt" data-a="alt" data-i="${f.id}">Second reading: ${esc(f.alt)}. Tap to use it</button>` : '<p class="soft">The second reading could not find this.</p>') : ''}
  ${isOpen(f) && p ? `<img data-pic="${p.id}" data-part="${f.part}" alt="Part of page ${p.n} where this is written">` : ''}
  <div class="row">${lock ? '' : f.state === 'ok' ? b('undo', 'Change') : b('ok', 'Correct', 'pri') + b('no', 'Remove')}${p ? b('see', isOpen(f) ? 'Hide photo' : 'See photo') : ''}</div></div>`;
}
function check() {
  const n = c.facts.length, left = c.facts.filter(f => f.state === 'todo').length;
  main.innerHTML = `<h1>Check each fact</h1><p class="gap" role="status">${n ? `${n - left} of ${n} checked` : me.reader ? 'Nothing has been read yet. Add photos first.' : 'Type each fact below while looking at the case sheet.'}</p><progress max="${n || 1}" value="${n - left}" aria-label="Facts checked"></progress>
  <label class="tick"><input type="checkbox" id="only" ${onlyLeft ? 'checked' : ''}>Show only what is left to check</label>
  ${c.different_patients ? '<div class="note err"><b>These pages may belong to different patients.</b> The initials, age or sex are not the same on every page.<div class="row"><button data-a="same">I checked: same patient</button></div></div>' : ''}
  ${Object.entries(SECTIONS).map(([k, name]) => { const all = c.facts.filter(f => f.section === k), show = onlyLeft ? all.filter(f => f.state === 'todo') : all, easy = all.filter(f => f.state === 'todo' && !f.own_check).length;
    return show.length ? `<h2>${name}</h2>${easy > 1 && c.status === 'open' ? `<button data-a="easy" data-k="${k}">Confirm ${easy} clear items without numbers</button>` : ''}${show.map(card).join('')}` : ''; }).join('')}
  ${c.status === 'open' ? `<h2>${me.reader ? 'Add something the reader missed' : 'Add a fact'}</h2><form id="add" class="two"><label>Section<select id="aS">${Object.entries(SECTIONS).map(([k, t]) => `<option value="${k}" ${k === addTo ? 'selected' : ''}>${t}</option>`).join('')}</select></label><label>Label<input id="aL" placeholder="For example, Hb" maxlength="80"></label><label class="wide">What the sheet says<textarea id="aV" maxlength="600" required></textarea></label><label>Date, if written<input id="aD" maxlength="40"></label><div class="wide"><button>Add fact</button></div></form>` : ''}
  <div class="row"><button class="pri" data-a="go" data-k="summary">Go to summary</button></div>`;
  $('#only').onchange = e => { onlyLeft = e.target.checked; draw(); };
  if ($('#add')) $('#add').onsubmit = e => { e.preventDefault(); addTo = $('#aS').value; act(async () => { c = await api('POST', `/cases/${c.id}/facts`, {section: addTo, label: $('#aL').value, value: $('#aV').value, date: $('#aD').value}); draw(); }); };
}
const setFact = (id, state) => act(async () => {
  const f = c.facts.find(f => f.id === id), value = typed.get(id);
  c = await api('PATCH', '/facts/' + id, {ver: f.ver, state, ...(state === 'ok' && value != null ? {value} : {})});
  typed.delete(id); open.delete(id); if (state === 'todo') open.set(id, true);
  draw();
});

/* ---- summary */
function summary() {
  const edit = c.status === 'open', s = c.summary, a = c.accuracy, right = a.checked - a.corrected - a.removed;
  const other = c.blockers.filter(b => !b.includes(': not found.'));
  main.innerHTML = `<h1>Discharge summary</h1>
  ${c.approval ? `<p class="note">Signed off by ${esc(c.approval.name)} on ${esc(c.approval.at)}</p>` : c.status === 'submitted' ? `<p class="note">${c.can_approve ? 'Waiting for your approval. Compare it with the case sheet first.' : 'Sent to ' + esc(c.consultants.find(u => u.id === c.consultant)?.name || 'the consultant') + ' for approval.'}</p>` : ''}
  ${c.note ? `<div class="note"><b>Sent back:</b> ${esc(c.note)}</div>` : ''}
  ${edit && other.length ? `<div class="note err"><b>Still to do</b><ul>${other.map(b => `<li>${esc(b)}</li>`).join('')}</ul></div>` : ''}
  ${edit && c.facts.length && c.missing.length ? `<div class="note"><b>Not found in the case sheet</b>${c.missing.map(k => `<div class="row"><span class="grow">${SECTIONS[k]}</span><button data-a="addto" data-k="${k}">Add</button><button data-a="none" data-k="${k}">Not documented</button></div>`).join('')}</div>` : ''}
  ${edit ? `<h2>Patient</h2><p class="soft">These details are stored encrypted and are not sent to the AI reader.</p><div class="form two">${Object.entries(IDENTITY).map(([k, t]) => `<label>${t}<input data-id="${k}" value="${esc(c.identity[k])}" autocomplete="off" maxlength="80"></label>`).join('')}</div>
  <h2>Hospital course</h2><p class="soft">Left empty, the summary lists the confirmed course notes by date.</p><textarea id="course" class="gap" rows="6" maxlength="6000" aria-label="Hospital course">${esc(c.course)}</textarea><div class="row">${me.reader ? '<button data-a="write">Write it from confirmed facts</button>' : ''}</div>` : ''}
  <h2>Preview</h2><div class="paper"><h2>${esc(s.hospital)}<br>Discharge summary</h2><table>${s.head.map(r => `<tr><th>${esc(r[0])}</th><td>${esc(r[1])}</td></tr>`).join('')}</table>
  ${s.sections.map(x => `<h3>${esc(x.title)}</h3>${x.table ? `<table>${x.table.map((r, i) => `<tr>${r.map(v => i ? `<td>${esc(v)}</td>` : `<th>${esc(v)}</th>`).join('')}</tr>`).join('')}</table>` : x.lines.map(l => `<p>${esc(l)}</p>`).join('')}`).join('')}</div>
  ${edit ? `<h2>Sign off</h2><p class="soft">You sign as ${esc(me.name)}. The case is then locked until you reopen it.</p><div class="row"><button class="pri" data-a="approve" ${c.blockers.length ? 'disabled' : ''}>Sign off</button><button data-a="word" ${c.blockers.length ? 'disabled' : ''}>Download draft</button></div>` : `<div class="row">${c.can_approve ? '<button class="pri" data-a="approve">Approve</button>' : ''}<button class="${c.approval ? 'pri' : ''}" data-a="word">Download ${c.approval ? 'Word file' : 'draft'}</button><button data-a="reopen">${c.can_approve ? 'Send back' : 'Reopen to edit'}</button></div>`}
  ${a.checked ? `<h2>Reading accuracy on this case</h2><p>${right} of ${a.checked} checked facts were right first time (${Math.round(100 * right / a.checked)}%). ${a.corrected} corrected, ${a.removed} removed, ${a.added} added.${a.corrected ? ` The app had flagged ${a.corrected_flagged} of the ${a.corrected} corrected.` : ''}</p>` : ''}
  ${edit && c.owner ? '<h2>Delete</h2><button data-a="del">Delete this case</button>' : ''}`;
  main.querySelectorAll('[data-id]').forEach(i => i.onchange = () => save({identity: Object.fromEntries([...main.querySelectorAll('[data-id]')].map(x => [x.dataset.id, x.value]))}));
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
  home: () => running.then(() => act(home)),   /* waits its turn, so a tap on Back is never lost */ out: () => running.then(() => act(async () => { await api('POST', '/logout'); reset(); await signIn(); })),
  new: () => ask(`<h3>New case</h3><label>Patient name<input id="nm" autocomplete="off" maxlength="200"></label><label>IP number<input id="ip" autocomplete="off" maxlength="80"></label><div class="row"><button class="pri">Start</button>${NO}</div>`, async () => { const r = await api('POST', '/cases', {name: $('#nm').value, ipno: $('#ip').value}); dlg.close(); await openCase(r.id); }),
  case: d => act(() => openCase(d.i)), go: async d => { await saving; view = d.k; say(''); draw(); scrollTo(0, 0); },
  read: (d, b) => act(readAll, b), hide: d => act(() => hide(+d.i)), unwait: d => { URL.revokeObjectURL(waiting.splice(+d.i, 1)[0].url); draw(); },
  drop: d => ask(`<h3>Remove this page?</h3><p>Its photo and every fact read from it will be deleted.</p><div class="row"><button class="pri">Remove</button>${NO}</div>`, async () => { await api('DELETE', '/pages/' + d.i); await refresh(); }),
  ok: d => setFact(d.i, 'ok'), no: d => setFact(d.i, 'no'), undo: d => setFact(d.i, 'todo'),
  see: d => { open.set(d.i, !isOpen(c.facts.find(f => f.id === d.i))); draw(); }, alt: d => { typed.set(d.i, c.facts.find(f => f.id === d.i).alt); draw(); },
  same: () => act(async () => { c = await api('PATCH', '/cases/' + c.id, {same_patient: true}); draw(); }),
  easy: d => act(async () => { c = await api('POST', `/cases/${c.id}/confirm-easy?section=${d.k}`); draw(); }),
  none: d => act(async () => { c = await api('PATCH', '/cases/' + c.id, {none: [...c.none, d.k]}); draw(); }),
  addto: d => { addTo = d.k; view = 'check'; draw(); $('#aV').scrollIntoView({block: 'center'}); $('#aV').focus(); },
  write: (d, b) => act(async () => { b.textContent = 'Writing…'; try { const r = await api('POST', `/cases/${c.id}/course`); ask(`<h3>Check this paragraph</h3><p class="soft">The app checks its numbers, not its wording.</p>${r.stray.length ? `<p class="note err">Not in the confirmed facts: ${esc(r.stray.join(', '))}. Correct these.</p>` : ''}<textarea id="ct" rows="10" aria-label="Paragraph">${esc(r.text)}</textarea><div class="row"><button class="pri">I read it, use it</button>${NO}</div>`, async () => { c = await api('PATCH', '/cases/' + c.id, {course: $('#ct').value}); draw(); }); } finally { b.textContent = 'Write it from confirmed facts'; } }, b),
  submit: () => act(async () => { await saving; if (!$('#who').value) throw Error('Choose a consultant.'); c = await api('POST', `/cases/${c.id}/submit`, {rev: c.rev, consultant: $('#who').value}); draw(); scrollTo(0, 0); }),
  approve: async () => { await saving; const rev = c.rev; ask(`<h3>Sign off this summary?</h3><p>I have compared it with the case sheet and take responsibility for it.</p><label>Your password<input id="ap" type="password" autocomplete="current-password" required></label><div class="row"><button class="pri">Sign off</button>${NO}</div>`, async () => { c = await api('POST', `/cases/${c.id}/approve`, {rev, password: $('#ap').value}); draw(); scrollTo(0, 0); }); },
  reopen: () => ask(`<h3>${c.can_approve ? 'Send back' : 'Reopen this case?'}</h3>${c.approval ? '<p>This cancels the sign-off. It will need signing off again.</p>' : ''}<label>What needs changing<textarea id="why" maxlength="1000"></textarea></label><div class="row"><button class="pri">${c.can_approve ? 'Send back' : 'Reopen'}</button>${NO}</div>`, async () => { c = await api('POST', `/cases/${c.id}/reopen`, {note: $('#why').value}); draw(); scrollTo(0, 0); }),
  word: (d, b) => act(async () => { await saving; await getWord(); }, b),
  del: () => ask(`<h3>Delete this case?</h3><p>The photos, facts and summary will be deleted. This cannot be undone.</p><div class="row"><button class="pri">Delete</button>${NO}</div>`, async () => { await api('DELETE', '/cases/' + c.id); await home(); }),
  settings: () => running.then(settings),
  nokey: () => act(async () => { me = await api('POST', '/me', {api: ''}); settings(); }),
  backup: () => act(async () => { const d = new Date(); await saveFile(await api('POST', '/backup'), `Lumina backup ${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}.json`); }),
  forgot: () => ask(`<h3>Erase everything?</h3><p>The password cannot be recovered. You can only erase this device and start again, or restore a backup. Every case, photo and setting here will be deleted for good.</p><label>Type ERASE to confirm<input id="er" autocomplete="off" autocapitalize="characters" pattern="ERASE" required></label><div class="row"><button class="pri">Erase</button>${NO}</div>`, async () => { await api('POST', '/wipe'); reset(); await signIn(); }),
};
document.addEventListener('click', e => { const b = e.target.closest('[data-a]'); if (b) DO[b.dataset.a](b.dataset, b); });
main.addEventListener('input', e => { if (e.target.dataset.v) typed.set(e.target.dataset.v, e.target.value); });
addEventListener('beforeunload', e => { if (waiting.length) e.preventDefault(); });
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
