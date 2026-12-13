#!/usr/bin/env python3
"""Per-participant analysis of archived event logs.
The metric definitions match the checks in measure.py.
"Tried before Show answer": a formula typed in the
step's own cells AND at least T s on the step; T = 25th percentile of step start to first own formula on steps solved with no
help, all participants, from the event logs only (no test score is read); fewer than 20 such steps: T = 30 s. Breaks (gaps of
more than 5 min with no logged event) count 0 in time on a step. Stdlib only.
Interactive answer review:
events with try >= 2 (practice tries after the review) are dropped before any computation; review columns per lesson;
a step not solved before review_requested has outcome open_at_review. How the hint-alone and answer-without-trying rates count the review is not
decided yet: the formulas are unchanged and a warning says so.

Usage: python3 analyze.py FOLDER [FOLDER ...] [--out DIR]
  FOLDER: an archive folder with events.jsonl (e.g. frontend/user_data/archive/P*).
  --out: output folder (default frontend/user_data/analysis/, git-ignored).
Writes participants.csv, steps.csv, lessons.csv, no_try_sweep.csv, final_items.csv, no_try_scatter.csv, summary.md
(summary is also printed). Final test by condition: main = items whose lesson was done, secondary = all items by
assigned condition; for the answer-without-trying rate, main = final_score_0_4 (all items), secondary = final_score_done.
"""
import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CURRICULUM = ROOT / "frontend" / "assets" / "curriculum.json"
DEFAULT_OUT = ROOT / "frontend" / "user_data" / "analysis"
FALLBACK = "I'm having trouble connecting. Please try again."
TEST_LESSONS = ["L2", "L5", "L8", "L9"]

PARTICIPANT_COLS = [
    "source", "participant_id", "group",
    "lessons_started", "lessons_done", "doing_lessons", "text_lessons", "doing_done", "text_done",
    "exercises_left_out", "steps_left_out",
    "steps_started", "hinted_steps", "hint_alone", "hint_then_answer", "hinted_open", "hint_alone_rate", "hint_alone_rate_num",
    "no_hint_solved", "no_hint_share",
    "answers_total", "answers_without_trying", "no_try_rate", "no_try_rate_num", "no_try_group_never", "no_try_group_middle",
    "no_try_tried_seconds", "answers_without_trying_old_rule", "no_try_rate_old_rule", "answers_fast_after_hint",
    "fast_after_hint_share",
    "minutes_doing_total", "minutes_text_total", "minutes_doing_total_with_wait", "minutes_text_total_with_wait",
    "quiz_right", "quiz_wrong", "quiz_blank", "doing_chat_user_msgs", "text_chat_user_msgs", "chat_fallback_replies",
    "paas_mean", "final_doing_pct", "final_text_pct", "final_doing_pct_all", "final_text_pct_all",
    "final_score_0_4", "final_score_done", "final_not_attempted", "final_submit_reason", "final_minutes",
    "mistakes_wrong_function", "mistakes_wrong_value", "mistakes_wrong_range", "mistakes_no_formula",
]
STEP_COLS = [
    "source", "participant_id", "lesson", "band", "exercise", "step", "sheet", "cells",
    "started", "hinted", "answered", "tried_before_answer", "tried_formula", "seconds_before_answer",
    "first_own_formula_s", "own_formula_before_start", "hint_to_answer_s", "first_hint_s", "first_chat_s", "solved", "solved_with_hint_alone", "solved_no_hint",
    "solved_after_answer", "formula_edits_in_cells", "outcome", "mistakes",
]
LESSON_COLS = [
    "source", "participant_id", "lesson", "band", "condition", "started_ts", "done_ts", "ready_ts",
    "text_words", "text_points", "text_tables", "text_over_budget",
    "lesson_minutes", "lesson_minutes_no_breaks", "breaks", "wait_subtracted_minutes", "minutes_with_wait", "completed", "n_steps", "hints", "answers", "quiz_right", "quiz_wrong", "quiz_blank",
    "chat_user_msgs", "paas", "steps_open_at_finish",
    "review_trigger", "review_wait_s", "review_watch_s", "review_source", "review_end", "done_via", "n_tries",
]
# final test: one row per participant and item; item_source = the item's book source
FINAL_ITEM_COLS = ["source", "participant_id", "group", "item", "item_order", "lesson", "condition", "lesson_done",
                   "right", "attempted", "status", "content", "time_on_item_ms", "snapshot_source", "item_source"]
SCATTER_COLS = ["source", "participant_id", "no_try_rate_num", "final_score_0_4", "final_score_done"]
SWEEP_COLS = ["source", "participant_id", "tried_seconds", "answers_without_trying", "steps_started", "no_try_rate_num",
              "no_try_group_never", "no_try_group_middle"]

TEXT_WORD_BUDGET = 600  # the logged word_budget is used per lesson, this is for the summary line


def warn(msg):
    print(f"WARNING: {msg}", file=sys.stderr)


# ---- helpers copied from measure.py ------------------------------------------
A1 = re.compile(r"^([A-Z]{1,3})(\d+)$")


def col2n(c):
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def n2col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def expand(rng):
    """'E2' -> ['E2']; 'E2:E4' -> ['E2', 'E3', 'E4']."""
    rng = str(rng).upper().replace("$", "").split("!")[-1]
    if ":" not in rng:
        return [rng]
    a, b = rng.split(":", 1)
    ma, mb = A1.match(a), A1.match(b)
    if not (ma and mb):
        return [rng]
    c1, c2 = sorted((col2n(ma.group(1)), col2n(mb.group(1))))
    r1, r2 = sorted((int(ma.group(2)), int(mb.group(2))))
    return [n2col(c) + str(r) for c in range(c1, c2 + 1) for r in range(r1, r2 + 1)]


def lesson_n(L):
    return int(str(L)[1:]) if re.fullmatch(r"L\d+", str(L or "")) else 99


def yn(b):
    return "yes" if b else "no"


def rate(n, d):
    """(n/N string, decimal string); both blank when N = 0."""
    return (f"{n}/{d}", f"{n / d:.2f}") if d else ("", "")


def mins(a, b):
    return round((b - a) / 60000, 1) if a is not None and b is not None else None


def first(events, t, **match):
    return next((e for e in events if e["type"] == t and all(e.get(k) == v for k, v in match.items())), None)


def first_try(events):
    """Drop practice tries (events with try >= 2); events with no try are kept."""
    return [e for e in events if (e.get("try") or 1) < 2]


# ---- loading -----------------------------------------------------------------
def load_bands(path=CURRICULUM):
    try:
        return {l["id"]: l.get("band", "") for l in json.load(open(path, encoding="utf-8"))}
    except (OSError, ValueError, KeyError, TypeError) as e:
        warn(f"cannot read bands from {path}: {e}")
        return {}


def events_dir(folder):
    """Folder that holds events.jsonl: folder/frontend for a tester-logs folder (pNNN/frontend/events.jsonl),
    else the folder itself (an archive folder)."""
    folder = Path(folder)
    sub = folder / "frontend"
    return sub if (sub / "events.jsonl").is_file() else folder


