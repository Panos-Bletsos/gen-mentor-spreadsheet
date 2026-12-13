"""How students moved through the answer review: slides viewed, watch time, and how fast they clicked Next.

    python3 scripts/analysis/findings/review_pace.py [REPO_ROOT [ID1,ID2,...]]   (folder names under tester-logs/; all if none)

Read only, stdlib only. The first played review of each exercise (try 1). Per review: slides viewed,
watch_ms (review_completed), Next clicks with wait_ms <= 2000 (clicked within 2 s of the beat
being ready), abandoned, replays. Split by exercises with open steps at the review vs all solved.
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

from cw_common import PIDS as _IDS

HERE = Path(__file__).resolve().parent
ROOT = Path(next((a for a in sys.argv[1:] if not a.startswith("--")), HERE.parents[2])).resolve()
PIDS = ["p" + p for p in _IDS]


def pct(a, b):
    return f"{a} of {b} ({a / b:.0%})" if b else f"{a} of 0"


def per_person(vals):
    """vals: {pid: (num, den)} -> 'mean x%, median y%' over people with den > 0."""
    r = [n / d for n, d in vals.values() if d]
    return f"per person: mean {st.mean(r):.0%}, median {st.median(r):.0%} (n={len(r)})" if r else ""


def events(p):
    ev = [json.loads(l) for l in open(ROOT / "tester-logs" / p / "frontend" / "events.jsonl", encoding="utf-8")
          if l.strip()]
    return [e for e in ev if (e.get("try") or 1) < 2]  # try >= 2 is practice after the review


# ---------------------------------------------------------------- reviews
def reviews():
    rows = []
    for p in PIDS:
        ev = events(p)
        solved = defaultdict(set)
        nsteps = {}
        for e in ev:
            if e["type"] == "exercise_ready":
                nsteps[e["exercise"]] = len(e["steps"])
        for rq in (e for e in ev if e["type"] == "review_requested"):
            x = rq["exercise"]
            done = {e["step"] for e in ev if e["type"] == "step_solved" and e["exercise"] == x and e["t_ms"] <= rq["t_ms"]}
            rv = [e for e in ev if e.get("exercise") == x and e["t_ms"] >= rq["t_ms"]
                  and e["type"] in ("review_ready", "slide_viewed", "next_clicked", "review_completed",
                                    "review_abandoned", "slide_replayed")]
            ready = next((e for e in rv if e["type"] == "review_ready"), None)
            comp = next((e for e in rv if e["type"] == "review_completed"), None)
            nexts = [e for e in rv if e["type"] == "next_clicked" and not e.get("replay")]
            rows.append(dict(p=p, lesson=rq["lesson"], trigger=rq.get("trigger"), open=nsteps[x] - len(done),
                             n_slides=ready["n_slides"] if ready else 0,
                             viewed=len({e["slide"] for e in rv if e["type"] == "slide_viewed"}),
                             watch=comp["watch_ms"] / 1000 if comp else None,
                             nexts=len(nexts), fast=sum(e["wait_ms"] <= 2000 for e in nexts),
                             waits=[e["wait_ms"] / 1000 for e in nexts],
                             abandoned=any(e["type"] == "review_abandoned" for e in rv),
                             replays=sum(1 for e in rv if e["type"] == "slide_replayed" or e.get("replay"))))
    print("=== Reviews (first viewing, try 1) ===")
    n = len(rows)
    print(f"reviews: {n}; by trigger: {dict(Counter(r['trigger'] for r in rows))}")
    print(f"completed: {pct(sum(r['watch'] is not None for r in rows), n)}; abandoned: {pct(sum(r['abandoned'] for r in rows), n)};"
          f" reviews with a replay: {pct(sum(r['replays'] > 0 for r in rows), n)}")
    print(f"all slides viewed: {pct(sum(r['viewed'] == r['n_slides'] for r in rows), n)}")
    print("participant reviews | slides (median) | watch s median [min-max] | Next clicks | within 2 s of ready")
    groups = [(p, [r for r in rows if r["p"] == p]) for p in PIDS] + [("ALL", rows)]
    for name, g in groups:
        w = [r["watch"] for r in g if r["watch"] is not None]
        nx, fa = sum(r["nexts"] for r in g), sum(r["fast"] for r in g)
        print(f"  {name:5} {len(g):2} | {st.median(r['viewed'] for r in g):4.1f} | {st.median(w):5.0f} [{min(w):.0f}-{max(w):.0f}]"
              f" | {nx:3} | {pct(fa, nx)}")
    print("  " + per_person({p: (sum(r["fast"] for r in g), sum(r["nexts"] for g2 in [g] for r in g2))
                             for p, g in groups if p != "ALL"}) + " (Next within 2 s)")
    rates = [r["fast"] / r["nexts"] for r in rows if r["nexts"]]
    print(f"  per review share within 2 s: median {st.median(rates):.0%}, min {min(rates):.0%}, max {max(rates):.0%};"
          f" reviews where at least 80% of Next clicks were within 2 s: {pct(sum(x >= 0.8 for x in rates), len(rates))}")
    print("  wait per Next click, s: median", f"{st.median(w for r in rows for w in r['waits']):.1f}")
    print("\nby state at the review:")
    for label, g in [("all steps solved", [r for r in rows if r["open"] == 0]),
                     ("open steps", [r for r in rows if r["open"] > 0])]:
        w = [r["watch"] for r in g if r["watch"] is not None]
        nx, fa = sum(r["nexts"] for r in g), sum(r["fast"] for r in g)
        print(f"  {label}: {len(g)} reviews ({dict(Counter(r['trigger'] for r in g))}), open steps {sum(r['open'] for r in g)};"
              f" slides median {st.median(r['viewed'] for r in g)}; watch s median {st.median(w):.0f} [{min(w):.0f}-{max(w):.0f}];"
              f" Next within 2 s {pct(fa, nx)}; per-click wait median {st.median(x for r in g for x in r['waits']):.1f} s")
    print("\nevery review:")
    for r in rows:
        print(f"  {r['p']} {r['lesson']:3} {r['trigger']:11} open {r['open']} slides {r['viewed']}/{r['n_slides']}"
              f" watch {r['watch']:.0f} s  Next within 2 s {r['fast']}/{r['nexts']}")
    return rows


if __name__ == "__main__":
    reviews()
