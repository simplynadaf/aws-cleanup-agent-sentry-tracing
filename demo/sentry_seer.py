"""Ask Seer Agent about the prod delete and screenshot its answer (needs notes/sentry-auth.json)."""
import os
import sys
from playwright.sync_api import sync_playwright
ORG = os.environ["SENTRY_ORG_URL"]; TRACE = sys.argv[1]
Q = (f"In trace {TRACE}, why did my CloudJanitor agent delete the volume vol-0a12f6209fb0965a0, which is tagged env=prod? "
     "Which span shows the decision, and what instruction did it follow?")
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width": 1600, "height": 1000}, storage_state="notes/sentry-auth.json")
    pg = ctx.new_page()
    pg.goto(f"{ORG}/issues/?statsPeriod=6h", wait_until="domcontentloaded"); pg.wait_for_timeout(9000)
    pg.get_by_role("button", name="Ask Seer").first.click(); pg.wait_for_timeout(8000)
    ed = pg.locator("[placeholder='Ask Seer a question'], [aria-label='Ask Seer a question'], [data-placeholder='Ask Seer a question']").last
    ed.click(); pg.keyboard.type(Q, delay=5); pg.keyboard.press("Enter")
    last = ""
    for i in range(60):  # up to 5 min; stop when the answer stops changing
        pg.wait_for_timeout(5000)
        txt = pg.locator("body").inner_text()
        ans = txt.split(Q)[-1]
        if i > 8 and ans == last and "scratch" in ans.lower():
            break
        last = ans
    # scroll the Seer transcript to the conclusion
    pg.mouse.move(1350, 600); pg.mouse.wheel(0, 20000); pg.wait_for_timeout(1500)
    pg.mouse.move(5, 500)
    pg.screenshot(path="docs/screenshots/10-seer.png")
    print(txt.split(Q)[-1][-3000:])
    ctx.storage_state(path="notes/sentry-auth.json")
    b.close()