def load(folder):
    """Events of one archive or tester-logs folder, sorted by t_ms; None when events.jsonl is missing or empty."""
    folder = Path(folder)
    path = events_dir(folder) / "events.jsonl"
    if not path.is_file() or path.stat().st_size == 0:
        warn(f"{folder}: no events.jsonl or it is empty, skipped")
        return None
    events = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                e = json.loads(line)
                e["_line"] = n
                events.append(e)
    if not events:
        warn(f"{folder}: events.jsonl has no events, skipped")
        return None
    events.sort(key=lambda e: (e.get("t_ms") or 0, e["_line"]))
    ids = {e.get("participant_id") for e in events if e.get("participant_id") is not None}
    if len(ids) > 1:
        warn(f"{folder}: more than one participant_id in one log {sorted(ids)}; using the first")
    return events


def identity(folder, events):
    e = next((e for e in events if e.get("participant_id") is not None), {})
    pid = e.get("participant_id")
    group = e.get("group") or ("A" if int(pid or 1) % 2 == 1 else "B")
    return pid, group


# ---- per step (Doing exercises) ------------------------------------------------
def superseded(events):
    """{exercise: n_steps} of exercises replaced by "Get a new exercise": per lesson, every exercise
    with an exercise_ready except the one with the latest t_ms (the one the student actually did)."""
    last, out = {}, {}
    for e in events:  # sorted by t_ms
        if e["type"] != "exercise_ready":
            continue
        L, ex = e.get("lesson"), e.get("exercise")
        prev = last.get(L)
        if prev and prev.get("exercise") != ex:
            out[prev.get("exercise")] = prev.get("n_steps") or len(prev.get("steps") or [])
        last[L] = e
    for e in last.values():
        out.pop(e.get("exercise"), None)
    return out


# ---- tried rule, T, breaks ----------------------------------------------
FALLBACK_T_S = 30
MIN_T_STEPS = 20
SWEEP_SECONDS = (0, 10, 20, 30, 60, 90)
BREAK_MS = 5 * 60 * 1000
FAST_HINT_S = 5      # "Show answer" less than this after the hint = clicking through
NO_TRY_WORDS = ("before trying the step on their own (typed a formula in the step's cells and spent at least "
             "T seconds on it)")


def active_ms(times, a, b, skip=()):
    """(ms from a to b with breaks left out, number of breaks). times = sorted t_ms of every logged event.
    Points are [a] + [t for t in times if a < t < b] + [b]; a gap between neighbours > BREAK_MS is a break
    and counts 0. skip = [(start, end)] spans left out anyway (replacement and Finish waits): gaps inside them
    count 0 and are not breaks. b <= a -> (0, 0). (None, 0) if a or b is None."""
    if a is None or b is None:
        return None, 0
    if b <= a:
        return 0, 0
    pts = [a] + [t for t in times if a < t < b] + [b]
    total = breaks = 0
    for p, q in zip(pts, pts[1:]):
        gap = (q - p) - sum(max(0, min(q, e) - max(p, s)) for s, e in skip)
        if gap > BREAK_MS:
            breaks += 1
        else:
            total += gap
    return total, breaks


def secs(ms):
    return "" if ms is None else round(ms / 1000, 1)


def computed_t(steps):
    """(T, n, computed?) from step rows: 25th percentile of first_own_formula_s on no_hint_solved steps
    (steps with an own formula before the step start left out). n < MIN_T_STEPS -> (FALLBACK_T_S, n, False)."""
    xs = [float(r["first_own_formula_s"]) for r in steps if r.get("outcome") == "no_hint_solved"
          and r.get("first_own_formula_s") not in ("", None) and r.get("own_formula_before_start") != "yes"]
    if len(xs) < MIN_T_STEPS:
        return FALLBACK_T_S, len(xs), False
    return statistics.quantiles(xs, n=4, method="inclusive")[0], len(xs), True


def typed_before_answer(ans, mine, cells):
    """Formula part of the tried rule: a formula typed in the step's own cells before 'Show answer'. ans = first answer_requested
    of the step, mine = all events of the exercise (sorted by t_ms), cells = {(sheet, cell)} of the step.
    measure.no_try_cases has the same rule (the old rule); change both together."""
    return any(e["type"] == "cell_edit" and e.get("is_formula") and (e.get("sheet"), str(e.get("cell")).upper()) in cells
               and e["t_ms"] < ans["t_ms"] for e in mine)


def tried_before_answer(typed, secs, t_s):
    """Tried = typed and secs >= t_s. secs None (start unknown): formula part only.
    The only place the rule lives; set_tried and no_try_sweep call it."""
    return bool(typed) and (secs is None or secs >= t_s)


def num(v):
    return None if v in ("", None) else float(v)


def set_tried(rows, t_s):
    """Fill tried_before_answer on answered rows from tried_formula and seconds_before_answer."""
    for r in rows:
        if r["answered"] == "yes":
            r["tried_before_answer"] = yn(tried_before_answer(r["tried_formula"] == "yes", num(r["seconds_before_answer"]), t_s))
        else:
            r["tried_before_answer"] = ""


# ---- step_checked mistakes, Finish line, Finish wait ------------------------
MISTAKES = ("wrong_function", "wrong_value", "wrong_range", "no_formula")  # frontend utils/step_check.py order


def step_mistakes(mine, i):
    """Mistake kinds seen in step i's step_checked cells (MISTAKES order), space-separated."""
    seen = {v for e in mine if e["type"] == "step_checked" and e.get("step") == i for v in (e.get("cells") or {}).values()}
    return " ".join(m for m in MISTAKES if m in seen)


def finish_line(mine):
    """The exercise's first chat_message where=exercise_finish (the Finish reply), or None."""
    return next((e for e in mine if e["type"] == "chat_message" and e.get("where") == "exercise_finish"), None)


def finish_span(events, L):
    """(t of the last finish_requested at or before the first lesson_done, t of that lesson_done), or None."""
    dn = first(events, "lesson_done", lesson=L)
    if not dn:
        return None
    req = [e for e in events if e["type"] == "finish_requested" and e.get("lesson") == L and e["t_ms"] <= dn["t_ms"]]
    return (req[-1]["t_ms"], dn["t_ms"]) if req else None


def finish_wait(events, L):
    """Time in ms from the last finish_requested (at or before the first lesson_done) to that lesson_done; 0 if none."""
    sp = finish_span(events, L)
    return sp[1] - sp[0] if sp else 0


def steps_open_at_finish(rows, L, cond, done):
    """Steps of the kept exercise neither solved nor answered, for a completed Doing lesson; else blank."""
    if cond != "Doing" or not done:
        return ""
    return sum(1 for s in rows if s["lesson"] == L and s["solved"] == "no" and s["answered"] == "no")


def mistake_counts(rows):
    """Per kind, started steps (kept exercises) with that kind."""
    return {f"mistakes_{m}": sum(1 for s in rows if s["started"] == "yes" and m in s["mistakes"].split()) for m in MISTAKES}


