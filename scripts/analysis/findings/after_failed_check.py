#!/usr/bin/env python3
"""What the student did next after a failed check they started with Check my work.

Counted: every failed step_checked with trigger "button" (the student pressed Check my work).
Failed checks the app started itself (trigger "auto", run on a rerun such as the one right after
a chat message is sent) are counted and printed, but not followed: the student did not ask for them.

For each counted failed check the script labels the student's next move, the first of:

- chat:  a chat_message event with role == "user" (a message the student sent).
- hint:  a hint_requested event.
- again: a later check the student started (a step_checked or step_solved of a "button" check),
         reached before any hint or chat: the student checked again without help.
- left:  a review_requested or lesson_done event, or a check with trigger "review", reached
         before any of the above.
- none:  the log ends before any of the events above.
chat and hint together are "asked for help". The rate with an interval is "again" out of all
counted failed checks.

Events of the same check. One check logs one step_checked per step whose result changed, then
one step_solved per newly solved step. When one check finds one step wrong and another right,
the other events of that check follow the failed one within a few ms; they are not the
student's next move. A step_checked or step_solved belongs to the same check as the check event
before it when it comes less than SAME_CHECK_MS later, with nothing but cell edits in between,
and (for a step_checked) with the same trigger. This rests on how the app logs a check: all its
events are written in one pass on the server with no other event between them (0 to 14 ms apart
in the logs this was run on), while a new check needs a new sheet snapshot from the browser, so
a round trip and a rerun (25 s or more apart in those logs). Cell edits are skipped because their
time comes from the browser clock. step_solved has no trigger field; it takes the trigger of the
check it belongs to.

A later check the app started (trigger "auto") is not a move of the student and is skipped. Such
a check is logged within a second of a chat message or a hint request, which is then the move.

Other rules
- Failed check: a step_checked whose status is wrong_function, wrong_value, wrong_range,
  no_formula or partly (the FAILED list in student_progress.py). "empty" is not a failed check.
- A failed check is counted per step: one press that finds two steps wrong gives two failed checks.
- Events with try >= 2 (practice after the review) are dropped, as in analyze.py.
- Events are taken in time order (t_ms). The search does not look at the step or exercise field:
  a hint or chat that comes next counts even if it was sent on another step.
- Cell edits are not moves. A press of Check my work that changes no step's result logs nothing,
  so checking again with the same result is not seen.
- The whole log is scanned. The script prints its own count of failed checks (all triggers) and
  the count from student_progress.py (kept exercises only), so any difference shows.

Cell edits before help. The app logs a check only when it changes a step's result. A press of
Check my work after an edit that leaves the result the same logs nothing, so some moves labelled
chat or hint may follow an unlogged press. A press with no edit since the failed check is not
logged either and cannot be seen at all, so it could hide before any of these moves. A press after
a new edit can hide only if the student edited a cell after the failed check. The script counts,
among failed checks whose next move is chat or hint, how many have at least one cell_edit event
between the failed check and that move, in the same time order as above. A cell edit that falls among the other events of the same check also counts (on the logs
this was run on, leaving those out gives the same count). The count gives the cases where a press
after a new edit is possible; it does not say that a press happened.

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

MOVES = ("again", "chat", "hint", "left")
CHECK_EVENTS = ("step_checked", "step_solved")
LEAVES = ("review_requested", "lesson_done")
SAME_CHECK_MS = 1000
SKIPPED_IN_CHECK = ("cell_edit",)


def check_ids(events):
    """One entry per event: (check number, trigger of that check) for step_checked and step_solved,
    None for any other event. Events of the same check share the number."""
    nums = [None] * len(events)
    n = -1
    last = None  # time of the last check event of the open check; None when no check is open
    trigger = None
    for i, e in enumerate(events):
        if e["type"] not in CHECK_EVENTS:
            if e["type"] not in SKIPPED_IN_CHECK:
                last = None  # any other event in between closes the check
            continue
        t = e.get("trigger") if e["type"] == "step_checked" else None
        same = (last is not None and e["t_ms"] - last < SAME_CHECK_MS
                and (t is None or trigger is None or t == trigger))
        if not same:
            n += 1
            trigger = t
        elif trigger is None:
            trigger = t
        nums[i] = n
        last = e["t_ms"]
    trig = {}
    for i, e in enumerate(events):
        if nums[i] is not None and e["type"] == "step_checked":
            trig.setdefault(nums[i], e.get("trigger"))
    return [None if c is None else (c, trig.get(c)) for c in nums]


def next_move_at(events, ids, i):
    """(label, index) of the student's first move after the failed check events[i];
    index is None when the label is "none"."""
    own = ids[i][0]
    for j in range(i + 1, len(events)):
        f, cid = events[j], ids[j]
        if f["type"] == "hint_requested":
            return "hint", j
        if f["type"] == "chat_message" and f.get("role") == "user":
            return "chat", j
        if f["type"] in LEAVES:
            return "left", j
        if cid is not None and cid[0] != own:
            if cid[1] == "button":
                return "again", j
            if cid[1] == "review":
                return "left", j
            # any other trigger: a check the app started, not a move of the student
    return "none", None


def next_move(events, ids, i):
    """Label the student's first move after the failed check events[i]."""
    return next_move_at(events, ids, i)[0]


