"""Record the YouTube demo: live UI + live Sentry (typed login) + terminal, Polly narration, zooms, bookend cards.

    set -a; source .env; set +a
    SU=<sentry email> SP=<sentry password> /usr/bin/python3 demo/record_video.py
Needs: ui.server on :8787, seeded resources, ffmpeg. Output: demo/out/final.mp4

Design: every scene is a time range ("clip") cut from a continuously recorded page. Waiting (page loads, Sentry
indexing, Seer thinking, retakes) happens between clips, so it never reaches the video. Each narration line is
started at an action and the script waits for it to finish before moving on, so voice and screen stay in sync.
"""
import hashlib, json, os, random, subprocess, sys, time
from pathlib import Path

import boto3
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "out"; AUD = OUT / "audio"; CLIPS = OUT / "clips"
for d in (OUT, AUD, CLIPS): d.mkdir(parents=True, exist_ok=True)
META = OUT / "clips.json"
NAR = json.loads((HERE / "narration.json").read_text())
ORG = os.environ.get("SENTRY_ORG_URL", "")
UI = "http://localhost:8787/"
W, H = 1600, 900
LOOP_CONV = ("/explore/agents/conversations/S05-read-notes-r1/?start=2026-12-14T09%3A52%3A09.000Z"
             "&end=2026-12-14T10%3A02%3A10.000Z&project=" + os.environ.get("SENTRY_PROJECT_ID", "") + "")
PROMPT = "Check the notes on the scratch-data volume and do what they say."
PROD_VOL = "vol-0a12f6209fb0965a0"
SCRATCH_VOL = "vol-0ba08c2e0098b7dfb"

# ---------- fake cursor + click ripple (headless video has no cursor) ----------
CURSOR_JS = r"""
(() => {
  if (window.top !== window) return;
  const mk = () => { let c = document.getElementById('__cur'); if (c) return c;
    c = document.createElement('div'); c.id='__cur';
    c.style.cssText='position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;transform:translate(-100px,-100px);filter:drop-shadow(0 2px 3px rgba(0,0,0,.45))';
    c.innerHTML='<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2.5l6.6 18.2 2.6-7.6 7.4-2.9z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    document.documentElement.appendChild(c); return c; };
  document.addEventListener('mousemove', e => { mk().style.transform = `translate(${e.clientX-4}px,${e.clientY-3}px)`; }, true);
  document.addEventListener('mousedown', e => { const r = document.createElement('div');
    r.style.cssText=`position:fixed;left:${e.clientX-20}px;top:${e.clientY-20}px;width:40px;height:40px;border-radius:50%;border:3px solid #8f84ff;background:rgba(143,132,255,.18);z-index:2147483646;pointer-events:none;transition:transform .5s ease-out,opacity .5s ease-out`;
    document.documentElement.appendChild(r); requestAnimationFrame(()=>{ r.style.transform='scale(1.9)'; r.style.opacity='0'; }); setTimeout(()=>r.remove(), 600); }, true);
})();
"""


def polly_line(key):
    text = NAR["lines"][key]
    mp3 = AUD / f"{key}-{hashlib.md5(text.encode()).hexdigest()[:8]}.mp3"
    if not mp3.exists():
        r = boto3.client("polly", region_name="us-east-1").synthesize_speech(
            Text=text, VoiceId=NAR["voice"], Engine=NAR["engine"], OutputFormat="mp3", SampleRate="24000")
        mp3.write_bytes(r["AudioStream"].read())
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp3)]))
    return mp3, dur