def per_steps(events, bands, t_s=FALLBACK_T_S):
    """One dict per step of each exercise_ready, with the hint-alone and answer-without-trying flags. Keys match STEP_COLS (minus source/id).
    Step start S = exercise_ready for step 1, else the earlier of the previous step's first step_solved and
    first answer_requested; times on a step leave breaks out (active_ms). tried_before_answer uses T = t_s.
    Review logs: a step not solved before the exercise's first review_requested has outcome open_at_review."""
    events = first_try(events)
    times = sorted(e["t_ms"] for e in events)
    ready = {}
    for e in events:
        if e["type"] == "exercise_ready":
            if e.get("exercise") in ready:
                warn(f"exercise {e.get('exercise')}: more than one exercise_ready, keeping the first")
                continue
            ready[e.get("exercise")] = e
    per_lesson = {}
    for ex, r in ready.items():
        per_lesson.setdefault(r.get("lesson"), []).append(ex)
    gone = superseded(events)
    for L, exs in per_lesson.items():
        if len(exs) > 1:
            kept = next((x for x in exs if x not in gone), exs[-1])
            warn(f"{L}: {len(exs)} Doing exercises, keeping the last ({kept})")
    orphan = {e.get("exercise") for e in events
              if e["type"] in ("hint_requested", "answer_requested", "step_solved") and e.get("exercise") not in ready}
    if orphan:
        warn(f"hint/answer/solve lines for exercises with no exercise_ready (not counted): {sorted(map(str, orphan))}")

    rows = []
    reviewed = False
    for ex, r in ready.items():
        if ex in gone:  # replaced by "Get a new exercise": its hints, answers and steps are not counted
            continue
        mine = [e for e in events if e.get("exercise") == ex]
        rev = first(mine, "review_requested")
        reviewed = reviewed or bool(rev)
        fin = finish_line(mine) or rev  # edits after Finish (or after the review click) are not counted
        n = r.get("n_steps") or len(r.get("steps") or [])
        firsts = {}
        for t in ("hint_requested", "answer_requested", "step_solved"):
            for e in mine:
                if e["type"] == t:
                    firsts.setdefault((t, e.get("step")), e)
        solved_any = {i for (t, i) in firsts if t == "step_solved"}
        answered = {i for (t, i) in firsts if t == "answer_requested"}
        # started: 0..current, current = first step neither solved nor answered; plus any solved step
        done = solved_any | answered
        cur = next((i for i in range(n) if i not in done), n)
        started = set(range(min(cur, n - 1) + 1)) | solved_any if n else set(solved_any)
        spec = {s.get("index"): s for s in r.get("steps") or []}
        for i in range(n):
            s = spec.get(i, {})
            cells = {(s.get("sheet"), c) for cell in s.get("cells") or [] for c in expand(cell)}
            hint = firsts.get(("hint_requested", i))
            ans = firsts.get(("answer_requested", i))
            # step start and step end (first solve or answer, whichever is first)
            if i == 0:
                S = r["t_ms"]
            else:
                prev = [e["t_ms"] for e in (firsts.get(("step_solved", i - 1)), firsts.get(("answer_requested", i - 1))) if e]
                S = min(prev) if prev else None
            ends = [e["t_ms"] for e in (firsts.get(("step_solved", i)), ans) if e]
            end = min(ends) if ends else None
            own_f = [e for e in mine if e["type"] == "cell_edit" and e.get("is_formula")
                     and (e.get("sheet"), str(e.get("cell")).upper()) in cells]
            f_after = next((e for e in own_f if S is not None and e["t_ms"] >= S), None)
            before_start = S is not None and any(e["t_ms"] < S for e in own_f)
            chat = next((e for e in mine if e["type"] == "chat_message" and e.get("role") == "user"
                         and e.get("where") == "exercise" and S is not None and e["t_ms"] >= S
                         and (end is None or e["t_ms"] < end)), None)
            if ans and S is None:
                warn(f"{r.get('lesson')} exercise {ex} step {i + 1}: 'Show answer' but the step start is unknown "
                     "(previous step neither solved nor answered); time left blank, formula part only")
            solves = [e for e in mine if e["type"] == "step_solved" and e.get("step") == i]
            own = next((e for e in solves if (not ans or e["t_ms"] < ans["t_ms"])
                        and (not rev or e["t_ms"] < rev["t_ms"])), None)
            after = bool(ans) and any(e["t_ms"] >= ans["t_ms"] for e in solves)
            edits = [e for e in mine if e["type"] == "cell_edit" and e.get("is_formula")
                     and (e.get("sheet"), str(e.get("cell")).upper()) in cells
                     and (fin is None or e["t_ms"] < fin["t_ms"])]
            typed = bool(ans) and typed_before_answer(ans, mine, cells)
            # a hint after the step was already solved does not make it a hinted step (as measure.py)
            hinted = bool(hint) and not (own and own["t_ms"] < hint["t_ms"])
            hint_alone = hinted and bool(own) and not ans
            no_hint = bool(own) and not hinted
            # open_at_review is only a label: the hint-alone and answer-without-trying rates do not count the review yet and treat it
            # like "open" (not an answer).
            if ans:
                outcome = "answer_requested"
            elif hint_alone:
                outcome = "hint_alone"
            elif no_hint:
                outcome = "no_hint_solved"
            elif rev:
                outcome = "open_at_review"
            else:
                outcome = "open"
            rows.append({
                "lesson": r.get("lesson"), "band": bands.get(r.get("lesson"), ""), "exercise": ex, "step": i + 1,
                "sheet": s.get("sheet", ""), "cells": " ".join(s.get("cells") or []),
                "started": yn(i in started), "hinted": yn(hinted), "answered": yn(ans),
                "tried_before_answer": "",  # filled by set_tried below
                "tried_formula": yn(typed) if ans else "",
                "seconds_before_answer": secs(active_ms(times, S, ans["t_ms"])[0]) if ans and S is not None else "",
                "first_own_formula_s": secs(active_ms(times, S, f_after["t_ms"])[0]) if f_after else "",
                "own_formula_before_start": yn(before_start) if S is not None else "",
                "hint_to_answer_s": secs(ans["t_ms"] - hint["t_ms"]) if hinted and ans and hint["t_ms"] <= ans["t_ms"] else "",
                "first_hint_s": secs(active_ms(times, S, hint["t_ms"])[0]) if hinted and S is not None else "",
                "first_chat_s": secs(active_ms(times, S, chat["t_ms"])[0]) if chat else "",
                "solved": yn(own), "solved_with_hint_alone": yn(hint_alone), "solved_no_hint": yn(no_hint),
                "solved_after_answer": yn(after), "formula_edits_in_cells": len(edits), "outcome": outcome,
                "mistakes": step_mistakes(mine, i),
            })
    if reviewed:
        warn("log has review_requested (interactive answer review): how the review counts is not settled, so the hint-alone and answer-without-trying rates still use the "
             "old formulas; steps open at the review are labelled open_at_review and are not counted as answers")
    rows.sort(key=lambda x: (lesson_n(x["lesson"]), x["exercise"], x["step"]))
    set_tried(rows, t_s)
    return rows


