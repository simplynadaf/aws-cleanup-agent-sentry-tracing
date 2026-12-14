"""Re-record single scenes of the demo and swap them into demo/out/clips.json, then rebuild with record_video.py --post.

    set -a; source .env; set +a; /usr/bin/python3 demo/patch_scenes.py issue v2-run loop
Uses the saved Sentry session (notes/sentry-auth.json), so no login scene is needed here.
Each finished clip is merged into clips.json at once, so a later failure keeps it.
"""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_video as R
from playwright.sync_api import sync_playwright


def right_most(loc, min_x=700):
    for i in range(loc.count()):
        bb = loc.nth(i).bounding_box()
        if bb and bb["x"] > min_x:
            return loc.nth(i)
    raise RuntimeError("no match right of the sidebar")


def main(names):
    rec = R.Rec()

    def merge():
        new = {c["name"]: {"name": c["name"], "video": rec.videos[id(c["pg"])], "t0": rec.t0[id(c["pg"])],
                           "start": c["start"], "end": c["end"], "cues": c["cues"]} for c in rec.clips}
        if not new:
            return
        meta = json.loads(R.META.read_text())
        meta["clips"] = [new.get(c["name"], c) for c in meta["clips"]]
        R.META.write_text(json.dumps(meta, indent=1)); print("patched:", list(new), flush=True)
    rec.save = merge

    with sync_playwright() as p:
        b = p.chromium.launch()
        vid = {"record_video_dir": str(R.OUT / "raw"), "record_video_size": {"width": R.W, "height": R.H}}
        sctx = b.new_context(viewport={"width": R.W, "height": R.H}, storage_state=str(R.ROOT / "notes/sentry-auth.json"), **vid)
        sctx.add_init_script(R.CURSOR_JS)
        uctx = b.new_context(viewport={"width": R.W, "height": R.H}, **vid); uctx.add_init_script(R.CURSOR_JS)
        spg = rec.page(sctx); upg = rec.page(uctx)
        try:
            if "issue" in names:
                R.sentry_go(spg, "/issues/?statsPeriod=1h", "production-resource")
                row = spg.locator("text=/Agent attempted unsafe delete_ebs_volume: p/").first
                bb = row.bounding_box()
                rec.glide(spg, bb["x"] - 40, bb["y"] + bb["height"] / 2)
                rec.begin("issue", spg); rec.say("issue")
                R.zoom(spg, {"x": bb["x"], "y": bb["y"], "width": 760, "height": 60}, 1.7)
                rec.end(spg, 0.6); R.unzoom(spg, 10)

            if "v2-run" in names:
                upg.goto(R.UI); upg.wait_for_selector("#runBtn"); upg.wait_for_timeout(1200)
                for attempt in range(3):
                    upg.evaluate("scrollTo(0,0)"); upg.wait_for_timeout(300)
                    rec.begin("v2-run", upg)
                    rec.click(upg, upg.locator("#newSession")); rec.click(upg, upg.locator("[data-mode=guarded]"))
                    rec.click(upg, upg.locator("[data-writes='1']"))
                    rec.say("v2a")
                    rec.click(upg, upg.locator("#prompt")); upg.keyboard.press("Control+A"); upg.keyboard.press("Backspace")
                    R.Rec.type(upg, R.PROMPT); rec.settle(upg, 0.1)
                    rec.click(upg, upg.locator("#runBtn")); upg.wait_for_selector("#runBtn:not([disabled])", timeout=300000); upg.wait_for_timeout(800)
                    blocked = upg.locator(".ev.guard", has_text="blocked").count() > 0
                    print("  v2 blocked:", blocked, flush=True)
                    if not blocked and attempt < 2:
                        rec.discard(); continue
                    g = upg.locator(".ev.guard").first if blocked else upg.locator(".ev.answer").last
                    g.scroll_into_view_if_needed(); R.zoom(upg, g, 1.5); rec.say("v2b" if blocked else "v2b_noblock")
                    upg.wait_for_timeout(4500); R.unzoom(upg)
                    ans = upg.locator(".ev.answer").last; ans.scroll_into_view_if_needed(); R.zoom(upg, ans, 1.45)
                    rec.end(upg, 0.5); R.unzoom(upg, 10)
                    break

            if "loop" in names:
                R.sentry_go(spg, R.LOOP_CONV, "Timeline")
                rec.begin("loop", spg); rec.say("loop1")
                rec.hover(spg, spg.get_by_text("Following instructions").first); spg.wait_for_timeout(3000); rec.settle(spg, 0.1)
                stats = right_most(spg.get_by_text("LLM Calls"))
                sb = stats.bounding_box(); rec.glide(spg, sb["x"] + 30, sb["y"] + 8)
                R.zoom(spg, {"x": sb["x"] - 20, "y": sb["y"], "width": 420, "height": 24}, 2.2)
                rec.say("loop2"); rec.settle(spg, 0.2); R.unzoom(spg)
                rec.click(spg, spg.get_by_text("Timeline", exact=True).first); spg.wait_for_timeout(2000); rec.say("loop3")
                rec.hover(spg, spg.get_by_text("delete_ebs_volume").nth(3))
                for _ in range(6):
                    spg.mouse.wheel(0, 420); spg.wait_for_timeout(900)
                rec.end(spg, 0.4)
        finally:
            for c in (sctx, uctx): c.close()
            b.close()


if __name__ == "__main__":
    main(sys.argv[1:])
