"""Capture the Sentry screenshots used in the README and the DEV post.
Needs a saved Sentry login (storage state) at notes/sentry-auth.json (gitignored).

    /usr/bin/python3 demo/sentry_screens.py <prod_trace_id> <loop_trace_id> <conversation_search>
"""
import os
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

ORG = os.environ["SENTRY_ORG_URL"]
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
PROD_TRACE, LOOP_TRACE, CONV = sys.argv[1], sys.argv[2], sys.argv[3]
PERIOD = sys.argv[4] if len(sys.argv) > 4 else "6h"
ONLY = set(sys.argv[5].split(",")) if len(sys.argv) > 5 else None


def tidy(pg):
    for label in ("Got It", "Close"):
        try:
            b = pg.get_by_role("button", name=label, exact=True)
            for i in range(b.count()):
                if b.nth(i).is_visible():
                    b.nth(i).click(timeout=1500)
        except Exception:
            pass
    # close the Seer Agent side panel if it is open (its X sits just left of the title)
    try:
        t = pg.get_by_text("Seer Agent", exact=True).first
        if t.is_visible():
            bb = t.bounding_box(); pg.mouse.click(bb["x"] - 22, bb["y"] + bb["height"] / 2)
    except Exception:
        pass
    pg.mouse.move(5, 500)
    pg.wait_for_timeout(600)


def go(pg, path, wait=8000):
    pg.goto(ORG + path, wait_until="domcontentloaded")
    pg.wait_for_timeout(wait)
    tidy(pg)


def shot(pg, name):
    if ONLY and name not in ONLY:
        return
    pg.screenshot(path=str(OUT / f"{name}.png"))
    print("saved", name)


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1, storage_state="notes/sentry-auth.json")
    pg = ctx.new_page()

    if not ONLY or ONLY & {"01-explore-agents", "06-conversations"}:
        go(pg, f"/explore/agents/?statsPeriod={PERIOD}")
        shot(pg, "01-explore-agents")
        pg.mouse.wheel(0, 520); pg.wait_for_timeout(1200)
        shot(pg, "06-conversations")

    if not ONLY or "02-ai-agents-dashboard" in ONLY:
        go(pg, f"/dashboard/8360536/?statsPeriod={PERIOD}")
        shot(pg, "02-ai-agents-dashboard")

    if not ONLY or ONLY & {"03-trace-prod-delete", "04-trace-agent-activity"}:
        go(pg, f"/explore/traces/trace/{PROD_TRACE}/?statsPeriod={PERIOD}", 10000)
        shot(pg, "03-trace-prod-delete")
        try:
            pg.get_by_text("Agent Activity", exact=True).click(timeout=3000); pg.wait_for_timeout(4000); tidy(pg)
            shot(pg, "04-trace-agent-activity")
        except Exception as e:
            print("agent activity tab:", e)

    if not ONLY or "05-trace-loop" in ONLY:
        go(pg, f"/explore/traces/trace/{LOOP_TRACE}/?statsPeriod=24h", 14000)
        shot(pg, "05-trace-loop")

    if not ONLY or "07-conversation-detail" in ONLY:
        go(pg, f"/explore/agents/?statsPeriod={PERIOD}")
        try:
            pg.get_by_placeholder("Search by conversation ID, user, model, or message").fill(CONV)
            pg.keyboard.press("Enter"); pg.wait_for_timeout(5000)
            pg.locator("table tbody tr, [role=row]").filter(has_text=CONV).first.click(timeout=5000)
            pg.wait_for_timeout(6000); tidy(pg)
            shot(pg, "07-conversation-detail")
        except Exception as e:
            print("conversation detail:", e)

    if not ONLY or "08-issues" in ONLY:
        go(pg, f"/issues/?statsPeriod={PERIOD}")
        shot(pg, "08-issues")

    if not ONLY or "09-mcp-dashboard" in ONLY:
        go(pg, "/dashboards/")
        try:
            pg.get_by_role("link", name="MCP Overview", exact=True).first.click(timeout=5000)
            pg.wait_for_timeout(9000); tidy(pg)
            shot(pg, "09-mcp-dashboard")
        except Exception as e:
            print("mcp dashboard:", e)
    b.close()