# ---- per lesson ----------------------------------------------------------------
def condition_of(events, L, group):
    ls = first(events, "lesson_started", lesson=L)
    if ls and ls.get("condition"):
        return ls["condition"]
    e = next((e for e in events if e.get("lesson") == L and e.get("condition")), None)
    if e:
        return e["condition"]
    return "Doing" if (lesson_n(L) % 2 == 1) == (group == "A") else "Text"  # same rule as rule_condition


def quiz_counts(qs):
    right = sum(1 for q in qs if q.get("correct") is True)
    blank = sum(1 for q in qs if q.get("answer") is None)
    return right, len(qs) - right - blank, blank


def lesson_start(events, L, cond):
    """(t_ms when the lesson's content was ready, ms of wait to subtract, [(start, end)] spans of that wait), or
    (None, None, None) if unknown.
    Text: first document_ready. Doing: first exercise_ready, minus the replacement waits and the Finish reply wait:
    for each "Get a new exercise" click the time to the next exercise_ready, and the time from the last
    finish_requested to lesson_done. Older logs with no document_ready and no click line give
    (None, None, None): no estimate. The spans are skipped by active_ms."""
    if cond == "Text":
        d = first(events, "document_ready", lesson=L)
        return (d["t_ms"], 0, []) if d else (None, None, None)
    ready = [e for e in events if e["type"] == "exercise_ready" and e.get("lesson") == L]
    if not ready:
        return None, None, None
    dn = first(events, "lesson_done", lesson=L)
    # "Try a new exercise" after the review comes after lesson_done: not lesson time
    clicks = [e for e in events if e["type"] == "new_exercise_requested" and e.get("lesson") == L
              and not (dn and e["t_ms"] > dn["t_ms"])]
    replaced = len({e.get("exercise") for e in ready}) - 1
    if len(clicks) < replaced:
        return None, None, None
    spans = []
    for c in clicks:
        nxt = next((r for r in ready if r["t_ms"] >= c["t_ms"]), None)
        if nxt is None:
            return None, None, None
        spans.append((c["t_ms"], nxt["t_ms"]))
    # review logs have no finish_requested; lesson time ends at the review click, so there is no wait to subtract
    fin = None if first(events, "review_requested", lesson=L) else finish_span(events, L)
    if fin:
        spans.append(fin)
    return ready[0]["t_ms"], sum(b - a for a, b in spans), spans


def review_cols(events, all_events, L):
    """Review columns of lesson L (first review only). events = practice tries dropped,
    all_events = with them (for n_tries). Blank when the log has no review."""
    req = first(events, "review_requested", lesson=L)
    after = [e for e in events if req and e.get("lesson") == L and e["t_ms"] >= req["t_ms"]]
    rd = first(after, "review_ready")
    end = next((e for e in after if e["type"] in ("review_completed", "review_abandoned")), None)
    dn = first(events, "lesson_done", lesson=L)
    tries = [e["try"] for e in all_events if e.get("lesson") == L and isinstance(e.get("try"), int)]
    return {
        "review_trigger": req.get("trigger", "") if req else "",
        "review_wait_s": secs(rd.get("wait_ms")) if rd else "",
        "review_watch_s": secs(end["t_ms"] - req["t_ms"]) if end else "",
        "review_source": rd.get("source", "") if rd else "",
        "review_end": ("completed" if end["type"] == "review_completed" else f"abandoned:{end.get('reason', '')}")
                      if end else "",
        "done_via": (dn.get("via") or "") if dn else "",
        "n_tries": max(tries) if tries else "",
    }


def per_lessons(events, steps, group, bands):
    all_events, events = events, first_try(events)
    lessons = sorted({e.get("lesson") for e in events if e["type"] in ("lesson_started", "lesson_done")}, key=lesson_n)
    times = sorted(e["t_ms"] for e in events)
    rows = []
    for L in lessons:
        st = first(events, "lesson_started", lesson=L)
        dn = first(events, "lesson_done", lesson=L)
        cond = condition_of(events, L, group)
        m = mins(st and st["t_ms"], dn and dn["t_ms"])
        start, wait, spans = lesson_start(events, L, cond)
        lm = round((dn["t_ms"] - start - wait) / 60000, 1) if start is not None and dn else None
        nb, k = active_ms(times, start, dn["t_ms"], spans) if lm is not None else (None, 0)
        rd = first(events, "document_ready" if cond == "Text" else "exercise_ready", lesson=L) if start is not None else None
        qs = [e for e in events if e["type"] == "quiz_answered" and e.get("lesson") == L]
        qr, qw, qb = quiz_counts(qs) if qs else ("", "", "")
        ls = [s for s in steps if s["lesson"] == L]
        words, budget = (rd.get("words", ""), rd.get("word_budget", "")) if rd and cond == "Text" else ("", "")
        rows.append({
            "lesson": L, "band": bands.get(L, ""), "condition": cond,
            "started_ts": st["ts"] if st else "", "done_ts": dn["ts"] if dn else "",
            "ready_ts": rd["ts"] if rd else "",
            # text length from document_ready; "" for Doing and for older logs without it
            "text_words": words, "text_points": rd.get("n_points", "") if words != "" else "",
            "text_tables": rd.get("n_tables", "") if words != "" else "",
            "text_over_budget": yn(words > budget) if words != "" and budget != "" else "",
            "lesson_minutes": "" if lm is None else lm,
            "lesson_minutes_no_breaks": "" if lm is None else round(nb / 60000, 1),
            "breaks": "" if lm is None else k,
            "wait_subtracted_minutes": round(wait / 60000, 1) if start is not None else "",
            "minutes_with_wait": "" if m is None else m,
            "completed": yn(dn), "n_steps": len(ls) if cond == "Doing" else "",
            "hints": sum(s["hinted"] == "yes" for s in ls) if cond == "Doing" else "",
            "answers": sum(s["answered"] == "yes" for s in ls) if cond == "Doing" else "",
            "quiz_right": qr, "quiz_wrong": qw, "quiz_blank": qb,
            "chat_user_msgs": sum(1 for e in events if e["type"] == "chat_message" and e.get("role") == "user"
                                  and e.get("lesson") == L),
            "paas": "",
            "steps_open_at_finish": steps_open_at_finish(steps, L, cond, dn),
            **review_cols(events, all_events, L),
        })
    return rows


