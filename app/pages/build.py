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
from lumina.clinical import SECTIONS   # noqa: E402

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


js = "import {call, picture} from './local.js';\n" + js
between("async function api(method, path, body) {", "/* runs one action", """async function api(method, path, body) {
  try { return await call(method, path, body); } catch (e) {
    if (e.status === 401 && me) { reset(); signIn(); }
    if (!e.status && !e.ai) e = Error(e.name === 'Error' ? e.message : 'Something went wrong on this device. Reload and try again.');
    throw e;
  }
}
/* photos are decrypted one at a time, as they appear */
new MutationObserver(() => { for (const i of document.querySelectorAll('img[data-pic]')) { const p = i.dataset.pic; delete i.dataset.pic; picture(p, +i.dataset.part || 0).then(u => { if (u) i.src = u; }).catch(() => {}); } }).observe(document.body, {childList: true, subtree: true});
""")
between("/* ---- first-time setup */", "function header(title, back) {", """/* ---- opening the app */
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
""")
swap("""'<span></span>' : '<button class="bare" data-a="out">Sign out</button>'""",
     """'<span></span>' : '<span><button class="bare" data-a="settings">Settings</button><button class="bare" data-a="out">Lock</button></span>'""")
swap("const m = $('#msg');", "const m = $('#msg'); m.className = '';")
swap("  if (me.must_change) return newPassword();\n  if (me.role === 'admin') return admin();\n", "")
swap("""${me.cleared ? '' : '<p class="trial">Not""", """${me.free ? '<p class="trial">Free AI reader: practice sheets only. Never photograph a real patient’s sheet with it.</p>' : me.cleared ? '' : '<p class="trial">Not""")
swap("x.status === 'approved' ? 'Approved' :", "x.status === 'approved' ? 'Signed off' :")
swap("const next = await api('GET', '/cases/' + id);", "const next = await api('GET', '/cases/' + id, {quiet: true});")
swap("new: 'Uploaded, not read yet'", "new: 'Saved, not read yet'")
swap("p.status === 'new' && !me.reader ? 'Uploaded'", "p.status === 'new' && !me.reader ? 'Saved'")
swap("The AI reader is not connected yet. Upload the photos, then type the facts yourself in Check.",
     "AI reading is off. Save the photos, then type the facts yourself in Check. To turn it on, add an API key in Settings.")
