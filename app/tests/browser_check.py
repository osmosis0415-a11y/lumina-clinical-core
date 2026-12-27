"""Phone-sized run through the whole app. Needs Playwright and browser_server.py running."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

out, PW, URL = Path(sys.argv[1]), "correct horse 42", "http://localhost:8123/"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_check_steps import check_all   # noqa: E402
from conftest import photo   # noqa: E402

files = []
for i in range(2):
    files.append(out / f"in{i}.jpg")
    files[-1].write_bytes(photo(f"page {i}"))
if __name__ == "__main__":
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
      r.set_input_files("#gal", files)                                # two photos make a new case by themselves
      for n in (1, 2):
          r.wait_for_selector(f"text=Photo {n} of 2: hide names")
          box = r.locator("canvas").bounding_box()
          r.mouse.move(box["x"] + 20, box["y"] + 115)
          r.mouse.down()
          r.mouse.move(box["x"] + 150, box["y"] + 150)
          r.mouse.up()
          r.click("dialog #ok")
      r.click("text=Check the facts", timeout=30000)
      taps = check_all(r, out / "a2.png")
      print("taps to check", taps)
      r.wait_for_selector(".paper")
      r.click("nav >> text=Summary")
      r.fill("[data-id=name]", "Test <b>Person</b>")
      r.fill("[data-id=ipno]", "IP 77")
      r.click("[data-id=dept]")
      r.fill("[data-id=dept]", "Medicine")
      r.keyboard.press("Tab")
      r.wait_for_timeout(500)
      r.fill("[data-id=dept]", "General Medicine")
      r.locator("nav >> text=Check").scroll_into_view_if_needed()
      tab = r.locator("nav >> text=Check").bounding_box()              # a slow tap straight after typing must still work
      r.mouse.move(tab["x"] + 20, tab["y"] + 10)
      r.mouse.down()
      r.wait_for_timeout(700)
      r.mouse.up()
      r.wait_for_selector("text=Everything is checked")
      r.click("nav >> text=Summary")
      r.wait_for_selector(".paper >> text=DEPARTMENT OF GENERAL MEDICINE")
      r.click("#d-course summary")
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