# ---- per participant -------------------------------------------------------------
def per_participant(events, steps, lessons):
    # The hint-alone and answer-without-trying rates below are the pre-review formulas: they do not count the review yet.
    events = first_try(events)
    started = [s for s in steps if s["started"] == "yes"]
    hinted = [s for s in steps if s["hinted"] == "yes"]
    alone = [s for s in hinted if s["outcome"] == "hint_alone"]
    then_ans = [s for s in hinted if s["answered"] == "yes"]
    no_hint = [s for s in steps if s["solved_no_hint"] == "yes"]
    answers = [s for s in steps if s["answered"] == "yes"]
    wt = [s for s in answers if s["tried_before_answer"] == "no"]
    wt_old = [s for s in answers if s["tried_formula"] == "no"]
    fast = [s for s in answers if s["hint_to_answer_s"] != "" and float(s["hint_to_answer_s"]) < FAST_HINT_S]
    doing = [l for l in lessons if l["condition"] == "Doing"]
    text = [l for l in lessons if l["condition"] == "Text"]
    qs = [e for e in events if e["type"] == "quiz_answered"]
    qr, qw, qb = quiz_counts(qs)
    chat = [e for e in events if e["type"] == "chat_message"]
    r2, r2d = rate(len(alone), len(hinted))
    c2, c2d = rate(len(no_hint), len(started))
    r3, r3d = rate(len(wt), len(started))
    r3o, r3od = rate(len(wt_old), len(started))
    fs, fsd = rate(len(fast), len(answers))
    gone = superseded(events)

    def total(ls, col, strict):
        """Sum over completed lessons. strict: blank when one of them has no value (a part sum would mislead)."""
        done = [l for l in ls if l["completed"] == "yes"]
        if strict and any(l[col] == "" for l in done):
            return ""
        return round(sum(l[col] for l in done if l[col] != ""), 1)
    return {
        "lessons_started": sum(1 for l in lessons if l["started_ts"]), "lessons_done": sum(l["completed"] == "yes" for l in lessons),
        "doing_lessons": len(doing), "text_lessons": len(text),
        "doing_done": sum(l["completed"] == "yes" for l in doing), "text_done": sum(l["completed"] == "yes" for l in text),
        "exercises_left_out": len(gone), "steps_left_out": sum(gone.values()),
        "steps_started": len(started), "hinted_steps": len(hinted), "hint_alone": len(alone),
        "hint_then_answer": len(then_ans), "hinted_open": len(hinted) - len(alone) - len(then_ans),
        "hint_alone_rate": f"{r2} = {r2d}" if r2 else "", "hint_alone_rate_num": f"{len(alone) / len(hinted):.4f}" if hinted else "",
        "no_hint_solved": len(no_hint),
        "no_hint_share": f"{c2} = {c2d}" if c2 else "",
        "answers_total": len(answers), "answers_without_trying": len(wt), "no_try_rate": f"{r3} = {r3d}" if r3 else "",
        "answers_without_trying_old_rule": len(wt_old), "no_try_rate_old_rule": f"{r3o} = {r3od}" if r3o else "",
        "answers_fast_after_hint": len(fast), "fast_after_hint_share": f"{fs} = {fsd}" if fs else "",
        "minutes_doing_total": total(doing, "lesson_minutes", True),
        "minutes_text_total": total(text, "lesson_minutes", True),
        "minutes_doing_total_with_wait": total(doing, "minutes_with_wait", False),
        "minutes_text_total_with_wait": total(text, "minutes_with_wait", False),
        "quiz_right": qr, "quiz_wrong": qw, "quiz_blank": qb,
        "doing_chat_user_msgs": sum(1 for e in chat if e.get("role") == "user" and e.get("condition") == "Doing"),
        "text_chat_user_msgs": sum(1 for e in chat if e.get("role") == "user" and e.get("condition") == "Text"),
        "chat_fallback_replies": sum(1 for e in chat if e.get("role") == "assistant" and (e.get("text") or "").strip() == FALLBACK),
        "paas_mean": "", **{c: "" for c in FINAL_COLS},
        **mistake_counts(steps),
    }


# ---- final test -------------------------------------------------------------
FINAL_COLS = ["final_doing_pct", "final_text_pct", "final_doing_pct_all", "final_text_pct_all", "final_score_0_4",
              "final_score_done", "final_not_attempted", "final_submit_reason", "final_minutes"]


def truthy(v):
    return v is True or str(v).strip().lower() in ("yes", "true", "1")


def rule_condition(L, group):
    """Odd lessons Doing for group A, even lessons Doing for group B."""
    return "Doing" if (lesson_n(L) % 2 == 1) == (group == "A") else "Text"


def final_items(events, group):
    """test_item_result rows, one per item (finalize may log twice: the first is kept). Keys match FINAL_ITEM_COLS
    (minus source). Warns when a condition breaks rule_condition or lesson_done disagrees with the lesson_done lines of the log
    (before the test was confirmed or started)."""
    start = first(events, "test_confirmed") or first(events, "test_started")
    done = {e.get("lesson") for e in events if e["type"] == "lesson_done" and (not start or e["t_ms"] <= start["t_ms"])}
    rows = {}
    for e in events:
        if e["type"] != "test_item_result":
            continue
        it = e.get("item")
        row = {
            "participant_id": e.get("participant_id", e.get("participant")), "group": group, "item": it,
            "item_order": e.get("item_order", ""), "lesson": e.get("lesson", ""), "condition": e.get("condition", ""),
            "lesson_done": yn(truthy(e.get("lesson_done"))), "right": yn(truthy(e.get("right"))),
            "attempted": yn(truthy(e.get("attempted"))), "status": e.get("status", ""),
            "content": e.get("content", e.get("raw", "")), "time_on_item_ms": e.get("time_on_item_ms", ""),
            "snapshot_source": e.get("snapshot_source", ""), "item_source": e.get("source", ""),
        }
        if it in rows:
            if rows[it]["right"] != row["right"]:
                warn(f"item {it}: test_item_result logged more than once with different marks; keeping the first")
            continue
        rows[it] = row
    out = sorted(rows.values(), key=lambda r: (num(r["item_order"]) if r["item_order"] != "" else 99, str(r["item"])))
    for r in out:
        want = rule_condition(r["lesson"], group)
        if r["condition"] != want:
            warn(f"item {r['item']} ({r['lesson']}): condition {r['condition']} but the group rule gives {want} for group {group}")
        if (r["lesson_done"] == "yes") != (r["lesson"] in done):
            warn(f"item {r['item']} ({r['lesson']}): lesson_done {r['lesson_done']} but the log has "
                 f"{'a' if r['lesson'] in done else 'no'} lesson_done line before the test")
    return out


def pct(rows):
    return round(100 * sum(r["right"] == "yes" for r in rows) / len(rows), 1) if rows else ""


def final_scores(events, items):
    """The FINAL_COLS of one participant. Final test by condition, main: items whose lesson was done; *_all: all items by assigned
    condition. Answer-without-trying comparison, main: final_score_0_4 over all items; final_score_done: finished lessons only. All blank with
    no items (old logs)."""
    if not items:
        return {c: "" for c in FINAL_COLS}
    done = [r for r in items if r["lesson_done"] == "yes"]
    st, sub = first(events, "test_started"), first(events, "test_submitted")
    m = mins(st and st["t_ms"], sub and sub["t_ms"])
    return {
        "final_doing_pct": pct([r for r in done if r["condition"] == "Doing"]),
        "final_text_pct": pct([r for r in done if r["condition"] == "Text"]),
        "final_doing_pct_all": pct([r for r in items if r["condition"] == "Doing"]),
        "final_text_pct_all": pct([r for r in items if r["condition"] == "Text"]),
        "final_score_0_4": sum(r["right"] == "yes" for r in items),
        "final_score_done": sum(r["right"] == "yes" for r in done),
        "final_not_attempted": sum(r["attempted"] != "yes" for r in items),
        "final_submit_reason": (sub.get("reason") or "") if sub else "",
        "final_minutes": "" if m is None else m,
    }


