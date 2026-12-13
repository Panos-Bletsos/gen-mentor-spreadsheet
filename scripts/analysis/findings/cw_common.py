"""Shared helpers for the findings scripts (stdlib only).

Repo root: first command-line argument, else resolved from this file's path.
Participants: second command-line argument, a comma-separated list of folder names under
tester-logs/ (for example p1,p2,p3); without it every folder under tester-logs/ is read.
Each participant's group (A or B) is read from the "group" field of their events.
Events with try >= 2 (practice after the review) are dropped, as in analyze.py.
"""
import json
import statistics
import sys
from pathlib import Path


def repo_root():
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        return Path(sys.argv[1]).resolve()
    return Path(__file__).resolve().parents[3]


def _participant_ids():
    if len(sys.argv) > 2 and not sys.argv[1].startswith("-") and not sys.argv[2].startswith("-"):
        names = [x.strip() for x in sys.argv[2].split(",") if x.strip()]
    else:
        names = sorted(d.name for d in (repo_root() / "tester-logs").iterdir() if d.is_dir())
    return [x[1:] if x.startswith("p") else x for x in names]


PIDS = _participant_ids()
GROUP = {}


def load_events(root, pid, keep_retries=False):
    out = []
    with open(root / "tester-logs" / f"p{pid}" / "frontend" / "events.jsonl") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            if not keep_retries and isinstance(e.get("try"), int) and e["try"] >= 2:
                continue
            out.append(e)
    out.sort(key=lambda e: e["t_ms"])
    return out


def group_of(pid):
    if pid not in GROUP:
        GROUP[pid] = next((e["group"] for e in load_events(repo_root(), pid, keep_retries=True) if e.get("group")), None)
    return GROUP[pid]


def condition(pid, lesson):
    n = int(lesson[1:])
    odd = n % 2 == 1
    if group_of(pid) == "A":
        return "Doing" if odd else "Text"
    return "Text" if odd else "Doing"


def med_range(xs, nd=1):
    xs = [x for x in xs if x is not None]
    if not xs:
        return "n=0"
    return (f"n={len(xs)}, median {round(statistics.median(xs), nd)}, "
            f"range {round(min(xs), nd)} to {round(max(xs), nd)}")


def pct(a, b):
    return f"{a} of {b} ({round(100 * a / b) if b else 0}%)"


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in rows:
        lines.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(lines)
