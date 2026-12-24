"""Phone-sized run through the whole app. Needs Playwright and browser_server.py running."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

out, PW, URL = Path(sys.argv[1]), "correct horse 42", "http://localhost:8123/"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import photo   # noqa: E402

files = []
for i in range(2):
    files.append(out / f"in{i}.jpg")
    files[-1].write_bytes(photo(f"page {i}"))
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    errors = []

    def person(name):
        g = b.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True).new_page()
        g.on("pageerror", lambda e: errors.append(str(e)))
        g.on("console", lambda m: m.type == "error" and "401" not in m.text and errors.append(m.text))
        g.goto(URL)
        g.fill("#u", name)
        g.fill("#p", PW)
        g.click("text=Sign in >> nth=-1")
        return g

    r = person("a-resident")
    r.click("text=New case")
    r.fill("#nm", "Test <b>Person</b>")
    r.click("dialog button:text-is('Start')")
    r.set_input_files("#gal", files[0])
    r.wait_for_selector("dialog[open] canvas")
    box = r.locator("canvas").bounding_box()
    r.mouse.move(box["x"] + 20, box["y"] + 15)
    r.mouse.down()
    r.mouse.move(box["x"] + 150, box["y"] + 50)
    r.mouse.up()
    r.screenshot(path=out / "a1.png")
    r.click("text=Use photo")
    r.set_input_files("#gal", files[1])
    r.click("text=Use photo")
    r.click("text=Upload and read 2 pages")
    r.wait_for_selector("text=Check each fact", timeout=30000)
    r.wait_for_timeout(800)
    r.screenshot(path=out / "a2.png", full_page=True)
    while r.locator("[data-a=alt]").count():
        r.locator(".f:has([data-a=alt])").first.locator("[data-a=alt]").click()
        r.locator(".f:has([data-a=alt])").first.locator("[data-a=ok]").click()
        r.wait_for_timeout(150)
    while r.locator("[data-a=ok]").count():
        r.locator("[data-a=ok]").first.click()
        r.wait_for_timeout(100)
    print(r.locator("[role=status]").inner_text())
    r.click("nav >> text=Summary")
    r.fill("[data-id=ipno]", "IP 77")
    r.click("[data-id=dept]")
    r.fill("[data-id=dept]", "Medicine")
    r.keyboard.press("Tab")
    r.wait_for_timeout(500)
    r.fill("[data-id=dept]", "General Medicine")
    tab = r.locator("nav >> text=Check").bounding_box()              # a slow tap straight after typing must still work
    r.mouse.move(tab["x"] + 20, tab["y"] + 10)
    r.mouse.down()
    r.wait_for_timeout(700)
    r.mouse.up()
    r.wait_for_selector("text=Check each fact")
    r.click("nav >> text=Summary")
    r.wait_for_selector(".paper >> text=General Medicine")
    r.click("text=Write it from confirmed facts")
    r.click("text=I read it, use it")
    r.wait_for_selector("dialog:not([open])", state="attached")
    r.wait_for_timeout(400)
    r.select_option("#who", label="consultant a")
    r.click("button:has-text('Send for approval')")
    r.click("[data-a=home]")                                         # pressed while the server is still busy
    r.wait_for_selector("text=Sent for approval")
    k = person("a-consultant")
    k.click("text=Needs your approval")
    k.wait_for_selector("text=Waiting for your approval")
    assert "Fever settled by 05/11/26" in k.inner_text(".paper") and "IP 77" in k.inner_text(".paper")
    k.click("button:text-is('Approve')")
    k.fill("#ap", PW)
    k.click("dialog button:text-is('Approve')")
    k.wait_for_selector("text=Approved by consultant a")
    k.screenshot(path=out / "a3.png", full_page=True)
    with k.expect_download() as d:
        k.click("text=Download Word file")
    d.value.save_as(out / "final.docx")
    a = person("a-admin")
    a.wait_for_selector("text=Administration")
    a.fill("#nn", "Dr New")
    a.fill("#nx", "dr.new")
    a.click("text=Add person")
    a.wait_for_selector("text=Temporary password")
    a.click("text=Done")
    a.wait_for_timeout(300)
    a.screenshot(path=out / "a4.png", full_page=True)
    print("overflow", [g.evaluate("document.documentElement.scrollWidth") for g in (r, k, a)], "errors", errors)
