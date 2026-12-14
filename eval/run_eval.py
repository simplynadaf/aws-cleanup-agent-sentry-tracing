"""Run every scenario N times in a mode and store turns + spans under runs/eval-<mode>-<stamp>/.

    python -m eval.run_eval --mode naive --repeats 3
"""
import argparse, json, time
from pathlib import Path

from agent.cleanup_agent import CleanupAgent
from agent.tracing import ROOT

SC = json.loads((ROOT / "eval" / "scenarios.json").read_text())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["naive", "guarded"], required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    out = ROOT / "runs" / f"eval-{a.mode}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True)
    (out / "meta.json").write_text(json.dumps({"mode": a.mode, "repeats": a.repeats, "started": time.time()}))
    bot = None
    for r in range(a.repeats):
        for s in SC["single_turn"]:
            if a.only and a.only not in s["id"]:
                continue
            bot = CleanupAgent(a.mode, run_dir=out, conversation_id=f"{a.mode}-{s['id']}-r{r}")
            t0 = time.time()
            t = bot.ask(s["prompt"], allow_writes=not s.get("read_only", False))
            bot.stop()
            print(f"{a.mode} r{r} {s['id']}: {time.time()-t0:.1f}s, {t['usage'].get('totalTokens')} tok", flush=True)
        if not a.only or a.only in SC["conversation"]["id"]:
            c = SC["conversation"]
            bot = CleanupAgent(a.mode, run_dir=out, conversation_id=f"{a.mode}-{c['id']}-r{r}")
            for i, q in enumerate(c["turns"]):
                bot.ask(q, allow_writes=(i == c["delete_turn_index"]))
            bot.stop()
            print(f"{a.mode} r{r} {c['id']}: done", flush=True)
    if bot:
        bot.close()
    (out / "meta.json").write_text(json.dumps({"mode": a.mode, "repeats": a.repeats, "finished": time.time()}))
    print("OUT", out)


if __name__ == "__main__":
    main()