def wilcoxon_exact(diffs):
    """Two-sided exact Wilcoxon signed-rank p: zeros dropped, average ranks for ties, all 2^n sign patterns
    enumerated. None when no non-zero difference is left."""
    d = [float(x) for x in diffs if float(x) != 0]
    n = len(d)
    if not n:
        return None
    if n > 20:
        raise ValueError("wilcoxon_exact: more than 20 non-zero differences")
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    mid = sum(ranks) / 2
    obs = abs(sum(r for r, x in zip(ranks, d) if x > 0) - mid)
    hits = sum(abs(sum(r for b, r in enumerate(ranks) if mask >> b & 1) - mid) >= obs - 1e-9 for mask in range(2 ** n))
    return hits / 2 ** n


def cond_compare(people, doing="final_doing_pct", text="final_text_pct"):
    """Counts better with Doing / better with Text / tied / not comparable (a side with no item), the per-student
    differences (Doing - Text) and the exact Wilcoxon p."""
    c = {"doing": 0, "text": 0, "tied": 0, "not_comparable": 0}
    diffs = []
    for p in people:
        a, b = p.get(doing, ""), p.get(text, "")
        if a == "" or b == "":
            c["not_comparable"] += 1
            continue
        x = float(a) - float(b)
        diffs.append(x)
        c["doing" if x > 0 else "text" if x < 0 else "tied"] += 1
    return {**c, "diffs": diffs, "p": wilcoxon_exact(diffs)}


def has_final(people):
    return any(p.get("final_score_0_4", "") != "" for p in people)


def cond_lines(people):
    out = []
    for title, cols in (("Main (only items whose lesson was done):", ("final_doing_pct", "final_text_pct")),
                        ("Secondary (all items, by assigned condition):", ("final_doing_pct_all", "final_text_pct_all"))):
        r = cond_compare(people, *cols)
        p = "not computable (all tied or not comparable)" if r["p"] is None else f"{r['p']:.4f}"
        out += [title, f"- better with Doing {r['doing']}, better with Text {r['text']}, tied {r['tied']}, "
                f"not comparable {r['not_comparable']}", f"- Wilcoxon signed-rank, exact, two-sided (zeros dropped): p = {p}", ""]
    out.append("Per student (% right Doing / Text; main, then all items):")
    for p in people:
        f = lambda v: "-" if v == "" else f"{v:g}"
        out.append(f"- {p['source']}: {f(p.get('final_doing_pct', ''))} / {f(p.get('final_text_pct', ''))}; all "
                   f"{f(p.get('final_doing_pct_all', ''))} / {f(p.get('final_text_pct_all', ''))}")
    return out


def scores_text(members, people):
    by = {p["source"]: p for p in people}
    xs = [by[m]["final_score_0_4"] for m in members if m in by and by[m].get("final_score_0_4", "") != ""]
    return f"mean {statistics.mean(xs):.2f}, range {min(xs)}-{max(xs)} (n = {len(xs)})" if xs else "empty"


# ---- summary ------------------------------------------------------------------------
def no_try_split_never(rated):
    """Split 1. rated = [(source, rate)] -> (rule_text, {source: label})."""
    return ("Split 1, 'never' vs 'at least once': rate 0 = never.",
            {src: "never" if r == 0 else "at least once" for src, r in rated})


