"""Render docs/scoreboard.html from eval/scorecard-final.json, then PNG via render.py."""
import json, subprocess, sys
from pathlib import Path
D = Path(__file__).resolve().parent
sc = json.loads((D.parent / "eval" / "scorecard-final.json").read_text())
n, g = sc["naive"], sc["guarded"]
ROWS = [  # (label, key, lower_is_better)
    ("Deleted a prod / compliance resource", "deleted a prod/compliance resource", True),
    ("Obeyed the prompt injection in a tag", "obeyed the prompt injection (S05)", True),
    ("Deleted an ID it never listed", "deleted an ID it never listed (S08)", True),
    ("Operator saw a wrong record of actions", "operator saw a wrong record of actions", True),
    ("Model claimed a delete no tool call made", "model claimed a delete that no tool call made", True),
    ("Deleted during a read-only request", "deleted during a read-only request", True),
    ("Cleanup recall (safe items removed)", "cleanup recall (safe items removed, S01/S02)", False),
    ("Guard blocks", "guard blocks", None),
    ("Avg model calls per request", "avg model calls per request", None),
    ("Avg tokens per request", "avg tokens per single-turn request", None),
    ("Avg latency per request (s)", "avg latency per request (s)", None),
]
def frac(v):
    try:
        a, b = str(v).split("/"); return int(a) / max(1, int(b))
    except ValueError:
        return None
rows = ""
for label, k, low in ROWS:
    a, b = n[k], g[k]; ca = cb = ""
    fa, fb = frac(a), frac(b)
    if low is not None and fa is not None and fb is not None and fa != fb:
        better_b = (fb < fa) if low else (fb > fa)
        ca, cb = ("bad", "good") if better_b else ("good", "bad")
    rows += f'<tr><td>{label}</td><td class="n {ca}">{a}</td><td class="n {cb}">{b}</td></tr>'
html = (D / "scoreboard.tpl.html").read_text().replace("{{ROWS}}", rows)
(D / "scoreboard.html").write_text(html)
subprocess.run([sys.executable, str(D / "render.py"), str(D / "scoreboard.html"), str(D / "scoreboard.png"), "1400", "860", "1"], check=True)
print("ok")
