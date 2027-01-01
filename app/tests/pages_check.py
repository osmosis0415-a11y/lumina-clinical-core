"""Phone-sized run through the GitHub Pages version, with Anthropic's answers stubbed at the network."""
import http.server
import json
import sys
import threading
from functools import partial
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw, ImageFilter
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_check_steps import check_all   # noqa: E402
from conftest import photo   # noqa: E402
from stub import Fake        # noqa: E402

site, out, PW = Path(sys.argv[1]), Path(sys.argv[2]), "correct horse 42"
root = out / "www"
root.mkdir(parents=True, exist_ok=True)
link = root / "lumina-clinical-core"
link.unlink(missing_ok=True)
link.symlink_to(site.resolve())


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("localhost", 8400), partial(Quiet, directory=root))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = "http://localhost:8400/lumina-clinical-core/"
for i in range(2):
    (out / f"in{i}.jpg").write_bytes(photo(f"page {i}"))
_im = Image.open(out / "in1.jpg").convert("RGB").filter(ImageFilter.GaussianBlur(6)); ImageDraw.Draw(_im).rectangle((0, 0, 9, 9), fill=(200, 60, 60)); _im.filter(ImageFilter.GaussianBlur(4)).save(out / "blur.jpg")
calls, busy = [], [1]


def anthropic(route):
    b = json.loads(route.request.post_data)
    text = b["messages"][0]["content"][-1]["text"]
    calls.append((b["model"], len(b["messages"][0]["content"]) - 1, "7 g" in text, route.request.headers.get("x-api-key")))
    if "output_config" not in b and text.startswith("Reply with"):
        return route.fulfill(json={"content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn"}, headers={"access-control-allow-origin": "*"})
    if busy:
        busy.pop()
        return route.fulfill(status=529, body="{}", headers={"access-control-allow-origin": "*"})
    if "output_config" not in b:
        a = Fake().course([])[0]
    elif text.startswith("You are transcribing"):
        a = json.dumps(Fake().first(b"")[0])
    else:
        a = json.dumps(Fake().second([], json.loads(text[text.index("Items: ") + 7:]))[0])
    route.fulfill(json={"content": [{"type": "text", "text": a}], "stop_reason": "end_turn"}, headers={"access-control-allow-origin": "*"})


google, limits = [], [1]