swap("${!me.reader ? 'Upload' : waiting.length ? 'Upload and read' : 'Read'}", "${me.reader ? 'Read' : 'Save'}")
swap("Black out the name and numbers before you upload.", "Black out the name and numbers before you save.")
swap("This happens on your phone, before the photo is uploaded.", "The hidden parts are removed for good, before the photo is saved.")
swap("<p>On this phone only</p>", "<p>Not saved yet</p>")
swap("alt=\"Photo ${i + 1}, not uploaded\"", "alt=\"Photo ${i + 1}, not saved\"")
swap("`Uploading ${total - waiting.length + 1} of ${total}. Keep this screen open.`", "`Saving ${total - waiting.length + 1} of ${total}.`")
swap("queued: 'Waiting to be read', reading: 'Being read…'", "queued: 'Waiting. Keep the app open', reading: 'Being read. Keep the app open'")
swap('src="/api/pages/${p.id}/image" loading="lazy"', 'data-pic="${p.id}"')
swap('src="/api/pages/${p.id}/image?part=${f.part}" loading="lazy"', 'data-pic="${p.id}" data-part="${f.part}"')
swap("Approved by ${esc(c.approval.name)}", "Signed off by ${esc(c.approval.name)}")
between("<h2>Send for approval</h2>", "<button data-a=\"word\" ${c.blockers.length", """<h2>Sign off</h2><p class="soft">You sign as ${esc(me.name)}. The case is then locked until you reopen it.</p><div class="row"><button class="pri" data-a="approve" ${c.blockers.length ? 'disabled' : ''}>Sign off</button>""")
swap("<h3>Approve this summary?</h3>", "<h3>Sign off this summary?</h3>")
swap('<button class="pri">Approve</button>${NO}', '<button class="pri">Sign off</button>${NO}')
swap("This cancels the approval. It will need approving again.", "This cancels the sign-off. It will need signing off again.")
swap("  approve: () => { const rev = c.rev;", "  approve: async () => { await saving; const rev = c.rev;")
between("/* ---- administration */", "/* ---- buttons */", """async function saveFile(blob, name) { const u = URL.createObjectURL(blob), a = document.createElement('a'); a.href = u; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000); }
""")
between("  reset: d => act(", "};\ndocument.addEventListener('click'", """  settings: () => running.then(settings),
  nokey: () => act(async () => { me = await api('POST', '/me', {api: ''}); settings(); }),
  backup: () => act(async () => { const d = new Date(); await saveFile(await api('POST', '/backup'), `Lumina backup ${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}.json`); }),
  forgot: () => ask(`<h3>Erase everything?</h3><p>The password cannot be recovered. You can only erase this device and start again, or restore a backup. Every case, photo and setting here will be deleted for good.</p><label>Type ERASE to confirm<input id="er" autocomplete="off" autocapitalize="characters" pattern="ERASE" required></label><div class="row"><button class="pri">Erase</button>${NO}</div>`, async () => { await api('POST', '/wipe'); reset(); await signIn(); }),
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
(out / "local.js").write_text((ROOT / "pages/local.js").read_text())
dump = lambda v: json.dumps(v, ensure_ascii=False)
(out / "reader.js").write_text("/* Made by build.py from lumina/ai.py */\n" + "".join(
    f"export const {n} = {dump(v)};\n" for n, v in {
        "SECTIONS": SECTIONS, "FIRST": ai.FIRST, "SECOND": ai.SECOND, "COURSE": ai.COURSE,
        "FIRST_SCHEMA": ai.FIRST_SCHEMA, "SECOND_SCHEMA": ai.SECOND_SCHEMA}.items()))
html = (ROOT / "web/index.html").read_text()
csp = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self' "
       "https://api.anthropic.com https://generativelanguage.googleapis.com; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'")
html = re.sub(r'(href|src)="/', r'\1="./', html).replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{csp}">\n<meta name="referrer" content="no-referrer">\n<meta name="description" content="Turn case sheet photos into a checked discharge summary, on your own device.">')
html = html.replace('<script type="module"', '<script src="./jszip.min.js"></script>\n<script type="module"')
(out / "index.html").write_text(html)
for name in ("app.css", "icon-192.png", "icon-512.png"):
    shutil.copy(ROOT / "web" / name, out / name)
shutil.copy(ROOT / "pages/jszip.min.js", out / "jszip.min.js")
man = json.loads((ROOT / "web/manifest.webmanifest").read_text())
man.update(id="./", start_url="./", scope="./")
for icon in man["icons"]:
    icon["src"] = "." + icon["src"]
(out / "manifest.webmanifest").write_text(dump(man))
sw = (ROOT / "web/sw.js").read_text()
for a, b in (("lumina-shell-1", "lumina-pages-2"),
             ("['/', '/app.css', '/app.js', '/icon-192.png', '/manifest.webmanifest']",
              "['', 'app.css', 'app.js', 'local.js', 'reader.js', 'jszip.min.js', 'icon-192.png', 'manifest.webmanifest'].map(f => new URL(f, self.registration.scope).pathname)"),
             ("Nothing from /api is ever stored.", "Clinical data is never stored here."),
             ("k.filter(x => x !== CACHE)", "k.filter(x => x.startsWith('lumina-') && x !== CACHE)")):
    assert sw.count(a) == 1, a
    sw = sw.replace(a, b)
(out / "sw.js").write_text(sw)
(out / ".nojekyll").write_text("")
print("built", out)
