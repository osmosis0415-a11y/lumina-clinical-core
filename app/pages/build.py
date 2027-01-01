"""Builds the GitHub Pages version from the same screens as web/: python pages/build.py <output folder>

It has no server. pages/local.js does the server's work on the device. Every replacement below must match
exactly once, so a change in web/app.js that this script does not know about stops the build.
"""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lumina import ai            # noqa: E402
from lumina.clinical import CLAIM, IDENTITY, PANELS, SECTIONS, USUAL   # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
js = (ROOT / "web/app.js").read_text()


def swap(old, new):
    global js
    assert js.count(old) == 1, (js.count(old), old[:80])
    js = js.replace(old, new)


def between(start, end, new):
    global js
    assert js.count(start) == 1 and js.index(end, js.index(start)) > 0, start
    i = js.index(start)
    js = js[:i] + new + js[js.index(end, i):]


js = "import {call, picture} from './local.js';\nimport {readUnit} from './units.js';\n" + js
between("async function api(method, path, body) {", "/* runs one action", """async function api(method, path, body) {
  try { return await call(method, path, body); } catch (e) {
    if (e.status === 401 && me) { reset(); signIn(); }
    if (!e.status && !e.ai) e = Error(e.name === 'Error' ? e.message : 'Something went wrong on this device. Reload and try again.');
    throw e;
  }
}
/* photos are decrypted one at a time, as they appear */
new MutationObserver(() => { for (const i of document.querySelectorAll('img[data-pic]')) { const p = i.dataset.pic, alt = i.alt; delete i.dataset.pic; i.alt = ''; picture(p, +i.dataset.part || 0).then(u => { if (u) { i.src = u; i.alt = alt; } }).catch(() => {}); } }).observe(document.body, {childList: true, subtree: true});
""")
between("/* ---- first-time setup */", "function header(title, back) {", """/* ---- opening the app */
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
""")
swap("""'<span></span>' : '<button class="bare" data-a="out">Sign out</button>'""",
     """'<span></span>' : '<span><button class="bare" data-a="settings">Settings</button>' + (me.open ? '' : '<button class="bare" data-a="out">Lock</button>') + '</span>'""")
swap("const m = $('#msg');", "const m = $('#msg'); m.className = '';")
swap("  if (me.must_change) return newPassword();\n  if (me.role === 'admin') return admin();\n", "")
swap("""${me.cleared ? '' : '<p class="trial">Not""", """${me.free ? '<p class="trial">Free AI reader: practice sheets only, no real patients</p>' : me.cleared ? '' : '<p class="trial">Not""")
swap('<span class="tag fine">Approved</span>', '<span class="tag fine">Signed off</span>')
swap("const next = await api('GET', '/cases/' + id);", "const next = await api('GET', '/cases/' + id, {quiet: true});")
swap('src="/api/pages/${p.id}/image?part=${part}"', 'data-pic="${p.id}" data-part="${part}"')
between("/* ---- administration */", "/* ---- buttons */", """async function saveFile(blob, name) { const u = URL.createObjectURL(blob), a = document.createElement('a'); a.href = u; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000); }
""")
between("  reset: d => act(", "};\ndocument.addEventListener('click'", """  settings: () => running.then(() => { clearTimeout(timer); c = null; settings(); }),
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
""")
swap("await api('POST', '/logout'); reset(); signIn();", "await api('POST', '/logout'); reset(); await signIn();")
i = js.index("(async () => {\n  navigator.serviceWorker")
js = js[:i] + """/* locks itself after 30 minutes without use */
setInterval(() => { if (me) call('GET', '/me', {quiet: true}).catch(() => { reset(); signIn(); }); }, 30000);
(async () => {
  navigator.serviceWorker?.register('./sw.js').catch(() => {});
  try { await signIn(); } catch (e) { main.innerHTML = '<h1>Lumina Clinical</h1>'; say(e.message); }
})();
"""
assert not re.search(r"/api/|admin\(|newPassword|setup\(\)", js), re.search(r".{40}(/api/|admin\(|newPassword|setup\(\)).{20}", js)
(out / "app.js").write_text(js)
for name in ("local.js", "units.js"):
    (out / name).write_text((ROOT / "pages" / name).read_text())
dump = lambda v: json.dumps(v, ensure_ascii=False)
(out / "reader.js").write_text("/* Made by build.py from lumina/ai.py */\n" + "".join(
    f"export const {n} = {dump(v)};\n" for n, v in {
        "SECTIONS": SECTIONS, "IDENTITY": IDENTITY, "USUAL": USUAL, "CLAIM": CLAIM, "PANELS": PANELS, "FIRST": ai.FIRST, "SECOND": ai.SECOND, "CLOSE_UPS": ai.CLOSE_UPS, "COURSE": ai.COURSE,
        "FIRST_SCHEMA": ai.FIRST_SCHEMA, "SECOND_SCHEMA": ai.SECOND_SCHEMA}.items()))
html = (ROOT / "web/index.html").read_text()
csp = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' blob:; connect-src 'self' "
       "https://api.anthropic.com https://generativelanguage.googleapis.com; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'")
html = re.sub(r'(href|src)="/', r'\1="./', html).replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{csp}">\n<meta name="referrer" content="no-referrer">\n<meta name="description" content="Turn case sheet photos into a checked discharge summary, on your own device.">')
html = html.replace('<script type="module"', '<script src="./jszip.min.js"></script>\n<script type="module"')
(out / "index.html").write_text(html)
for name in ("app.css", "hints.js", "abbr.js", "labcheck.js", "claims.js", "fhir.js", "jsqr.js", "JSQR-LICENSE.txt", "labpdf.js", "pdf.min.js", "pdf.worker.min.js", "PDFJS-LICENSE.txt", "baloo2.woff2", "figtree.woff2", "FONTS-LICENSE.txt", "icon-192.png", "icon-512.png"):
    shutil.copy(ROOT / "web" / name, out / name)
shutil.copy(ROOT / "pages/jszip.min.js", out / "jszip.min.js")
man = json.loads((ROOT / "web/manifest.webmanifest").read_text())
man.update(id="./", start_url="./", scope="./")
for icon in man["icons"]:
    icon["src"] = "." + icon["src"]
(out / "manifest.webmanifest").write_text(dump(man))
sw = (ROOT / "web/sw.js").read_text()
for a, b in (("lumina-shell-8", "lumina-pages-11"),
             ("['/', '/app.css', '/app.js', '/hints.js', '/abbr.js', '/labcheck.js', '/claims.js', '/fhir.js', '/jsqr.js', '/labpdf.js', '/pdf.min.js', '/pdf.worker.min.js', '/baloo2.woff2', '/figtree.woff2', '/icon-192.png', '/manifest.webmanifest']",
              "['', 'app.css', 'app.js', 'hints.js', 'abbr.js', 'labcheck.js', 'claims.js', 'fhir.js', 'jsqr.js', 'labpdf.js', 'pdf.min.js', 'pdf.worker.min.js', 'units.js', 'baloo2.woff2', 'figtree.woff2', 'local.js', 'reader.js', 'jszip.min.js', 'icon-192.png', 'manifest.webmanifest'].map(f => new URL(f, self.registration.scope).pathname)"),
             ("Nothing from /api is ever stored.", "Clinical data is never stored here."),
             ("k.filter(x => x !== CACHE)", "k.filter(x => x.startsWith('lumina-') && x !== CACHE)")):
    assert sw.count(a) == 1, a
    sw = sw.replace(a, b)
(out / "sw.js").write_text(sw)
(out / ".nojekyll").write_text("")
print("built", out)
