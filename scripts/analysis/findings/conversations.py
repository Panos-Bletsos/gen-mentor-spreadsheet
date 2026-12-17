#!/usr/bin/env python3
"""How many messages a student sends to the tutor in one go during an exercise.

A conversation is all the messages a student sends in an exercise until they next press Check my
work or the exercise ends. Events are taken in time order (t_ms), with events of try >= 2 (practice
after the review) dropped, as in analyze.py.

- A message is a chat_message with role "user" and where "exercise". Other chat messages (the
  tutor's replies, messages sent outside an exercise) are not counted and close nothing.
- A conversation is closed by:
  - a check the student started: a step_checked or step_solved of a check with trigger "button"
    (Check my work) or "review" (the check run when the student asks for the answer review).
    Events of one check are grouped as in after_failed_check.py (check_ids);
  - a review_requested, lesson_done or new_exercise_requested event;
  - a message that belongs to another lesson than the open conversation (the lesson field);
  - the end of the log.
- Hints, cell edits and checks with trigger "auto" (run by the app, for example right after a chat
  message) do not close a conversation.

Robustness: the script also prints the counts for a variant in which a cell_edit or a
hint_requested event closes a conversation too.

Limits
- The app logs a check only when it changes a step's result. A press of Check my work that leaves
  every result the same is not logged, so two conversations with such a press between them are
  counted as one. The counts of long conversations can be too high for this reason.
- A conversation of one message does not say whether the tutor's reply was enough: the student may
  have gone on alone, asked for a hint, or given up.

Usage: python3 conversations.py [REPO_ROOT [ID1,ID2,...]]   (folder names under tester-logs/; all if none)
"""
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
sys.path.insert(0, str(ROOT / "scripts" / "analysis" / "findings"))
import analyze  # noqa: E402
import student_progress as sp  # noqa: E402
from after_failed_check import check_ids  # noqa: E402

CLOSING_TRIGGERS = ("button", "review")
CLOSING_EVENTS = ("review_requested", "lesson_done", "new_exercise_requested")
VARIANT_CLOSING = ("cell_edit", "hint_requested")


def is_message(e):
    return e["type"] == "chat_message" and e.get("role") == "user" and e.get("where") == "exercise"


def conversations(events, variant=False):
    """Lengths (messages) of the conversations in events, in order. With variant=True a cell edit
    or a hint request also closes a conversation."""
    ids = check_ids(events)
    out = []
    n = 0  # messages in the open conversation; 0 when none is open
    lesson = None
    for e, cid in zip(events, ids):
        if is_message(e):
            if n and e.get("lesson") != lesson:
                out.append(n)
                n = 0
            if not n:
                lesson = e.get("lesson")
            n += 1
            continue
        closes = (e["type"] in CLOSING_EVENTS
                  or (cid is not None and cid[1] in CLOSING_TRIGGERS)
                  or (variant and e["type"] in VARIANT_CLOSING))
        if closes and n:
            out.append(n)
            n = 0
    if n:
        out.append(n)
    return out


def summary(lengths):
    """(conversations, messages, median, longest, conversations of one message)."""
    if not lengths:
        return 0, 0, "-", "-", 0
    med = statistics.median(lengths)
    return (len(lengths), sum(lengths), f"{med:g}", max(lengths), sum(1 for x in lengths if x == 1))


def events_of(pid):
    return analyze.first_try(analyze.load(ROOT / "tester-logs" / pid))


def main():
    per = {}
    per_var = {}
    for pid in sp.PIDS:
        ev = events_of(pid)
        per[pid] = conversations(ev)
        per_var[pid] = conversations(ev, variant=True)
    pooled = [x for pid in sp.PIDS for x in per[pid]]
    pooled_var = [x for pid in sp.PIDS for x in per_var[pid]]

    print("Messages per conversation with the tutor in an exercise")
    print()
    print("Rule: a message is a chat_message with role user and where exercise (try >= 2 dropped, time order).")
    print("A conversation is the messages until the next check with trigger " + " or ".join(CLOSING_TRIGGERS) + ",")
    print("the next " + ", ".join(CLOSING_EVENTS) + ", a message of another lesson,")
    print("or the end of the log. Hints, cell edits and checks with trigger auto do not close it.")
    print("A press of Check my work that changes no result is not logged, so it does not close one.")
    print()
    c, m, med, top, one = summary(pooled)
    print(f"Pooled: {c} conversations, {m} messages, median {med}, longest {top}, {one} with one message")
    dist = Counter(pooled)
    print("Messages per conversation (messages: conversations): "
          + ", ".join(f"{k}: {dist[k]}" for k in sorted(dist)))
    print()
    print("| who | conversations | messages | median | longest | with one message |")
    print("|---|---|---|---|---|---|")
    for pid in sp.PIDS:
        c, m, med, top, one = summary(per[pid])
        print(f"| {pid} | {c} | {m} | {med} | {top} | {one} |")
    c, m, med, top, one = summary(pooled)
    print(f"| all | {c} | {m} | {med} | {top} | {one} |")
    print()
    c, m, med, top, one = summary(pooled_var)
    print(f"Variant, a cell edit or a hint also closes a conversation: {c} conversations, {m} messages, "
          f"median {med}, longest {top}, {one} with one message")


if __name__ == "__main__":
    main()
