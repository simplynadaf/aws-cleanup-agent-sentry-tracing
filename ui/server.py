"""Sentry tracing live UI server: run the agent from the browser and watch every step as it happens.

    python -m ui.server            # http://localhost:8787
Only meant to run on your own machine for the demo. It is never exposed publicly: the agent has delete rights
on the sandbox resources. The public GitHub Pages copy is replay-only (ui/index.html + ui/data/*.json).
"""
import asyncio, json, os, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from agent.cleanup_agent import CleanupAgent
from agent.tracing import ROOT

UI = ROOT / "ui"
SESSIONS: dict[str, CleanupAgent] = {}
LOCK = threading.Lock()


def trace_url(trace_id: str) -> str:
    base = os.environ.get("SENTRY_ORG_URL", "").rstrip("/")  # e.g. https://my-org.sentry.io
    return f"{base}/explore/traces/trace/{trace_id}/" if base and trace_id else ""


async def index(_):
    return FileResponse(UI / "index.html")


async def config(_):
    return JSONResponse({"live": True, "sentry": bool(os.environ.get("SENTRY_DSN")),
                         "sentry_org_url": os.environ.get("SENTRY_ORG_URL", ""), "dry_run": os.environ.get("LIVE_DELETE") != "1"})


async def run(request: Request):
    body = await request.json()
    mode, text = body.get("mode", "naive"), body["text"]
    allow_writes, sid = bool(body.get("allow_writes", True)), body.get("session") or f"{mode}-{int(time.time())}"
    with LOCK:
        bot = SESSIONS.get(sid)
        if bot is None or bot.mode != mode:
            bot = SESSIONS[sid] = CleanupAgent(mode, run_dir=ROOT / "runs" / f"live-{sid}", conversation_id=f"live-{sid}",
                                               dry_run=os.environ.get("LIVE_DELETE") != "1")
    start = len(bot.events)
    done = {}

    def work():
        try:
            done["turn"] = bot.ask(text, allow_writes=allow_writes)
        except Exception as e:  # noqa: BLE001
            done["error"] = str(e)

    threading.Thread(target=work, daemon=True).start()

    async def stream():
        i = start
        yield f"data: {json.dumps({'kind': 'session', 'session': sid, 'mode': mode})}\n\n"
        while True:
            while i < len(bot.events):
                kind, p = bot.events[i]; i += 1
                if kind == "answer":
                    p = {**p, "trace_url": trace_url(p.get("trace_id", ""))}
                yield f"data: {json.dumps({'kind': kind, **p}, default=str)}\n\n"
            if done:
                if "error" in done:
                    yield f"data: {json.dumps({'kind': 'error', 'text': done['error']})}\n\n"
                yield "data: {\"kind\": \"end\"}\n\n"
                return
            await asyncio.sleep(0.05)

    return StreamingResponse(stream(), media_type="text/event-stream")


async def cloudtrail(request: Request):
    """Delete events made by the agent's IAM role in the last N minutes (CloudTrail lags a few minutes)."""
    from eval.reconcile import cloudtrail_events
    mins = int(request.query_params.get("minutes", "60"))
    now = datetime.now(timezone.utc)
    evs = await asyncio.to_thread(cloudtrail_events, now - timedelta(minutes=mins), now)
    return JSONResponse({"events": sorted(evs, key=lambda e: e["time"], reverse=True), "fetched_at": now.isoformat()})


app = Starlette(routes=[
    Route("/", index), Route("/api/config", config), Route("/api/run", run, methods=["POST"]),
    Route("/api/cloudtrail", cloudtrail), Mount("/data", StaticFiles(directory=UI / "data", check_dir=False)),
])

if __name__ == "__main__":
    (UI / "data").mkdir(exist_ok=True)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8787")), log_level="warning")