def edits_before_help(events):
    """Over failed button checks whose next move is chat or hint: Counter with "chat" and "hint"
    (how many such checks) and "chat_edited" and "hint_edited" (how many of them have at least one
    cell_edit between the failed check and the move)."""
    ids = check_ids(events)
    out = Counter()
    for i, e in enumerate(events):
        if (e["type"] != "step_checked" or e.get("status") not in sp.FAILED
                or e.get("trigger") != "button"):
            continue
        label, j = next_move_at(events, ids, i)
        if label not in ("chat", "hint"):
            continue
        out[label] += 1
        if any(f["type"] == "cell_edit" for f in events[i + 1:j]):
            out[label + "_edited"] += 1
    return out


def count_events(events):
    """(Counter of next moves over failed button checks, failed checks of any trigger, failed auto checks)."""
    ids = check_ids(events)
    moves = Counter()
    n_all = n_auto = 0
    for i, e in enumerate(events):
        if e["type"] != "step_checked" or e.get("status") not in sp.FAILED:
            continue
        n_all += 1
        if e.get("trigger") == "auto":
            n_auto += 1
        if e.get("trigger") == "button":
            moves[next_move(events, ids, i)] += 1
    return moves, n_all, n_auto


def outcomes(c):
    """(asked for help, checked again, left, none) from a Counter of next moves. Asked for help is
    chat plus hint; the four add up to the failed checks counted."""
    return c["chat"] + c["hint"], c["again"], c["left"], c["none"]


def events_of(pid):
    return analyze.first_try(analyze.load(ROOT / "tester-logs" / pid))


def count(pid):
    return count_events(events_of(pid))


def pct(n, d):
    return f"{n} ({100 * n / d:.0f}%)" if d else f"{n}"


