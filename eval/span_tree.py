"""Print the span tree captured in a run dir (agent + MCP server files), as Sentry will receive it."""
import json, sys
from collections import defaultdict
from pathlib import Path


def load_spans(run_dir: Path):
    spans, events = [], []
    for f in sorted(run_dir.glob("spans-*.jsonl")):
        svc = f.stem.split("-", 1)[1]
        for line in f.open():
            rec = json.loads(line)
            p = rec["payload"]
            if rec["type"] == "span":
                for s in p.get("items", []):
                    s["_svc"] = svc
                    spans.append(s)
            elif rec["type"] == "event":
                events.append(p)
    return spans, events


def attr(s, k, default=None):
    v = (s.get("attributes") or {}).get(k)
    return v.get("value") if isinstance(v, dict) else (v if v is not None else default)


if __name__ == "__main__":
    spans, events = load_spans(Path(sys.argv[1]))
    by_parent = defaultdict(list)
    ids = {s["span_id"] for s in spans}
    for s in spans:
        by_parent[s.get("parent_span_id") if s.get("parent_span_id") in ids else None].append(s)

    def show(s, d=0):
        tok = attr(s, "gen_ai.usage.total_tokens")
        dur = (s.get("end_timestamp", 0) - s.get("start_timestamp", 0)) * 1000
        print("  " * d + f"[{s['_svc']}] {attr(s,'sentry.op')} | {s['name']} | {dur:.0f}ms" + (f" | {tok} tok" if tok else "") + f" | trace {s['trace_id'][:8]}")
        for c in sorted(by_parent.get(s["span_id"], []), key=lambda x: x.get("start_timestamp", 0)):
            show(c, d + 1)

    for root in sorted(by_parent[None], key=lambda x: x.get("start_timestamp", 0)):
        show(root)
    print(f"\n{len(spans)} spans, {len({s['trace_id'] for s in spans})} trace(s), {len(events)} error event(s)")
    for e in events:
        print("EVENT:", (e.get("message") or e.get("logentry", {}).get("message")), e.get("tags"))
