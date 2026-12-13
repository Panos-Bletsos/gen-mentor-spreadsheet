#!/usr/bin/env python3
"""What the student did next after a failed check.

For every failed check, the script looks at the events that follow it in the student's log and
labels the first one that decides the next move:

- hint:  a hint_requested event.
- chat:  a chat_message event with role == "user" (a message the student sent).
- alone: a step_checked, step_solved, review_requested or lesson_done event, reached before any
         hint or chat. The student went on (checked again, solved the step, or left for the review
         or the end of the lesson) with no help in between. Cell edits are not looked at; the next
         check or solve after them is what ends the search.
- none:  the log ends before any of the events above (reported, not part of the three moves).

Rules
- Failed check: a step_checked whose status is wrong_function, wrong_value, wrong_range, no_formula
  or partly (the FAILED list in student_progress.py). "empty" (all cells cleared) is not a failed
  check and is never used as a starting point; an "empty" check later on does end the search as
  "alone", like any other step_checked.
- Events with try >= 2 (practice after the review) are dropped, as in analyze.py.
- Events are taken in time order (t_ms). The search does not look at the step or exercise field:
  a hint or chat that comes next counts even if it was sent on another step.
- The whole log is scanned, so a failed check in an exercise that analyze.per_steps does not keep
  would also count. The script prints both its own count of failed checks and the count from
  student_progress.py (kept exercises only), so any difference shows.

Usage: python3 after_failed_check.py [REPO_ROOT [ID1,ID2,...]]   (folder names under tester-logs/; all if none)
"""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
sys.path.insert(0, str(ROOT / "scripts" / "analysis" / "findings"))
import analyze  # noqa: E402
import student_progress as sp  # noqa: E402

MOVES = ("alone", "chat", "hint")
ENDS_ALONE = ("step_checked", "step_solved", "review_requested", "lesson_done")


def next_move(events, i):
    """Label the first deciding event after events[i]."""
    for f in events[i + 1:]:
        if f["type"] == "hint_requested":
            return "hint"
        if f["type"] == "chat_message" and f.get("role") == "user":
            return "chat"
        if f["type"] in ENDS_ALONE:
            return "alone"
    return "none"


def count(pid):
    events = analyze.first_try(analyze.load(ROOT / "tester-logs" / pid))
    c = Counter()
    for i, e in enumerate(events):
        if e["type"] == "step_checked" and e.get("status") in sp.FAILED:
            c[next_move(events, i)] += 1
    return c


def pct(n, d):
    return f"{n} ({100 * n / d:.0f}%)" if d else f"{n}"


def main():
    per = {pid: count(pid) for pid in sp.PIDS}
    total = Counter()
    for c in per.values():
        total.update(c)
    n = sum(total.values())

    bands = analyze.load_bands(ROOT / "frontend" / "assets" / "curriculum.json")
    kept = sum(s["n_failed"] for pid in sp.PIDS for s in sp.load(pid, bands)[0])

    print("Next move after a failed check")
    print()
    print("Rule: for each step_checked with status in " + ", ".join(sp.FAILED) + " (\"empty\" left out),")
    print("take the first later event (try >= 2 dropped, time order, any step) that is one of:")
    print("  hint  = hint_requested")
    print("  chat  = chat_message with role user")
    print("  alone = " + ", ".join(ENDS_ALONE) + " (reached before any hint or chat)")
    print("  none  = no such event before the log ends")
    print()
    print(f"Failed checks counted here (whole log): {n}")
    print(f"Failed checks in student_progress.py (kept exercises, per step): {kept}")
    print()
    print(f"Pooled, of {n} failed checks:")
    for m in MOVES:
        print(f"- {m}: {pct(total[m], n)}")
    print(f"- none: {total['none']}")
    print()
    print("| who | failed checks | alone | chat | hint | none |")
    print("|---|---|---|---|---|---|")
    for pid in sp.PIDS:
        c = per[pid]
        print(f"| {pid} | {sum(c.values())} | {c['alone']} | {c['chat']} | {c['hint']} | {c['none']} |")
    print(f"| all | {n} | {total['alone']} | {total['chat']} | {total['hint']} | {total['none']} |")


if __name__ == "__main__":
    main()