def main():
    per = {pid: count(pid) for pid in sp.PIDS}
    total = Counter()
    for c, _, _ in per.values():
        total.update(c)
    n = sum(total.values())
    n_all = sum(a for _, a, _ in per.values())
    n_auto = sum(b for _, _, b in per.values())

    bands = analyze.load_bands(ROOT / "frontend" / "assets" / "curriculum.json")
    kept = sum(s["n_failed"] for pid in sp.PIDS for s in sp.load(pid, bands)[0])

    print("Next move after a failed check started with Check my work")
    print()
    print("Rule: for each step_checked with status in " + ", ".join(sp.FAILED) + " (\"empty\" left out)")
    print("and trigger button, take the first later event (try >= 2 dropped, time order, any step) that is one of:")
    print("  chat  = chat_message with role user")
    print("  hint  = hint_requested")
    print("  again = step_checked or step_solved of a later check with trigger button (checked again without help)")
    print("  left  = " + ", ".join(LEAVES) + ", or a check with trigger review")
    print("  none  = no such event before the log ends")
    print(f"Events of the same check (less than {SAME_CHECK_MS} ms apart, nothing but cell edits between)")
    print("are not a next move. Later checks with trigger auto are skipped.")
    print()
    print(f"Failed checks, any trigger (whole log): {n_all}")
    print(f"  started by the app (trigger auto), not followed: {n_auto}")
    print(f"  started with Check my work (trigger button), followed below: {n}")
    print(f"Failed checks in student_progress.py (kept exercises, per step, any trigger): {kept}")
    print()
    print(f"Pooled, of {n} failed checks started with Check my work:")
    print(f"- asked for help: {pct(total['chat'] + total['hint'], n)}")
    print(f"  - chat: {pct(total['chat'], n)}")
    print(f"  - hint: {pct(total['hint'], n)}")
    print(f"- again: {pct(total['again'], n)}")
    print(f"- left: {pct(total['left'], n)}")
    print(f"- none: {total['none']}")
    print()
    print("| who | failed checks, any trigger | auto | button | again | chat | hint | left | none |")
    print("|---|---|---|---|---|---|---|---|---|")
    for pid in sp.PIDS:
        c, a, b = per[pid]
        print(f"| {pid} | {a} | {b} | {sum(c.values())} | {c['again']} | {c['chat']} | {c['hint']} "
              f"| {c['left']} | {c['none']} |")
    print(f"| all | {n_all} | {n_auto} | {n} | {total['again']} | {total['chat']} | {total['hint']} "
          f"| {total['left']} | {total['none']} |")

    edits = {pid: edits_before_help(events_of(pid)) for pid in sp.PIDS}
    et = Counter()
    for c in edits.values():
        et.update(c)
    help_n = et["chat"] + et["hint"]
    help_e = et["chat_edited"] + et["hint_edited"]
    print()
    print("Cell edits between a failed check and the help that follows")
    print()
    print("A press of Check my work that leaves every step's result the same is not logged. A press with")
    print("no edit since the failed check cannot be seen at all. A press after a new edit can hide between")
    print("a failed check and the next move only if the student edited a cell in between.")
    print("Counted: failed checks with trigger button whose next move is chat or hint, and of those, how many")
    print("have at least one cell_edit event between the failed check and the move.")
    print()
    print(f"Pooled: {help_e} of {help_n} have a cell edit before the help "
          f"(chat {et['chat_edited']} of {et['chat']}, hint {et['hint_edited']} of {et['hint']})")
    print()
    print("| who | chat or hint | with a cell edit | chat | chat with a cell edit | hint | hint with a cell edit |")
    print("|---|---|---|---|---|---|---|")
    for pid in sp.PIDS:
        c = edits[pid]
        print(f"| {pid} | {c['chat'] + c['hint']} | {c['chat_edited'] + c['hint_edited']} | {c['chat']} "
              f"| {c['chat_edited']} | {c['hint']} | {c['hint_edited']} |")
    print(f"| all | {help_n} | {help_e} | {et['chat']} | {et['chat_edited']} | {et['hint']} "
          f"| {et['hint_edited']} |")

    print()
    print("The three outcomes per participant (asked for help = chat or hint; each row adds up to")
    print("the participant's failed checks started with Check my work)")
    print()
    print("| who | failed checks started with Check my work | asked for help | checked again with no help "
          "| left for the review | none |")
    print("|---|---|---|---|---|---|")
    for pid in sp.PIDS:
        c = per[pid][0]
        print(f"| {pid} | {sum(c.values())} | " + " | ".join(str(x) for x in outcomes(c)) + " |")
    print(f"| all | {n} | " + " | ".join(str(x) for x in outcomes(total)) + " |")


if __name__ == "__main__":
    main()