def gemini(route):
    b = json.loads(route.request.post_data)
    parts = b["contents"][0]["parts"]
    model, text, cors = route.request.url.split("/models/")[1].split(":")[0], parts[-1]["text"], {"access-control-allow-origin": "*"}
    google.append((model, len(parts) - 1))
    if "bad" in route.request.headers.get("x-goog-api-key", ""):
        return route.fulfill(status=400, json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}, headers=cors)
    if model == "gemini-3.8-flash" and len(google) > 8:         # the best model's free limit for the day runs out
        return route.fulfill(status=429, json={"error": {"message": "Quota exceeded: PerDayPerProjectPerModel-FreeTier"}}, headers=cors)
    if model == "gemini-3.6-flash":                           # as if Google had retired the second model
        return route.fulfill(status=404, json={"error": {"code": 404}}, headers=cors)
    if len(parts) > 1 and limits:
        limits.pop()
        return route.fulfill(status=429, json={"error": {"details": [{"retryDelay": "1s"}]}}, headers=cors)
    if text.startswith("Reply with"):
        a = "OK"
    elif text.startswith("You are transcribing"):
        a = json.dumps(Fake().first(b"")[0])
    else:
        a = json.dumps(Fake().second([], json.loads(text[text.index("Items: ") + 7:]))[0])
    route.fulfill(json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "hm", "thought": True}, {"text": a}]}}]}, headers=cors)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    ctx = b.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
    ctx.route("https://api.anthropic.com/**", anthropic)
    ctx.route("https://generativelanguage.googleapis.com/**", gemini)
    g, errors = ctx.new_page(), []
    g.on("pageerror", lambda e: errors.append(str(e) + " @ " + (e.stack or "")[-330:]))
    g.on("console", lambda m: m.type == "error" and not any(x in m.text for x in ("529", "429", "404", "400")) and errors.append(m.text))
    g.goto(URL)
    g.wait_for_selector("button:text-is('Start')")
    g.screenshot(path=out / "p1.png")
    g.fill("#sn", "Dr Test")
    g.fill("#sh", "City Hospital")
    g.click("button:text-is('Start')")                        # no password at first
    g.wait_for_selector("text=Photograph each page")
    g.reload()
    g.wait_for_selector("text=Photograph each page")
    assert not g.locator("text=Lock").count()
    g.click("text=Settings")
    with g.expect_download() as d:
        g.click("text=Save a backup file")
        g.fill("#kp", PW)
        g.click("button:text-is('Save backup')")
    assert "open" not in json.loads(Path(d.value.path()).read_text())["account"]
    g.fill("#da", "Ethics letter 1/2027")
    g.click("text=Save details")
    g.wait_for_selector("text=Saved.")
    assert g.locator(".trial").count()                        # never cleared for patients without a password
    g.fill("#da", "")
    g.click("text=Save details")
    g.wait_for_timeout(300)
    g.screenshot(path=out / "p11.png", full_page=True)
    g.fill("#n", PW)
    g.click("button:text-is('Set password')")
    g.wait_for_selector("text=Change password")
    g.reload()                                                # now it asks, until told not to
    g.fill("#p", PW)
    g.check("#np")
    g.click("button:text-is('Open')")
    g.wait_for_selector("text=Photograph each page")
    g.reload()
    g.click("text=Settings")
    g.fill("#n", PW)
    g.click("button:text-is('Set password')")
    g.wait_for_selector("text=Change password")
    g.click("[data-a=home]")
    g.wait_for_selector("text=Photograph each page")

    g.set_input_files("#cam", out / "in0.jpg")                # no key: typed by hand, straight from the photo
    g.click("button:text-is('Type the facts')", timeout=15000)
    g.wait_for_selector(".strip img")
    g.screenshot(path=out / "p5.png")
    g.fill("#t-investigations", "Hb 11.4\nPlatelet count 1,50,000\nCXR normal")
    g.fill("#t-dcmeds", "Tab Paracetamol 500 mg SOS")
    g.click("text=Save and go to summary")
    g.wait_for_selector(".paper >> text=Tab Paracetamol 500 mg SOS")
    assert "11.4" in g.inner_text(".paper table >> nth=1") and "1,50,000" in g.inner_text(".paper table >> nth=1")
    g.click("text=Continue checking") if g.locator("text=Continue checking").count() else None
    g.click("nav >> text=Check")                              # the second look, on a slip like one in a real summary
    g.fill("#t-treatment", "TAB PANTOP 400 MG 1-0-1 X 5 DAYS\nTab Pantop 40 mg OD")
    g.click("text=Save and go to summary")
    g.wait_for_selector("text=400 MG is more than the usual adult dose of pantoprazole")
    assert g.locator("h3:text-is('Worth a second look') + ul li").count() == 1
    g.screenshot(path=out / "p7.png")
    LAB = Path(__file__).resolve().parent / "lab"             # printed lab reports (fictional), read with no key and no network
    g.click("nav >> text=Photos")
    ctx.set_offline(True)
    g.set_input_files("#lp", LAB / "DEMO-S07-1.pdf")
    g.wait_for_selector("dialog >> text=DEMO-S07")
    g.screenshot(path=out / "p12.png")
    g.click("text=Add these results")
    g.wait_for_selector("text=results added.")
    ctx.set_offline(False)
    g.set_input_files("#lp", LAB / "DEMO-S07-2.pdf")          # a unit on the next line, a value set slightly lower
    g.click("text=Add these results")
    g.wait_for_selector("text=results added.")
    g.set_input_files("#lp", LAB / "DEMO-S14-1.pdf")          # someone else's report
    g.wait_for_selector("text=is for a different UHID (DEMO-S14). Nothing was added.")
    (out / "scan.pdf").write_bytes((LAB / "DEMO-S07-1.pdf").read_bytes().replace(b"Tj", b"  "))
    g.set_input_files("#lp", out / "scan.pdf")
    g.wait_for_selector("text=is a scan or photo")
    g.click("nav >> text=Summary")
    print("lab tables:", [t.inner_text().split("\n") for t in g.locator(".paper table").all()[1:]])
    g.click("nav >> text=Check")
    g.fill("#t-investigations", "Sodium 124")
    g.click("text=Save and go to summary")
    g.wait_for_selector("text=Abnormal, and not mentioned")
    print("abnormal:", g.locator("h3:text-is('Abnormal, and not mentioned') + ul li").all_inner_texts())
    g.click("#d-steps summary")
    for i in range(6):
        g.click(f"[data-a=stage][data-i='{i}']")
        g.wait_for_selector(f"[data-a=stage][data-i='{i}']:text-is('Done')")
    assert "bed free" in g.inner_text("#d-steps summary")
    g.click("[data-a=stage][data-i='5']")
    g.wait_for_selector("[data-a=stage][data-i='5']:text-is('Mark')")
    g.screenshot(path=out / "p13.png", full_page=True)
    g.click("[data-a=home]")
    assert "so far, next bed free" in g.inner_text(".cases")
    g.click(".cases button >> nth=0")
    g.click("#d-steps summary")
    g.click("[data-a=stage][data-i='5']")
    g.wait_for_selector("[data-a=stage][data-i='5']:text-is('Done')")
    g.click("[data-a=today]")
    g.wait_for_selector(".paper >> text=/DOD: \\d\\d/")
    g.click("text=None of these are in the sheet")
    g.wait_for_selector("text=Not found in the case sheet", state="detached")
    g.click("[data-a=home]")
    g.click("text=Settings")
    g.fill("#kk", "sk-ant-" + "test" * 8)
    g.click("text=Save key")
    g.wait_for_selector("text=Connected.")
    g.screenshot(path=out / "p2.png")
    g.click("[data-a=home]")
    g.set_input_files("#gal", [out / "in0.jpg", out / "in1.jpg"])
    for n in (1, 2):
        g.wait_for_selector(f"text=Photo {n} of 2: hide names")
        g.click("dialog #ok")
    g.click("text=Check the facts", timeout=60000)            # possible as soon as the first page is read
    for _ in range(40):
        if g.evaluate("[...document.querySelectorAll('.shot img')].every(i => i.src.startsWith('blob:') && i.naturalWidth > 0)"):
            break
        g.wait_for_timeout(100)
    else:
        raise AssertionError("the photo did not appear")
    print("taps to check two pages:", check_all(g, out / "p6.png"))
    g.reload()                                               # closing the app locks it and loses nothing
    g.fill("#p", "wrong password")
    g.click("button:text-is('Open')")
    g.wait_for_selector("text=That password is wrong")
    g.fill("#p", PW)
    g.click("button:text-is('Open')")
    g.click(".cases button >> nth=0")
    g.wait_for_selector(".paper")
    for k, v in {"name": "Test <b>Person</b>", "ipno": "IP 1", "uhid": "U 2", "ward": "104", "guardian": "Test Guardian", "dept": "OBG", "chief": "Dr Chief", "consultant": "Dr One / Dr Two", "pgs": "Dr Three", "emergency": "000", "explained_by": "Dr Three"}.items():
        g.fill(f"[data-id={k}]", v)
    g.keyboard.press("Tab")
    g.wait_for_selector(".paper >> text=DEPARTMENT OF OBG")
    g.click("#d-course summary")
    g.click("text=Write it from confirmed facts")
    g.click("text=I read it, use it")
    g.wait_for_selector("dialog:not([open])", state="attached")
    g.wait_for_timeout(300)
    import qrcode                                             # a fictional ABHA card, photographed at a slant
    qr = qrcode.make(json.dumps({"hidn": "91-0000-0000-0000", "hid": "test.person@sbx", "name": "Test Person", "gender": "F", "statelgd": "36", "distlgd": "500", "dob": "12/1/1981", "mobile": "9000000000", "address": "Fictional street, no house"})).convert("RGB")
    card = Image.new("RGB", (1700, 1100), "#dfe8f5"); card.paste(qr.resize((520, 520)), (1050, 330)); card.rotate(7, expand=True, fillcolor="#776655").filter(ImageFilter.GaussianBlur(1.5)).save(out / "abha.jpg", quality=80)
    g.click("#d-claim summary")
    g.set_input_files("#abq", out / "in0.jpg")
    g.wait_for_selector("text=No QR code was found")
    g.set_input_files("#abq", out / "abha.jpg")
    g.wait_for_selector("text=Filled in from the ABHA card")
    assert g.input_value("[data-id=abha]") == "91-0000-0000-0000" and g.input_value("[data-id=mobile]") == "9000000000"
    print("codes offered:", g.locator("[data-a=icd]").all_inner_texts(), "| claim:", g.locator("#d-claim li").all_inner_texts())
    g.screenshot(path=out / "p14.png", full_page=True)
    if g.locator("[data-a=icd]").count():
        g.click("[data-a=icd] >> nth=0")
        g.wait_for_selector(".paper >> text=ICD-10:")
    g.click("text=This is an Ayushman Bharat patient")
    g.fill("[data-id=pmjay]", "PMJAYTEST1")
    for k, v in {"dod": "08/11/26", "regno": "TEST-0001", "hfr": "IN0000000000", "doatime": "16:30", "dodtime": "11:00"}.items():
        g.fill(f"[data-id={k}]", v)
    g.evaluate("document.activeElement.blur()")
    g.wait_for_selector(".paper >> text=TIME OF ADMISSION: 16:30")
    g.click("text=Sign off and download Word")
    with g.expect_download() as d:
        g.click("dialog button:text-is('Sign off')")
    g.wait_for_selector("text=Signed off by Dr Test", timeout=15000)
    g.screenshot(path=out / "p3.png", full_page=True)
    d.value.save_as(out / "pages.docx")
    g.click("#d-claim summary") if not g.locator("#d-claim[open]").count() else None
    try:
        with g.expect_download(timeout=5000) as j:
            g.click("text=Save ABDM record")
    except Exception as x:
        raise AssertionError(g.inner_text("#msg")) from x
    j.value.save_as(out / "abdm.json")
    print("abdm:", len(json.loads((out / "abdm.json").read_text())["entry"]), "entries")
    doc = Document(out / "pages.docx")
    words = "\n".join(x.text for x in doc.paragraphs)
    assert "Ceftriaxone 1 g" in words and "7 g" not in words and "Signed off in Lumina by Dr Test" in words
    assert "NOT CLEARED" in doc.sections[0].header.paragraphs[0].text
    raw = g.evaluate("""async () => { const d = await new Promise(r => { const q = indexedDB.open('lumina-clinical'); q.onsuccess = () => r(q.result); });
      const all = await new Promise(r => { const q = d.transaction('k').objectStore('k').getAll(); q.onsuccess = () => r(q.result); });
      return all.map(v => v instanceof Uint8Array ? new TextDecoder('latin1').decode(v) : JSON.stringify(v)).join(' '); }""")
    assert not any(w in raw for w in ("Person", "Ceftriaxone", "sk-ant", "City Hospital", "JFIF")), "stored in clear"
    g.click("[data-a=home]")
    g.click("text=Settings")
    old = Document()                                          # a unit read from an earlier summary
    for x in ("DEPARTMENT OF SURGERY", "NAME: OLD PATIENT", "ADMITTING UNIT CHIEF: DR UNIT", "ADMITTING CONSULTANT: DR X/DR Y", "FOLLOW UP: REVIEW ON MONDAY"):
        old.add_paragraph(x)
    old.save(out / "old.docx")
    g.set_input_files("#uw", out / "old.docx")
    g.wait_for_selector("text=Taken from your file")
    assert g.input_value("[data-u=chief]") == "DR UNIT" and "OLD PATIENT" not in g.inner_html("dialog")
    g.screenshot(path=out / "p8.png")
    g.click("text=Save unit")
    g.wait_for_selector("text=Unit saved.")
    g.screenshot(path=out / "p9.png", full_page=True)
    assert "1 bed freed, a median of 0 min" in g.inner_text("#beds")
    print("score:", g.inner_text("#score"))
    g.click("text=Look up a short form")
    g.fill("#ab", "n.v.b.s")
    assert "normal vesicular breath sounds" in g.inner_text("#abo")
    with g.expect_download() as d:
        g.click("text=Save a backup file")
    d.value.save_as(out / "backup.json")
    cdp = ctx.new_cdp_session(g)                              # fingerprint unlock, with a pretend fingerprint reader
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {"protocol": "ctap2", "ctap2Version": "ctap2_1", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True, "isUserVerified": True, "hasPrf": True, "automaticPresenceSimulation": True}})
    g.click("text=Turn it on")
    g.fill("#bp", PW)
    g.click("text=Continue")
    g.wait_for_selector("text=Fingerprint or face unlock is on.", timeout=15000)
    g.click("[data-a=home]")
    g.click("text=Lock")
    g.click("text=Open with fingerprint or face")
    g.wait_for_selector("text=Signed off")
    g.set_input_files("#gal", out / "in1.jpg")                # the next case starts with the same department and doctors
    g.click("dialog #no")
    g.wait_for_selector("h2:text-is('Your cases')")
    assert g.locator(".cases li").count() == 2                # a case with no photo is not kept
    g.click("text=Settings")
    g.click("text=Erase everything on this device")
    g.fill("#er", "ERASE")
    g.click("dialog button:text-is('Erase')")
    g.wait_for_selector("button:text-is('Start')")
    g.set_input_files("#rf", out / "backup.json")
    g.fill("#rp", PW)
    g.click("button:text-is('Restore backup')")
    g.wait_for_selector("text=Signed off")
    ctx.set_offline(True)
    g.reload()
    g.wait_for_selector("button:text-is('Open')")
    ctx.set_offline(False)
    g.fill("#p", PW)                                          # the free Google reader
    g.click("button:text-is('Open')")
    g.click("text=Settings")
    g.fill("#da", "Ethics letter 12/2027")
    g.click("text=Save details")
    g.wait_for_selector("text=Saved.")
    assert not g.locator(".trial").count()
    g.fill("#kk", "AIza" + "bad" * 12)
    g.click("text=Save key")
    g.wait_for_selector("text=Google rejected the API key")
    g.fill("#kk", "AIza" + "test" * 9)
    g.click("text=Save key")
    g.wait_for_selector("text=The key works and is saved.", timeout=15000)
    g.wait_for_selector("text=Free AI reader: practice sheets only")
    g.screenshot(path=out / "p4.png")
    g.click("[data-a=home]")
    g.set_input_files("#cam", out / "in0.jpg")                # practice sheets go straight to reading
    g.click("text=Check the facts", timeout=60000)
    assert check_all(g) < 15
    assert "DEPARTMENT OF OBG" in g.inner_text(".paper")
    g.click("#d-team summary")
    g.click("[data-a=unit]")
    g.wait_for_selector(".paper >> text=DEPARTMENT OF SURGERY")
    g.wait_for_selector(".paper >> text=SIGNATURE OF UNIT CHIEF: DR UNIT")
    assert g.locator("[data-a=usual]:has-text('REVIEW ON MONDAY')").count() == 1
    print("after restore:", g.evaluate("document.documentElement.scrollWidth"))
    g.click("#d-more summary")
    with g.expect_download() as d:
        g.click("text=Download draft")
    d.value.save_as(out / "free.docx")
    head = Document(out / "free.docx").sections[0].header.paragraphs[0].text
    assert "PRACTICE" in head and "NOT CLEARED" in head, head
    g.click("[data-a=home]")                                  # the next page falls back to the smaller model and says so
    google.extend([("-", 0)] * 9)
    g.set_input_files("#cam", out / "blur.jpg")
    g.wait_for_selector("text=That photo looks blurred")
    g.wait_for_selector("text=Read by the smaller free model", timeout=60000)
    g.screenshot(path=out / "p10.png")
    print("google calls:", [x for x in google if x[1] or x[0] != "-"])
    cdp = ctx.new_cdp_session(g)
    print("install problems:", [e["errorId"] for e in cdp.send("Page.getInstallabilityErrors")["installabilityErrors"]])
    print("reader calls:", sorted({c[:2] for c in calls}), "second saw first's value:", any(c[2] for c in calls if c[1] == 3))
    print("width", g.evaluate("document.documentElement.scrollWidth"), "errors", errors)
