"""First-time setup, login and installability in phone-sized Chrome, against a freshly started app."""
import sys

from playwright.sync_api import sync_playwright

URL, CODE = sys.argv[1], sys.argv[2]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    ctx = b.new_context(viewport={"width": 390, "height": 844})
    g, errors = ctx.new_page(), []
    g.on("pageerror", lambda e: errors.append(str(e)))
    g.goto(URL)
    g.wait_for_selector("text=Set up Lumina")
    g.screenshot(path="/tmp/s1.png")
    for k, v in {"sc": CODE, "sh": "City Hospital", "sn": "Dr Admin", "su": "boss", "sp": "correct horse 42"}.items():
        g.fill("#" + k, v)
    g.click("text=Create administrator")
    g.wait_for_selector("text=Add a person")
    g.fill("#nn", "Dr One")
    g.fill("#nx", "dr.one")
    g.click("button:text-is('Add person')")
    pw = g.inner_text("dialog code")
    g.click("text=Done")
    g.click("text=Sign out")
    g.fill("#u", "dr.one")
    g.fill("#p", pw)
    g.click("form button")
    g.wait_for_selector("text=Choose a new password")
    g.fill("#p", pw)
    g.fill("#n", "another long one 7")
    g.click("text=Save password")
    g.wait_for_selector("text=Photograph each page")
    g.reload()
    g.wait_for_selector("text=Photograph each page")
    cdp = ctx.new_cdp_session(g)
    print("install problems:", cdp.send("Page.getInstallabilityErrors")["installabilityErrors"])
    print("manifest problems:", cdp.send("Page.getAppManifest")["errors"])
    print("stored files:", g.evaluate("caches.open('lumina-shell-2').then(c=>c.keys()).then(k=>k.map(r=>new URL(r.url).pathname))"))
    ctx.set_offline(True)
    g.reload()
    g.wait_for_selector("text=No connection")
    print("opens offline: yes; errors:", errors)
    ctx.set_offline(False)
    g.reload()
    g.click("text=Sign out")
    g.wait_for_selector("text=Username")
    g.screenshot(path="/tmp/s2.png")
