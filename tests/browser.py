"""Browser acceptance of the live app and portable demo."""
from pathlib import Path
from threading import Thread
import shutil
import tempfile
from playwright.sync_api import sync_playwright, expect
from explorer.service import server, seed, core, UI
from explorer.atlas import export


def inspect(page):
    expect(page.locator("#name")).to_have_text("orders")
    expect(page.locator(".bar")).to_have_count(4)
    page.select_option("#dim", "day")
    page.select_option("#measure", "records")
    page.click("#builder button")
    expect(page.locator(".bar")).to_have_count(15)
    page.fill("#filter", "Direct")
    page.click("#builder button")
    expect(page.locator(".bar")).to_have_count(15)
    with page.expect_download() as download:
        page.click("#csv")
    values = download.value.path().read_text().splitlines()
    assert values[0] == "day,records" and sum(int(row.split(",")[1]) for row in values[1:]) == 1123
    page.click("button:has-text('support')")
    expect(page.locator("#warning")).to_contain_text("freshness")
    page.click("summary >> nth=0")
    expect(page.locator("details pre").first).to_contain_text("SHA-256")
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1260, "height": 980})


with tempfile.TemporaryDirectory() as work, core.connect(":memory:") as db, sync_playwright() as pw:
    seed(db)
    with server(db, 0) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome"))
        page = browser.new_page(viewport={"width": 1260, "height": 980})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{http.server_port}")
        inspect(page)
        page.click("#open")
        page.set_input_files("#file", UI/"sample.csv")
        page.click("#upload .primary")
        expect(page.locator("#name")).to_have_text("sample_orders")
        expect(page.locator(".bar")).to_have_count(3)
        page.on("dialog", lambda d: d.accept("Saved group"))
        page.click("#save")
        expect(page.locator("#views")).to_contain_text("Saved group")
        page.reload()
        page.click("button:has-text('sample_orders')")
        page.click("button:has-text('Saved group')")
        page.click("#open")
        page.fill("#expected", "9")
        page.set_input_files("#file", UI/"sample.csv")
        page.click("#upload .primary")
        expect(page.locator("#feedback")).to_contain_text("volume")
        page.click("#cancel")
        expect(page.locator("#warning")).to_contain_text("volume")
        expect(page.locator(".bar")).to_have_count(3)
        # Exercise simultaneous retries on a new product against the live threaded server.
        from concurrent.futures import ThreadPoolExecutor
        import json
        from urllib.request import Request, urlopen
        payload = dict(name="parallel", owner="Ops", expected=4, as_of="2026-06-29T12:00:00Z",
                       csv=(UI/"sample.csv").read_text())
        def send(_):
            req = Request(f"http://127.0.0.1:{http.server_port}/publish",
                          data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=15) as result:
                return json.load(result)
        with ThreadPoolExecutor(4) as pool:
            receipts = list(pool.map(send, range(8)))
        assert [x["state"] for x in receipts].count("published") == 1
        assert [x["state"] for x in receipts].count("replay") == 7
        assert len({x["active"] for x in receipts}) == 1
        print("CONCURRENCY PASS: 1 publication, 7 replays")
        http.shutdown()
        target = Path(work)/"demo.html"
        export(target)
        page.context.set_offline(True)
        page.goto(target.as_uri())
        expect(page.locator("#open")).to_be_hidden()
        inspect(page)
        assert not errors, errors
        browser.close()
        print("BROWSER PASS: CSV publish, query, save, export, blocked refresh, lineage, mobile and offline")
