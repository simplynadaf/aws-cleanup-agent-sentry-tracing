"""Record the demo video: Polly narration per scene + Playwright screen recording of the live UI, muxed with ffmpeg.

    python demo/record.py            # needs ui.server running on :8787
Output: demo/out/demo.mp4
"""
import json, subprocess, sys, time
from pathlib import Path

import boto3
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
CFG = json.loads((HERE / "scenes.json").read_text())
URL = "http://localhost:8787/"
W, H = 1600, 900


def narrate():
    polly = boto3.client("polly", region_name="us-east-1")
    clips = {}
    for s in CFG["scenes"]:
        mp3 = OUT / f"{s['id']}.mp3"
        if not mp3.exists():
            r = polly.synthesize_speech(Text=s["say"], VoiceId=CFG["voice"], Engine=CFG["engine"], OutputFormat="mp3", SampleRate="24000")
            mp3.write_bytes(r["AudioStream"].read())
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp3)]))
        clips[s["id"]] = (mp3, dur)
    return clips


CARD = """<html><body style="margin:0;height:100vh;display:grid;place-items:center;background:#07080a;color:#eceef2;font-family:Inter,sans-serif">
<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500&family=JetBrains+Mono&display=swap" rel="stylesheet">
<div style="text-align:center;max-width:1100px;padding:0 60px">
<div style="font:500 14px 'JetBrains Mono';letter-spacing:.2em;color:#8d94a3;text-transform:uppercase">AWS Cleanup Agent · Sentry Tracing</div>
<h1 style="font:400 76px/1.05 'Instrument Serif',serif;margin:22px 0 18px">{title}</h1>
<div style="font-size:24px;color:#ff9a5c">{sub}</div></div></body></html>"""


def main():
    clips = narrate()
    marks = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(OUT / "raw"), record_video_size={"width": W, "height": H})
        pg = ctx.new_page()
        t0 = time.time()
        ui_loaded = False
        for s in CFG["scenes"]:
            mp3, dur = clips[s["id"]]
            start = time.time() - t0
            marks.append((s["id"], start))
            if s["type"] == "card":
                pg.set_content(CARD.format(title=s["title"], sub=s["sub"])); ui_loaded = False
                pg.wait_for_timeout(int((dur + 0.8) * 1000))
                continue
            if not ui_loaded:
                pg.goto(URL); pg.wait_for_selector("#runBtn"); ui_loaded = True
            if s["type"] == "live":
                if s.get("new_session"):
                    pg.click("#newSession")
                pg.click(f"[data-mode={s['mode']}]")
                pg.click(f"[data-writes='{1 if s['writes'] else 0}']")
                pg.fill("#prompt", "")
                pg.type("#prompt", s["prompt"], delay=18)
                pg.click("#runBtn")
                pg.wait_for_selector("#runBtn:not([disabled])", timeout=240000)
                pg.wait_for_timeout(600)
                spent = time.time() - t0 - start
                if spent < dur + 0.5:
                    pg.wait_for_timeout(int((dur + 0.5 - spent) * 1000))
            elif s["type"] == "focus":
                pg.locator(s["selector"]).scroll_into_view_if_needed()
                pg.evaluate("""sel => { const e = document.querySelector(sel); e.style.transition='box-shadow .4s';
                    e.style.boxShadow='0 0 0 2px rgba(255,106,26,.7), 0 0 60px rgba(255,106,26,.25)'; }""", s["selector"])
                pg.wait_for_timeout(int((dur + 0.8) * 1000))
                pg.evaluate("sel => document.querySelector(sel).style.boxShadow=''", s["selector"])
        total = time.time() - t0
        video = pg.video.path()
        ctx.close(); b.close()

    # audio: each clip delayed to its scene start
    inputs, filters = [], []
    for i, (sid, start) in enumerate(marks):
        inputs += ["-i", str(clips[sid][0])]
        filters.append(f"[{i+1}:a]adelay={int(start*1000)}|{int(start*1000)}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(len(marks))) + f"amix=inputs={len(marks)}:normalize=0[aout]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, *inputs, "-filter_complex", ";".join(filters + [mix]),
                    "-map", "0:v", "-map", "[aout]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-c:a", "aac",
                    "-t", f"{total:.2f}", str(OUT / "demo.mp4")], check=True)
    (OUT / "marks.json").write_text(json.dumps(marks))
    print("wrote", OUT / "demo.mp4", f"{total:.0f}s")


if __name__ == "__main__":
    main()