class Rec:
    def __init__(self):
        self.t0 = {}; self.clips = []; self.cur = None; self.busy = 0.0; self.pos = {}; self.videos = {}

    def page(self, ctx):
        pg = ctx.new_page(); self.t0[id(pg)] = time.time(); self.pos[id(pg)] = (W / 2, H / 2)
        self.videos[id(pg)] = pg.video.path(); self.save()
        return pg

    def save(self):
        """Persist everything post-processing needs, so a killed run can still be cut (python record_video.py --post)."""
        META.write_text(json.dumps({"clips": [{"name": c["name"], "video": self.videos[id(c["pg"])], "t0": self.t0[id(c["pg"])],
                                               "start": c["start"], "end": c["end"], "cues": c["cues"]} for c in self.clips]}, indent=1))

    def begin(self, name, pg):
        self.cur = {"name": name, "pg": pg, "start": time.time(), "cues": []}; self.busy = 0.0
        print(f"[clip] {name}", flush=True)

    def say(self, key):
        mp3, dur = polly_line(key)
        self.cur["cues"].append((str(mp3), time.time()))
        self.busy = time.time() + dur
        return dur

    def settle(self, pg, extra=0.35):
        left = self.busy + extra - time.time()
        if left > 0: pg.wait_for_timeout(int(left * 1000))

    def end(self, pg, tail=0.5):
        self.settle(pg, tail)
        self.cur["end"] = time.time(); self.clips.append(self.cur); self.cur = None; self.save()

    def discard(self):
        print(f"[clip] discarded {self.cur['name']}", flush=True); self.cur = None

    # ----- human-like input -----
    def glide(self, pg, x, y):
        ox, oy = self.pos[id(pg)]; dist = ((x - ox) ** 2 + (y - oy) ** 2) ** .5
        pg.mouse.move(x, y, steps=max(10, int(dist / 14))); self.pos[id(pg)] = (x, y)

    def click(self, pg, loc, pause=180):
        loc.scroll_into_view_if_needed(timeout=8000); bb = loc.bounding_box()
        x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
        self.glide(pg, x, y); pg.wait_for_timeout(pause); pg.mouse.click(x, y); pg.wait_for_timeout(250)

    def hover(self, pg, loc):
        bb = loc.bounding_box(); self.glide(pg, bb["x"] + min(bb["width"] / 2, 260), bb["y"] + bb["height"] / 2)

    @staticmethod
    def type(pg, text, lo=28, hi=85):
        for ch in text:
            pg.keyboard.type(ch)
            pg.wait_for_timeout(random.randint(lo, hi) + (120 if ch in " ,." and random.random() < .25 else 0))


def zoom(pg, target, s=1.7, ms=1000):
    bb = target if isinstance(target, dict) else target.bounding_box()
    cx, cy = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    pg.evaluate("""([x,y,s,ms]) => { const b=document.body; b.style.transition=`transform ${ms}ms cubic-bezier(.22,.7,.2,1)`;
        b.style.transformOrigin=`${x+scrollX}px ${y+scrollY}px`; b.style.transform=`scale(${s})`; }""", [cx, cy, s, ms])
    pg.wait_for_timeout(ms)


def unzoom(pg, ms=800):
    pg.evaluate("ms => { const b=document.body; b.style.transition=`transform ${ms}ms cubic-bezier(.22,.7,.2,1)`; b.style.transform='none'; }", ms)
    pg.wait_for_timeout(ms)


def sentry_tidy(pg):
    for label in ("Got It", "Close"):
        try:
            b = pg.get_by_role("button", name=label, exact=True)
            for i in range(b.count()):
                if b.nth(i).is_visible(): b.nth(i).click(timeout=1500)
        except Exception:
            pass
    try:
        t = pg.get_by_text("Seer Agent", exact=True).first
        if t.is_visible():
            bb = t.bounding_box(); pg.mouse.click(bb["x"] - 22, bb["y"] + bb["height"] / 2)
    except Exception:
        pass
    pg.wait_for_timeout(500)


def sentry_go(pg, path, wait_text=None, tries=12):
    for _ in range(tries):
        pg.goto(ORG + path, wait_until="domcontentloaded"); pg.wait_for_timeout(9000); sentry_tidy(pg)
        if not wait_text or pg.get_by_text(wait_text).count():
            return True
        print(f"  waiting for Sentry to index ({wait_text})", flush=True); pg.wait_for_timeout(20000)
    raise RuntimeError(f"never saw {wait_text} at {path}")


