"""Use the installed ANVAYA through its own window, as a person would (GitHub's Windows build runs this).

The window must have been started with WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222.
"""
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket
from playwright.sync_api import sync_playwright

SELECT = """word => { const p = [...document.querySelectorAll('.page [data-pid]')].find(p => p.textContent.includes(word));
  const w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT); let t; while ((t = w.nextNode()) && !t.data.includes(word));
  const r = document.createRange(), i = t.data.indexOf(word); r.setStart(t, i); r.setEnd(t, i + word.length);
  const s = getSelection(); s.removeAllRanges(); s.addRange(r); p.dispatchEvent(new MouseEvent('mouseup', { bubbles: true })); }"""


def download() -> None:
    """Without Playwright, which would catch the file itself."""
    target = next(t for t in json.load(urllib.request.urlopen("http://127.0.0.1:9222/json")) if t["type"] == "page")
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], suppress_origin=True)
    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"userGesture": True, "expression": "[...document.querySelectorAll('button')].find(b => b.textContent.includes('(CSV)')).click()"}}))
    print("pressed:", "exceptionDetails" not in ws.recv())
    folder = Path.home() / "Downloads"
    for _ in range(30):
        time.sleep(0.5)
        got = list(folder.glob("anvaya_search*.csv"))
        if got:
            print("download:", got[0].name, got[0].stat().st_size, "bytes")
            return
    raise SystemExit(f"The download did not arrive. In {folder}: {[f.name for f in folder.glob('*')]}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    pictures = Path("check")
    pictures.mkdir(exist_ok=True)
    text = Path(tempfile.mkdtemp()) / "nodi.md"
    text.write_text("# নদীর গল্প\n\nইছামতী ধীরে ধীরে বয়ে যায়। মাঝি ঘরে ফিরল।\n\nওপারে ইছামতী চুপ।\n", encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        page = browser.contexts[0].pages[0]
        page.set_default_timeout(30000)
        faults = []
        page.on("pageerror", lambda e: faults.append(str(e)))
        try:
            page.get_by_role("heading", name="Library and import").wait_for()
            print("window:", page.evaluate("navigator.userAgent.split(' ').pop()"), page.evaluate("innerWidth + ' x ' + innerHeight"))
            page.locator("input[type=file]").set_input_files(str(text))
            page.get_by_role("button", name="Save 1 text(s)").click()
            page.get_by_role("button", name="নদীর গল্প", exact=True).click()
            page.locator(".page").wait_for()
            print("reader:", page.locator(".page p").first.inner_text())
            page.evaluate("document.fonts.ready.then(() => 1)")
            print("Bengali font:", page.evaluate("document.fonts.check(\"16px 'Noto Serif Bengali'\", 'ক')"))
            page.evaluate(SELECT, "ইছামতী")
            page.get_by_role("button", name="Mark", exact=True).wait_for()
            page.locator(".panel select").last.select_option(label="Place")
            page.get_by_role("button", name="Mark", exact=True).click()
            page.locator(".m.e").nth(1).wait_for()
            print("marked places:", page.locator(".m.e").count())
            page.screenshot(path=pictures / "reader.png")

            page.locator("nav button", has_text="Search").click()
            page.get_by_label("Word or phrase").fill("ইছামতী")
            page.keyboard.press("Enter")
            page.locator("li button").first.wait_for()
            page.locator("nav button", has_text="Entities").click()
            old = page.frame_locator("iframe")
            old.locator("h1").first.wait_for(timeout=90000)
            print("earlier page in the window:", old.locator("h1").first.inner_text())
            page.wait_for_timeout(2500)
            page.screenshot(path=pictures / "entities.png")
            page.locator("nav button", has_text="Search").click()
            page.get_by_label("Word or phrase").fill("ইছামতী")
            page.keyboard.press("Enter")
            page.get_by_role("button", name="Download all places (CSV)").wait_for()
            assert not faults, faults
        except Exception:
            page.screenshot(path=pictures / "failed.png")
            print("faults:", faults)
            print(page.locator("body").inner_text()[:1500])
            raise
    download()
    return 0


if __name__ == "__main__":
    sys.exit(main())