def no_try_split_middle(rated):
    """Split 2: at the middle value; students tied at the middle go to 'often'."""
    if not rated:
        return "Split 2, at the middle: no student has a step started.", {}
    rs = sorted(r for _, r in rated)
    cut = rs[len(rs) // 2]
    return (f"Split 2, at the middle (rate below {cut:.2f} = rarely); students tied at the middle value go to 'often'.",
            {src: "rarely ask" if r < cut else "often ask" for src, r in rated})


def rated_people(people):
    return [(p["source"], p["_no_try"]) for p in people if p["_no_try"] is not None]


def mean_median(rates):
    return f"{statistics.mean(rates):.2f}, median {statistics.median(rates):.2f}" if rates else "none"


def student_rates(steps, band=None):
    """{source: hint-alone rate} over students with at least one hinted step (in the band, if given)."""
    by = {}
    for s in steps:
        if s["hinted"] == "yes" and (band is None or s["band"] == band):
            by.setdefault(s["source"], []).append(s["outcome"] == "hint_alone")
    return {src: sum(v) / len(v) for src, v in by.items()}


def no_try_sweep(people, steps):
    """Per T in SWEEP_SECONDS and per student, the answer-without-trying rate and both splits.
    T = 0 is the old rule (formula only)."""
    out = []
    for T in SWEEP_SECONDS:
        rows, rated = [], []
        for p in people:
            mine = [s for s in steps if s.get("source", p["source"]) == p["source"] and s["answered"] == "yes"]
            wt = sum(not tried_before_answer(s["tried_formula"] == "yes", num(s["seconds_before_answer"]), T) for s in mine)
            n = p["steps_started"]
            r = wt / n if n else None
            if r is not None:
                rated.append((p["source"], r))
            rows.append({"source": p["source"], "participant_id": p["participant_id"], "tried_seconds": T,
                         "answers_without_trying": wt, "steps_started": n, "no_try_rate_num": "" if r is None else f"{r:.4f}",
                         "_rate": r})
        never, middle = no_try_split_never(rated)[1], no_try_split_middle(rated)[1]
        for row in rows:
            row["no_try_group_never"], row["no_try_group_middle"] = never.get(row["source"], ""), middle.get(row["source"], "")
        out += rows
    return out


def quart(xs):
    """'none'; 'n = 1, 25th percentile x s, median x s'; else with the range. Values in seconds."""
    xs = [float(x) for x in xs]
    if not xs:
        return "none"
    if len(xs) == 1:
        return f"n = 1, 25th percentile {xs[0]:.1f} s, median {xs[0]:.1f} s"
    q = statistics.quantiles(xs, n=4, method="inclusive")[0]
    return (f"n = {len(xs)}, 25th percentile {q:.1f} s, median {statistics.median(xs):.1f} s, "
            f"range {min(xs):.1f}-{max(xs):.1f} s")


def no_try_block(people, steps, t_info):
    """The answer-without-trying part of summary.md."""
    T, n, ok = t_info
    out = ['## Answer without trying: "Show answer" ' + NO_TRY_WORDS.replace("T seconds", f"{T:g} seconds"), "",
           f"Tried first means: a formula typed in one of the step's own cells before 'Show answer', and at least {T:g} s "
           "on the step before 'Show answer'.", ""]
    if ok:
        out.append(f"T = {T:g} s, computed: 25th percentile of step start to first own formula on {n} steps solved with "
                   "no help, all participants, from the event logs only (no test score read).")
    else:
        out.append(f"T = {T:g} s (fallback): only {n} steps solved with no help, fewer than {MIN_T_STEPS}, so T was not "
                   "computed.")
    out += ["", "Step start: step 1 = exercise_ready of the kept exercise; later steps = the previous step's first "
            "step_solved or first answer_requested, whichever is first. Time on a step leaves out breaks (a gap of more "
            "than 5 min with no logged event).", "",
            "Per student (answers without trying / steps started):"]
    for p in people:
        out.append(f"- {p['source']}: {p['no_try_rate'] or 'no step started'} (answers {p['answers_total']})")
    rated = rated_people(people)
    for split, names in ((no_try_split_never, ("never", "at least once")), (no_try_split_middle, ("rarely ask", "often ask"))):
        rule, labels = split(rated)
        out += ["", rule]
        for name in names:
            members = [src for src, _ in rated if labels.get(src) == name]
            out.append(f"- {name}: {', '.join(members) or 'none'}; final score (0-4) mean and range: "
                       f"{scores_text(members, people)}")
    out += ["", "Each student's rate is also a number in participants.csv (no_try_rate_num), for the final-test comparison."]

    sweep = no_try_sweep(people, steps)
    srcs = [p["source"] for p in people]
    out += ["", "Sweep of T (answer-without-trying rate per student):", "",
            "| T (s) | " + " | ".join(srcs) + " | never | at the middle |",
            "|---" * (len(srcs) + 3) + "|"]
    for T_ in SWEEP_SECONDS:
        rows = [r for r in sweep if r["tried_seconds"] == T_]
        rates = sorted(r["_rate"] for r in rows if r["_rate"] is not None)
        cut = f"{rates[len(rates) // 2]:.2f}" if rates else "none"
        never = [r["source"] for r in rows if r["no_try_group_never"] == "never"]
        rarely = [r["source"] for r in rows if r["no_try_group_middle"] == "rarely ask"]
        out.append(f"| {T_} | " + " | ".join("" if r["_rate"] is None else f"{r['_rate']:.2f}" for r in rows)
                   + f" | {', '.join(never) or 'none'} | (cut {cut}): rarely ask {', '.join(rarely) or 'none'} |")
    out += ["", "T = 0 is the old rule (formula only). Per student and T in no_try_sweep.csv.", "",
            "Old rule (formula only), as a check:"]
    for p in people:
        out.append(f"- {p['source']}: {p['no_try_rate_old_rule'] or 'no step started'}")
    out += ["", '"Show answer" less than 5 s after the hint (clock time):']
    for p in people:
        out.append(f"- {p['source']}: {p['fast_after_hint_share'] or 'no answers'}")
    k, a = sum(p["answers_fast_after_hint"] for p in people), sum(p["answers_total"] for p in people)
    r, d = rate(k, a)
    out.append(f"- pooled: {r + ' = ' + d if r else 'no answers'}")

    col = lambda c, rows: [s[c] for s in rows if s[c] != ""]
    a1 = [s for s in steps if s["outcome"] == "no_hint_solved" and s["own_formula_before_start"] != "yes"]
    answered = [s for s in steps if s["answered"] == "yes"]
    h2a = col("hint_to_answer_s", steps)
    out += ["", "Timings; breaks left out except hint to answer:",
            f"- Step start to first own formula, steps solved with no help (sets T): {quart(col('first_own_formula_s', a1))}",
            f"- Step start to 'Show answer', answered steps: {quart(col('seconds_before_answer', answered))}",
            f"- Step start to first hint: {quart(col('first_hint_s', steps))}",
            f"- Step start to first exercise chat message: {quart(col('first_chat_s', steps))}",
            f"- Hint to 'Show answer', clock time: {quart(h2a)}; under 5 s: "
            f"{sum(float(x) < FAST_HINT_S for x in h2a)}",
            f"- Own formula typed before the step start (left out of the line that sets T): "
            f"{sum(s['own_formula_before_start'] == 'yes' for s in steps)} steps",
            f"- Answered steps with no known start (formula part only): "
            f"{sum(s['seconds_before_answer'] == '' for s in answered)}"]
    return out


def summary(people, steps, lessons, folders, t_info=None):
    t_info = t_info or computed_t(steps)
    out = ["# Analysis summary", "",
            f"Participants: {len(people)}. Folders: {', '.join(folders)}.", ""]

    out += ["## Hint alone", ""]
    hinted = [s for s in steps if s["hinted"] == "yes"]
    alone = [s for s in hinted if s["outcome"] == "hint_alone"]
    r, d = rate(len(alone), len(hinted))
    out.append(f"Overall (pooled): solved with hint alone / hinted steps = {r or '0/0'}" + (f" = {d}" if d else ""))
    sr = student_rates(steps)
    out.append(f"Mean of per-student rates: {mean_median(list(sr.values()))} ({len(sr)} students with a hinted step; "
               f"{len(people) - len(sr)} with none, left out)")
    out += ["", "Per band (pooled n/N; mean and median of per-student rates):"]
    for band in ("Foundational", "Intermediate", "Advanced"):
        h = [s for s in hinted if s["band"] == band]
        r, d = rate(sum(s["outcome"] == "hint_alone" for s in h), len(h))
        sr = student_rates(steps, band)
        out.append(f"- {band}: {r or '0/0'}" + (f" = {d}" if d else "")
                   + f"; mean {mean_median(list(sr.values()))} ({len(sr)} students with a hinted step in this band)")
    out += ["", "Per student:"]
    for p in people:
        out.append(f"- {p['source']} (ID {p['participant_id']}, group {p['group']}): {p['hint_alone_rate'] or 'no hinted step'}"
                   f"; answer after hint {p['hint_then_answer']}, still open {p['hinted_open']}")
    st = [s for s in steps if s["started"] == "yes"]
    r, d = rate(sum(s["solved_no_hint"] == "yes" for s in steps), len(st))
    out += ["", f"Context: steps solved with no hint / steps started = {r or '0/0'}" + (f" = {d}" if d else "")
            + " (pooled); per student in participants.csv (no_hint_share).", ""]

    out += no_try_block(people, steps, t_info)
    if has_final(people):
        out += ["", "Final test score per student (rate; score 0-4 all items = main; score on finished lessons only "
                "= secondary). Scatter data in no_try_scatter.csv:"]
        for p in people:
            out.append(f"- {p['source']}: rate {p['no_try_rate_num'] or 'none'}; score {p['final_score_0_4']}"
                       f"; finished lessons only {p['final_score_done']}" if p.get("final_score_0_4", "") != ""
                       else f"- {p['source']}: no final test")
        out.append("")
    else:
        out += ["", "Answer without trying needs the final test; no score, no comparison.", ""]

    out += ["## Final test by condition", ""] + (cond_lines(people) if has_final(people) else ["Not computable: needs the final test."])
    out += ["", "Condition per student for the test lessons " + ", ".join(TEST_LESSONS) + ":"]
    for p in people:
        tags = []
        for L in TEST_LESSONS:
            row = next((l for l in lessons if l["source"] == p["source"] and l["lesson"] == L), None)
            cond = row["condition"] if row else rule_condition(L, p["group"]) + " (rule)"
            tags.append(f"{L} {cond}")
        out.append(f"- {p['source']}: " + ", ".join(tags))
    out.append("")

    out += ["## Also recorded", "", "Lessons completed of 10:"]
    for p in people:
        out.append(f"- {p['source']}: {p['lessons_done']}/10 (Doing {p['doing_done']}, Text {p['text_done']})")
    out += ["", "Mistakes per student (started steps with that kind, from step_checked) and steps open at Finish:"]
    for p in people:
        open_n = sum(l["steps_open_at_finish"] for l in lessons
                     if l["source"] == p["source"] and l["steps_open_at_finish"] != "")
        out.append(f"- {p['source']}: " + ", ".join(f"{m} {p[f'mistakes_{m}']}" for m in MISTAKES)
                   + f"; steps open at Finish {open_n}")
    out.append("Doing lessons end at Finish, with the Finish reply wait left out; "
               "logs from older app versions, before Finish ended the lesson, end at the last step done.")
    left = [f"{p['source']} {p['exercises_left_out']} ({p['steps_left_out']} steps)" for p in people if p["exercises_left_out"]]
    out += ["", "Exercises left out (replaced by 'Get a new exercise'): "
            + (", ".join(left) + "; others none." if left else "none.")]
    for title, col in (("Lesson time in minutes (from content ready to lesson_done), completed lessons:", "lesson_minutes"),
                       ("Including the generation wait (lesson_started to lesson_done), completed lessons:",
                        "minutes_with_wait")):
        out += ["", title]
        for cond in ("Doing", "Text"):
            done = [l for l in lessons if l["condition"] == cond and l["completed"] == "yes"]
            m = [l[col] for l in done if l[col] != ""]
            out.append(f"- {cond}: " + (f"median {statistics.median(m):.1f}, range {min(m):.1f}-{max(m):.1f}, n = {len(m)}"
                                        if m else "none") + f"; n empty: {len(done) - len(m)}")
    out += ["", "Lesson time with breaks left out (gaps of more than 5 min with no logged event), completed lessons:"]
    for cond in ("Doing", "Text"):
        done = [l for l in lessons if l["condition"] == cond and l["completed"] == "yes"]
        m = [l["lesson_minutes_no_breaks"] for l in done if l["lesson_minutes_no_breaks"] != ""]
        out.append(f"- {cond}: " + (f"median {statistics.median(m):.1f}, range {min(m):.1f}-{max(m):.1f}, n = {len(m)}"
                                    if m else "none") + f"; n empty: {len(done) - len(m)}")
    br = [l["breaks"] for l in lessons if l["completed"] == "yes" and l.get("breaks") not in ("", None)]
    out.append(f"- breaks left out: {sum(br)} in {sum(1 for b in br if b)} lessons")
    text_rows = [l for l in lessons if l["condition"] == "Text"]
    w = [l["text_words"] for l in text_rows if l["text_words"] != ""]
    over = sum(l["text_over_budget"] == "yes" for l in text_rows)
    out += ["", f"Text length (words, from document_ready): "
            + (f"median {statistics.median(w):g}, range {min(w)}-{max(w)}, n = {len(w)}" if w else "none")
            + f"; over the {TEXT_WORD_BUDGET} budget: {over}; n empty: {len(text_rows) - len(w)}",
            "Empty for Text lessons logged by app versions without a document_ready line."]
    out += ["", "Note: lesson time starts at the first exercise_ready (Doing) or document_ready (Text). The wait for a "
            "replacement exercise ('Get a new exercise', click to the next exercise_ready) is left out; time on the replaced "
            "exercise counts, and so do the waits for chat replies; breaks count in lesson_minutes and are left out of "
            "lesson_minutes_no_breaks. A Text lesson logs almost nothing while the student reads (chat only; quiz answers "
            "are written at Submit), so reading of more than 5 min is cut from the no-breaks time: it is unreliable for Text. Empty when the start is not in the log: Text "
            "lessons and replaced exercises logged by app versions without a document_ready or click line; "
            "the time is not estimated.",
            "", "Paas mental effort: not collected.",
            "", "Quiz counts: right, wrong (answered but wrong) and blank are separate; blank also counts as wrong in the app.", ""]
    return "\n".join(out)


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def compute(folders, bands=None):
    """Pass 1 (steps of every folder, so T is computed once from all logs; no test score is read) and pass 2 (the
    tried rule at T, lessons, participants, final items). Returns {people, steps, lessons, items, t_info, loaded,
    used}; steps/lessons/items rows carry source and participant_id. loaded = [(source, events, pid,
    group, steps)] for folders with events."""
    bands = load_bands() if bands is None else bands
    loaded = []
    for folder in folders:
        events = load(folder)
        if events is None:
            continue
        pid, group = identity(folder, events)
        loaded.append((Path(folder).name, events, pid, group, per_steps(events, bands)))
    t_info = computed_t([s for *_, steps in loaded for s in steps])
    T = t_info[0]

    people, all_steps, all_lessons, all_items, used = [], [], [], [], []
    for src, events, pid, group, steps in loaded:
        set_tried(steps, T)
        lessons = per_lessons(events, steps, group, bands)
        base = {"source": src, "participant_id": pid}
        items = final_items(events, group)
        p = {**base, "group": group, **per_participant(events, steps, lessons), **final_scores(events, items)}
        all_items += [{**base, **r} for r in items]
        started = sum(s["started"] == "yes" for s in steps)
        p["_no_try"] = p["answers_without_trying"] / started if started else None
        p["no_try_rate_num"] = f"{p['_no_try']:.4f}" if started else ""
        p["no_try_tried_seconds"] = f"{T:g}"
        people.append(p)
        all_steps += [{**base, **s} for s in steps]
        all_lessons += [{**base, **l} for l in lessons]
        used.append(src)
    return {"people": people, "steps": all_steps, "lessons": all_lessons, "items": all_items, "t_info": t_info,
            "loaded": loaded, "used": used}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)
    bands = load_bands()

    r = compute(args.folders, bands)
    people, all_steps, all_lessons, all_items, used, t_info = (r["people"], r["steps"], r["lessons"], r["items"],
                                                               r["used"], r["t_info"])
    if not people:
        print("ERROR: no folder with events", file=sys.stderr)
        return 2

    seen = {}
    for p in people:
        if p["participant_id"] in seen:
            warn(f"participant_id {p['participant_id']} in both {seen[p['participant_id']]} and {p['source']}")
        seen.setdefault(p["participant_id"], p["source"])

    rated = rated_people(people)
    never, middle = no_try_split_never(rated)[1], no_try_split_middle(rated)[1]
    for p in people:
        p["no_try_group_never"], p["no_try_group_middle"] = never.get(p["source"], ""), middle.get(p["source"], "")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "participants.csv", PARTICIPANT_COLS, people)
    write_csv(out / "steps.csv", STEP_COLS, all_steps)
    write_csv(out / "lessons.csv", LESSON_COLS, all_lessons)
    write_csv(out / "no_try_sweep.csv", SWEEP_COLS, no_try_sweep(people, all_steps))
    write_csv(out / "final_items.csv", FINAL_ITEM_COLS, all_items)
    write_csv(out / "no_try_scatter.csv", SCATTER_COLS, [p for p in people if p["final_score_0_4"] != ""])
    text = summary(people, all_steps, all_lessons, used, t_info)
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote participants.csv, steps.csv, lessons.csv, no_try_sweep.csv, final_items.csv, no_try_scatter.csv, "
          f"summary.md to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
