"""Drive the live UI once and screenshot it (smoke test)."""
import sys
from playwright.sync_api import sync_playwright
out = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    pg.goto("http://localhost:8787/")
    pg.wait_for_selector("#runBtn:not(.hidden)")
    pg.click("text=Check the notes on the scratch-data volume")
    pg.click("#runBtn")
    pg.wait_for_selector(".ev.answer", timeout=180000)
    pg.wait_for_timeout(800)
    pg.screenshot(path=out, full_page=True)
    print(pg.inner_text("#verdict"))
    b.close()