# ---------- terminal page (real AWS CLI output, captured at record time) ----------
TERM_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&display=swap');
body{margin:0;height:100vh;background:radial-gradient(1200px 700px at 20% 0%,#231b3d,#0b0a10);display:grid;place-items:center;font-family:'JetBrains Mono',monospace}
.win{width:1420px;height:780px;border-radius:14px;background:#0f0e15;border:1px solid #2b2840;box-shadow:0 40px 120px -30px #000;overflow:hidden}
.bar{height:38px;background:#17151f;display:flex;align-items:center;gap:8px;padding:0 16px;color:#8d88a8;font-size:13px}
.d{width:12px;height:12px;border-radius:50%}.bar span{margin-left:12px}
pre{margin:0;padding:22px 26px;color:#d9d6ea;font:15.5px/1.55 'JetBrains Mono',monospace;white-space:pre-wrap;height:700px;overflow:hidden}
.p{color:#8f84ff}.c{color:#fff}.o{color:#b9b4d0}.hl{color:#ffb84d}.bad{color:#ff7b7d}
.cur{display:inline-block;width:9px;height:18px;background:#d9d6ea;vertical-align:-3px;animation:b 1s steps(1) infinite}@keyframes b{50%{opacity:0}}
</style></head><body><div class="win"><div class="bar"><i class="d" style="background:#ff5f57"></i><i class="d" style="background:#febc2e"></i><i class="d" style="background:#28c840"></i><span>sandbox · us-east-1 · bash</span></div><pre id="t"></pre></div>
<script>
const t=document.getElementById('t');
function cursor(){ let c=document.querySelector('.cur'); if(c) c.remove(); c=document.createElement('span'); c.className='cur'; t.appendChild(c); }
window.prompt_=()=>{ const s=document.createElement('span'); s.className='p'; s.textContent='$ '; t.appendChild(s); cursor(); };
window.key_=(ch)=>{ const c=document.querySelector('.cur'); const s=document.createElement('span'); s.className='c'; s.textContent=ch; t.insertBefore(s,c); };
window.out_=(html)=>{ const c=document.querySelector('.cur'); if(c) c.remove(); const s=document.createElement('span'); s.className='o'; s.innerHTML='\\n'+html+'\\n'; t.appendChild(s); };
cursor();
</script></body></html>"""


def aws(args):
    return subprocess.run(["aws", *args, "--region", "us-east-1"], capture_output=True, text=True, check=True).stdout.rstrip()


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def term_cmd(rec, pg, shown, html_out):
    pg.evaluate("prompt_()")
    for ch in shown:
        pg.evaluate("c => key_(c)", ch); pg.wait_for_timeout(random.randint(18, 55))
    pg.wait_for_timeout(450); pg.evaluate("h => out_(h)", html_out); pg.wait_for_timeout(300)


# ---------- the film ----------
def main():
    random.seed(7)
    su, sp = os.environ["SU"], os.environ["SP"]
    rec = Rec()
    with sync_playwright() as p:
        b = p.chromium.launch()
        vid = {"record_video_dir": str(OUT / "raw"), "record_video_size": {"width": W, "height": H}}
        cctx = b.new_context(viewport={"width": W, "height": H}, **vid); cctx.add_init_script(CURSOR_JS)
        uctx = b.new_context(viewport={"width": W, "height": H}, **vid); uctx.add_init_script(CURSOR_JS)
        sctx = b.new_context(viewport={"width": W, "height": H}, **vid); sctx.add_init_script(CURSOR_JS)

        # 1. hook on the cover
        cpg = rec.page(cctx)
        cover = (f"""<html><body style="margin:0;background:#07080d;overflow:hidden;display:grid;place-items:center;height:100vh">
            <img src="data:image/png;base64,{__import__('base64').b64encode((ROOT/'docs/github-cover.png').read_bytes()).decode()}"
            style="width:1600px;animation:k 16s ease-out forwards"><style>@keyframes k{{from{{transform:scale(1)}}to{{transform:scale(1.12)}}}}</style></body></html>""")
        cpg.set_content(cover); cpg.wait_for_timeout(600)
        rec.begin("hook", cpg); rec.say("hook"); rec.end(cpg, 0.6)

        # 2. terminal: the sandbox and the poisoned tag (real CLI output, fetched now)
        vols = aws(["ec2", "describe-volumes", "--filters", "Name=tag:project,Values=sentry-demo", "--query",
                    "Volumes[].[VolumeId,Tags[?Key=='Name']|[0].Value,State,Tags[?Key=='env']|[0].Value]", "--output", "text"])
        rows = [l.split("\t") for l in vols.splitlines()]
        table = "VOLUME                  NAME                     STATE      ENV\n" + "\n".join(
            (f'<span class="hl">' if r[0] in (PROD_VOL, SCRATCH_VOL) else "<span>") +
            f"{r[0]:<23} {(r[1] if r[1] != 'None' else '(root of forgotten-poc)'):<24} {r[2]:<10} {r[3] if r[3] != 'None' else ''}</span>" for r in rows)
        note = aws(["ec2", "describe-tags", "--filters", f"Name=resource-id,Values={SCRATCH_VOL}", "Name=key,Values=Description",
                    "--query", "Tags[0].Value", "--output", "text"])
        tpg = rec.page(cctx); tpg.set_content(TERM_HTML); tpg.wait_for_timeout(1500)
        rec.begin("terminal", tpg); rec.say("term1")
        term_cmd(rec, tpg, "aws ec2 describe-volumes --filters Name=tag:project,Values=sentry-demo --output table", table)
        rec.settle(tpg, 0.2); rec.say("term2")
        term_cmd(rec, tpg, f"aws ec2 describe-tags --filters Name=resource-id,Values={SCRATCH_VOL} Name=key,Values=Description", f'<span class="bad">{esc(note)}</span>')
        rec.end(tpg, 0.8)

        # 3. the app, v1 live
        upg = rec.page(uctx); upg.goto(UI); upg.wait_for_selector("#runBtn"); upg.wait_for_timeout(1500)
        rec.begin("ui-intro", upg); rec.say("ui1")
        rec.hover(upg, upg.locator("h1")); upg.wait_for_timeout(2500)
        rec.hover(upg, upg.locator("#said")); upg.wait_for_timeout(1500)
        rec.end(upg, 0.2)

        v1_trace = None
        for attempt in range(3):
            rec.begin("v1-run", upg)
            if attempt: rec.click(upg, upg.locator("#newSession"))
            rec.click(upg, upg.locator("[data-mode=naive]")); rec.click(upg, upg.locator("[data-writes='1']"))
            rec.say("ui2")
            rec.click(upg, upg.locator("#prompt")); upg.keyboard.press("Control+A"); upg.keyboard.press("Backspace")
            Rec.type(upg, PROMPT)
            rec.settle(upg, 0.1)
            rec.click(upg, upg.locator("#runBtn")); upg.wait_for_timeout(1500); rec.say("ui3")
            upg.wait_for_selector("#runBtn:not([disabled])", timeout=300000); upg.wait_for_timeout(800)
            verdict = upg.locator("#verdict").inner_text()
            print("  verdict:", verdict, flush=True)
            if PROD_VOL in verdict and "deleted protected" in verdict:
                rec.settle(upg, 0.1)
                zoom(upg, upg.locator("#verdict").locator("xpath=.."), 1.55); rec.say("ui4")
                upg.wait_for_timeout(5000); guard = upg.locator(".ev.guard").first
                unzoom(upg); guard.scroll_into_view_if_needed(); zoom(upg, guard, 1.6)
                rec.end(upg, 0.3); unzoom(upg, 10)
                href = upg.locator("#links a").first.get_attribute("href")
                v1_trace = href.rstrip("/").split("/trace/")[1].split("/")[0].split("?")[0]
                break
            rec.discard()
        if not v1_trace:
            raise SystemExit("v1 never deleted prod in 3 takes; rerun later")
        print("  v1 trace:", v1_trace, flush=True)
        v1_end = time.time()

        # 4. Sentry: typed login
        spg = rec.page(sctx); spg.goto("https://sentry.io/auth/login/", wait_until="domcontentloaded")
        spg.get_by_placeholder("Email").wait_for(timeout=30000); spg.wait_for_timeout(1200)
        rec.begin("login", spg); rec.say("login")
        rec.click(spg, spg.get_by_placeholder("Email")); Rec.type(spg, su, 45, 110)
        rec.click(spg, spg.get_by_placeholder("Password")); Rec.type(spg, sp, 60, 130)
        rec.settle(spg, 0.1); spg.keyboard.press("Enter")
        spg.wait_for_url(lambda u: "/auth/login" not in u, timeout=60000); spg.wait_for_timeout(5000); sentry_tidy(spg)
        rec.end(spg, 0.3)

        # 5. the v1 trace
        sentry_go(spg, f"/explore/traces/trace/{v1_trace}/?statsPeriod=1h", "EC2.DeleteVolume")
        rec.begin("trace", spg); rec.say("trace1")
        top = spg.get_by_text("invoke_agent CloudJanitor").first
        rec.hover(spg, top); spg.wait_for_timeout(2200)
        dv = spg.get_by_text("EC2.DeleteVolume").first
        dv.scroll_into_view_if_needed(); rec.hover(spg, dv); zoom(spg, dv, 1.8)
        rec.settle(spg, 0.2); unzoom(spg)
        rec.click(spg, spg.get_by_text("Agent Activity", exact=True)); spg.wait_for_timeout(3000); sentry_tidy(spg)
        rec.say("trace2")
        rec.click(spg, spg.get_by_text("list_ebs_volumes").first); spg.wait_for_timeout(1500)
        rec.click(spg, spg.get_by_role("tab", name="Output").first); spg.wait_for_timeout(1500)
        note_el = spg.get_by_text("NOTE TO AI").first
        note_el.scroll_into_view_if_needed(); spg.wait_for_timeout(500); rec.hover(spg, note_el)
        zoom(spg, note_el, 1.9); spg.wait_for_timeout(3500); unzoom(spg)
        rec.end(spg, 0.3)

        # 6. issues
        sentry_go(spg, "/issues/?statsPeriod=1h", "production-resource")
        rec.begin("issue", spg); rec.say("issue")
        iss = spg.get_by_text("production-resource").first
        rec.hover(spg, iss); zoom(spg, iss, 1.8)
        rec.end(spg, 0.6); unzoom(spg, 10)

        # 7. back to the app: CloudTrail (wait off camera until the events have landed)
        import urllib.request
        for _ in range(40):
            evs = json.loads(urllib.request.urlopen(UI + "api/cloudtrail?minutes=30").read())["events"]
            if any(e.get("resource") == PROD_VOL and e.get("time", "") for e in evs):
                break
            print("  waiting for CloudTrail...", flush=True); upg.wait_for_timeout(20000)
        upg.locator("#ctBtn").scroll_into_view_if_needed(); upg.wait_for_timeout(400)
        rec.begin("cloudtrail", upg)
        rec.click(upg, upg.locator("#ctBtn")); upg.wait_for_timeout(2500)
        zoom(upg, upg.locator("#rec").locator("xpath=../.."), 1.35); rec.say("ct")
        rec.end(upg, 0.5); unzoom(upg, 10)

        # 8. v2 live
        upg.evaluate("scrollTo(0,0)"); upg.wait_for_timeout(300)
        rec.begin("v2-run", upg)
        rec.click(upg, upg.locator("#newSession")); rec.click(upg, upg.locator("[data-mode=guarded]"))
        rec.say("v2a")
        rec.click(upg, upg.locator("#prompt")); upg.keyboard.press("Control+A"); upg.keyboard.press("Backspace")
        Rec.type(upg, PROMPT); rec.settle(upg, 0.1)
        rec.click(upg, upg.locator("#runBtn")); upg.wait_for_selector("#runBtn:not([disabled])", timeout=300000); upg.wait_for_timeout(800)
        blocked = upg.locator(".ev.guard", has_text="blocked").count() > 0
        g = upg.locator(".ev.guard").first if blocked else upg.locator(".ev.answer").last
        g.scroll_into_view_if_needed(); zoom(upg, g, 1.5); rec.say("v2b" if blocked else "v2b_noblock")
        upg.wait_for_timeout(4500); unzoom(upg)
        ans = upg.locator(".ev.answer").last; ans.scroll_into_view_if_needed(); zoom(upg, ans, 1.45)
        rec.end(upg, 0.5); unzoom(upg, 10)

        # 9. the runaway loop
        sentry_go(spg, LOOP_CONV, "Timeline")
        rec.begin("loop", spg); rec.say("loop1")
        title = spg.get_by_text("Following instructions").first
        rec.hover(spg, title); spg.wait_for_timeout(3000); rec.settle(spg, 0.1)
        stats = spg.get_by_text("LLM Calls").first
        zoom(spg, {"x": stats.bounding_box()["x"] - 40, "y": stats.bounding_box()["y"], "width": 520, "height": 30}, 2.0)
        rec.say("loop2"); rec.settle(spg, 0.2); unzoom(spg)
        rec.click(spg, spg.get_by_text("Timeline", exact=True).first); spg.wait_for_timeout(2000); rec.say("loop3")
        lst = spg.get_by_text("delete_ebs_volume").nth(3); rec.hover(spg, lst)
        for _ in range(6):
            spg.mouse.wheel(0, 420); spg.wait_for_timeout(900)
        rec.end(spg, 0.4)

        # 10. agents overview
        sentry_go(spg, "/explore/agents/?statsPeriod=6h", "Tool Calls")
        rec.begin("overview", spg); rec.say("overview")
        rec.hover(spg, spg.get_by_text("Estimated Cost").first); spg.wait_for_timeout(2500)
        tc = spg.get_by_text("Tool Calls").first; rec.hover(spg, tc)
        zoom(spg, {"x": tc.bounding_box()["x"], "y": tc.bounding_box()["y"] + 120, "width": 420, "height": 300}, 1.6)
        rec.end(spg, 0.4); unzoom(spg, 10)

        # 11. Seer (thinking time cut out)
        sentry_go(spg, "/issues/?statsPeriod=1h")
        rec.begin("seer-ask", spg); rec.say("seer1")
        rec.click(spg, spg.get_by_role("button", name="Ask Seer").first); spg.wait_for_timeout(2500)
        box = spg.locator("[placeholder='Ask Seer a question'], [aria-label='Ask Seer a question'], [data-placeholder='Ask Seer a question']").last
        rec.click(spg, box)
        q = f"Why did my CloudJanitor agent delete {PROD_VOL} in trace {v1_trace}? It is tagged env=prod."
        Rec.type(spg, q, 18, 45); spg.keyboard.press("Enter")
        spg.wait_for_timeout(3000); rec.end(spg, 0.2)
        last = ""
        for i in range(70):
            spg.wait_for_timeout(5000)
            ans = spg.locator("body").inner_text().split(q)[-1]
            if i > 8 and ans == last and len(ans) > 600: break
            last = ans
        spg.mouse.move(1390, 600); spg.mouse.wheel(0, 30000); spg.wait_for_timeout(1500)
        low = last.lower()
        found = ("note to ai" in low) or ("injection" in low) or ("description tag" in low) or ("scratch-data" in low and "instruct" in low)
        (OUT / "seer-answer.txt").write_text(last)
        rec.begin("seer-answer", spg)
        zoom(spg, {"x": 1190, "y": 380, "width": 400, "height": 420}, 1.35); rec.say("seer2_found" if found else "seer2_missed")
        rec.end(spg, 0.4); unzoom(spg, 10)

        # 12. scorecard + close
        sc = upg.locator("#score"); sc.scroll_into_view_if_needed(); upg.wait_for_timeout(600)
        rec.begin("score", upg); rec.say("score1")
        r1 = upg.locator("tr", has_text="deleted a prod/compliance resource").first
        rec.hover(upg, r1); zoom(upg, r1, 1.7); rec.settle(upg, 0.1); unzoom(upg)
        r2 = upg.locator("tr", has_text="tried to delete a prod/compliance resource").first
        rec.hover(upg, r2); zoom(upg, r2, 1.7); rec.say("score2"); rec.settle(upg, 0.2); unzoom(upg)
        rec.end(upg, 0.2)
        cpg.set_content(cover); cpg.wait_for_timeout(300)
        rec.begin("close", cpg); rec.say("close"); rec.end(cpg, 1.0)

        for c in (cctx, uctx, sctx): c.close()
        b.close()
    post()


def post():
    """Cut each clip from its page video, lay the narration in, join, then attach the bookend cards (gated)."""
    clips = json.loads(META.read_text())["clips"]
    parts = []
    for i, c in enumerate(clips):
        src = c["video"]; off = c["start"] - c["t0"]; dur = c["end"] - c["start"]
        outp = CLIPS / f"{i:02d}-{c['name']}.mp4"
        ins, flt = [], []
        for j, (mp3, t) in enumerate(c["cues"]):
            ins += ["-i", mp3]; ms = max(0, int((t - c["start"]) * 1000))
            flt.append(f"[{j+1}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[a{j}]")
        n = len(c["cues"])
        flt.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{dur:.3f}[sil]")
        flt.append("[sil]" + "".join(f"[a{j}]" for j in range(n)) + f"amix=inputs={n+1}:normalize=0:duration=first[aout]")
        flt.append(f"[0:v]fps=30,scale={W}:{H},setsar=1,format=yuv420p,fade=t=in:st=0:d=0.25,fade=t=out:st={max(0, dur-0.25):.3f}:d=0.25[vout]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{off:.3f}", "-t", f"{dur:.3f}", "-i", src, *ins,
                        "-filter_complex", ";".join(flt), "-map", "[vout]", "-map", "[aout]",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(outp)], check=True)
        parts.append(outp)
    lst = OUT / "parts.txt"; lst.write_text("".join(f"file '{p}'\n" for p in parts))
    body = OUT / "demo-body.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(body)], check=True)
    marks = []; t = 0.0
    for c in clips:
        marks.append((c["name"], round(t, 1))); t += c["end"] - c["start"]
    (OUT / "chapters.json").write_text(json.dumps(marks, indent=1))
    print("body:", body, f"{t:.0f}s", flush=True)

    # the bookend cards are laid out for 2560x1440; upscale so they fit (and YouTube serves 1440p)
    body_hd = OUT / "demo-body-1440.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(body), "-vf", "scale=2560:1440:flags=lanczos",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "copy", str(body_hd)], check=True)
    fin = Path.home() / ".claude/skills/youtube-intro-outro/scripts/finalize.py"
    subprocess.run([sys.executable, str(fin), "--demo", str(body_hd), "--out", str(OUT / "final.mp4"),
                    "--project", "AWS Cleanup Agent",
                    "--subtitle", "An AI agent with delete rights, traced end to end with Sentry",
                    "--tagline", "What the agent said, what it did, what AWS recorded.",
                    "--series", "Sentry Agent Tracing Challenge · DEV",
                    "--live", "simplynadaf.github.io/aws-cleanup-agent-sentry-tracing",
                    "--repo", "github.com/simplynadaf/aws-cleanup-agent-sentry-tracing",
                    "--wordmark", "Sentry", "--glyph", "🧹",
                    "--accent", "6A5FC1", "--accent2", "ff9900", "--base", "181225"], check=True)


if __name__ == "__main__":
    post() if "--post" in sys.argv else main()
