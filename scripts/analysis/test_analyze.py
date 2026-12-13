#!/usr/bin/env python3
"""Small made-up log for analyze.py. Run: python3 scripts/analysis/test_analyze.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze  # noqa: E402

BASE = {"participant_id": 3, "group": "A", "lesson": "L1", "condition": "Doing", "exercise": "ex1"}


def ev(t, t_ms, **kw):
    return {"type": t, "ts": f"t{t_ms}", "t_ms": t_ms, **BASE, **kw}


steps = [{"index": i, "sheet": "S", "cells": [c], "goal": ""} for i, c in enumerate(["A1", "B1:B2", "C1", "D1", "E1"])]
log = [
    ev("lesson_started", 0, exercise=None, step=0),
    ev("exercise_ready", 10, step=0, n_steps=5, steps=steps),
    # step 1: hint, then solved, no answer -> hint alone
    ev("hint_requested", 20, step=0), ev("step_solved", 30, step=0, hinted=True),
    # step 2: answer with no formula in its cells (a formula elsewhere does not count) -> without trying;
    # then solved after the answer
    ev("cell_edit", 35, sheet="S", cell="Z9", content="=1", is_formula=True),
    ev("answer_requested", 40, step=1), ev("step_solved", 45, step=1, hinted=False),
    # step 3: formula edit logged AFTER the answer line but with an earlier t_ms -> tried first
    ev("answer_requested", 60, step=2),
    ev("cell_edit", 55, sheet="S", cell="C1", content="=SUM(A1)", is_formula=True),
    # step 4: solved with no hint; a later hint does not make it hinted
    ev("step_solved", 70, step=3, hinted=False), ev("hint_requested", 75, step=3),
    # step 5 is current but open
    ev("lesson_done", 90, step=4),
]

with tempfile.TemporaryDirectory() as d:
    (Path(d) / "events.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n")
    events = analyze.load(d)
    rows = analyze.per_steps(events, {"L1": "Foundational"})
    lessons = analyze.per_lessons(events, rows, "A", {"L1": "Foundational"})
    p = analyze.per_participant(events, rows, lessons)
    got = [(r["outcome"], r["hinted"], r["tried_before_answer"], r["solved_after_answer"], r["started"]) for r in rows]
    want = [("hint_alone", "yes", "", "no", "yes"),
            ("answer_requested", "no", "no", "yes", "yes"),
            ("answer_requested", "no", "no", "no", "yes"),     # formula typed, but 0.02 s < T 30 s
            ("no_hint_solved", "no", "", "no", "yes"),
            ("open", "no", "", "no", "yes")]
    assert got == want, got
    assert p["hint_alone_rate"] == "1/1 = 1.00", p["hint_alone_rate"]
    assert p["no_try_rate"] == "2/5 = 0.40", p["no_try_rate"]
    assert rows[2]["tried_formula"] == "yes", rows[2]
    assert p["no_try_rate_old_rule"] == "1/5 = 0.20", p["no_try_rate_old_rule"]
    assert lessons[0]["lesson_minutes_no_breaks"] == 0.0 and lessons[0]["breaks"] == 0, lessons[0]
    assert p["no_hint_solved"] == 1 and p["steps_started"] == 5, p
    assert lessons[0]["minutes_with_wait"] == 0.0 and lessons[0]["lesson_minutes"] == 0.0, lessons[0]
    assert lessons[0]["completed"] == "yes", lessons[0]
    assert analyze.load(Path(d) / "missing") is None

# L3 exercise ex-a replaced by "Get a new exercise"; only ex-b counts. No click line (an older log),
# so the lesson time is empty, never estimated; the time with the wait stays.
L3 = {"lesson": "L3"}
log2 = [
    ev("lesson_started", 0, exercise=None, step=0, **L3),
    ev("exercise_ready", 60000, exercise="ex-a", step=0, n_steps=2, steps=steps[:2], **L3),
    ev("hint_requested", 70000, exercise="ex-a", step=0, **L3),
    ev("answer_requested", 80000, exercise="ex-a", step=0, **L3),
    ev("exercise_regenerated", 150000, exercise="ex-b", step=0, old_exercise="ex-a", new_exercise="ex-b", **L3),
    ev("exercise_ready", 150000, exercise="ex-b", step=0, n_steps=3, steps=steps[:3], **L3),
    ev("step_solved", 160000, exercise="ex-b", step=0, hinted=False, **L3),
    ev("lesson_done", 270000, exercise="ex-b", step=1, **L3),
]
with tempfile.TemporaryDirectory() as d:
    (Path(d) / "events.jsonl").write_text("\n".join(json.dumps(e) for e in log2) + "\n")
    events = analyze.load(d)
    assert analyze.superseded(events) == {"ex-a": 2}
    rows = analyze.per_steps(events, {})
    lessons = analyze.per_lessons(events, rows, "A", {})
    p = analyze.per_participant(events, rows, lessons)
    assert [(r["exercise"], r["step"]) for r in rows] == [("ex-b", 1), ("ex-b", 2), ("ex-b", 3)], rows
    assert p["exercises_left_out"] == 1 and p["steps_left_out"] == 2, p
    assert p["answers_total"] == 0 and p["hinted_steps"] == 0 and p["no_try_rate"] == "0/2 = 0.00", p
    assert lessons[0]["lesson_minutes"] == "" and lessons[0]["minutes_with_wait"] == 4.5, lessons[0]
    assert p["minutes_doing_total"] == "", p
    p.update(source="P3", participant_id=3, group="A", _no_try=0.0)
    text = analyze.summary([p], rows, [dict(l, source="P3") for l in lessons], ["P3"])
    assert "Exercises left out (replaced by 'Get a new exercise'): P3 1 (2 steps); others none." in text, text


def write_log(d, events):
    (Path(d) / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")


def run_one(events, bands=None):
    with tempfile.TemporaryDirectory() as d:
        write_log(d, events)
        evs = analyze.load(d)
    rows = analyze.per_steps(evs, bands or {})
    lessons = analyze.per_lessons(evs, rows, "A", bands or {})
    return rows, lessons, analyze.per_participant(evs, rows, lessons)


def test_regen_wait_subtracted():
    """The wait from the click to the next exercise_ready is left out; time on ex-a counts."""
    log3 = sorted(log2 + [ev("new_exercise_requested", 90000, exercise="ex-a", step=0, old_exercise="ex-a", **L3)],
                  key=lambda e: e["t_ms"])
    _, lessons, p = run_one(log3)
    l = lessons[0]
    assert l["lesson_minutes"] == 2.5 and l["wait_subtracted_minutes"] == 1.0 and l["minutes_with_wait"] == 4.5, l
    assert l["ready_ts"] == "t60000", l
    assert p["minutes_doing_total"] == 2.5 and p["minutes_doing_total_with_wait"] == 4.5, p


def test_text_time_from_document_ready():
    T = {"lesson": "L2", "condition": "Text", "exercise": None, "step": None}
    log4 = [ev("lesson_started", 0, **T), ev("document_ready", 90000, **T),
            ev("quiz_answered", 200000, q_index=0, q_type="single", question="q", answer="a", correct=True, **T),
            ev("lesson_done", 210000, **T)]
    _, lessons, p = run_one(log4)
    l = lessons[0]
    assert l["condition"] == "Text" and l["lesson_minutes"] == 2.0 and l["minutes_with_wait"] == 3.5, l
    assert p["minutes_text_total"] == 2.0 and p["minutes_text_total_with_wait"] == 3.5, p
    _, lessons, p = run_one([e for e in log4 if e["type"] != "document_ready"])
    assert lessons[0]["lesson_minutes"] == "" and lessons[0]["minutes_with_wait"] == 3.5, lessons[0]
    assert p["minutes_text_total"] == "" and p["minutes_text_total_with_wait"] == 3.5, p


def person_log(pid, plan):
    """One finished Doing L1 with 5 steps. plan: list per step of 'solve', 'hint_solve', 'hint_answer', 'answer'."""
    who = {"participant_id": pid, "group": "A" if pid % 2 else "B", "exercise": f"ex{pid}"}
    out = [ev("lesson_started", 0, step=0, **dict(who, exercise=None)),
           ev("exercise_ready", 10, step=0, n_steps=5, steps=steps, **who)]
    t = 100
    for i, what in enumerate(plan):
        if what.startswith("hint"):
            out.append(ev("hint_requested", t, step=i, **who)); t += 10
        if what.endswith("answer"):
            out.append(ev("answer_requested", t, step=i, **who)); t += 10
        out.append(ev("step_solved", t, step=i, hinted=what.startswith("hint"), **who)); t += 10
    out.append(ev("lesson_done", t, step=4, **who))
    return out


def test_hint_alone_mean_median_and_both_splits():
    plans = {3: ["hint_solve", "solve", "solve", "solve", "solve"],
             5: ["hint_solve", "hint_answer", "solve", "solve", "solve"],
             7: ["answer", "answer", "solve", "solve", "solve"],
             9: ["hint_answer", "answer", "answer", "solve", "solve"]}
    with tempfile.TemporaryDirectory() as root:
        folders = []
        for pid, plan in plans.items():
            f = Path(root) / f"P{pid}"
            f.mkdir()
            write_log(f, person_log(pid, plan))
            folders.append(str(f))
        out = Path(root) / "out"
        assert analyze.main(folders + ["--out", str(out)]) == 0
        import csv
        people = list(csv.DictReader(open(out / "participants.csv", encoding="utf-8")))
        text = (out / "summary.md").read_text()
    by = {p["source"]: p for p in people}
    assert [by[f"P{i}"]["hint_alone_rate_num"] for i in (3, 5, 7, 9)] == ["1.0000", "0.5000", "", "0.0000"], people
    assert [by[f"P{i}"]["no_try_rate_num"] for i in (3, 5, 7, 9)] == ["0.0000", "0.2000", "0.4000", "0.6000"], people
    assert [by[f"P{i}"]["no_try_group_never"] for i in (3, 5, 7, 9)] == ["never"] + ["at least once"] * 3, people
    assert [by[f"P{i}"]["no_try_group_middle"] for i in (3, 5, 7, 9)] == ["rarely ask", "rarely ask", "often ask",
                                                                       "often ask"], people
    assert "= 2/4 = 0.50" in text, text
    assert "Mean of per-student rates: 0.50, median 0.50 (3 students with a hinted step; 1 with none, left out)" in text, text
    assert "Split 1, 'never' vs 'at least once'" in text and "Split 2, at the middle (rate below 0.40 = rarely" in text, text
    assert "- never: P3;" in text and "- at least once: P5, P7, P9;" in text, text
    assert "- rarely ask: P3, P5;" in text and "- often ask: P7, P9;" in text, text
    assert "Tried first means:" in text and "T = 30 s (fallback)" in text, text


def test_tried_rule_is_one_function():
    real = analyze.tried_before_answer
    analyze.tried_before_answer = lambda *a: True
    try:
        _, _, p = run_one(log)
        assert p["no_try_rate"] == "0/5 = 0.00", p["no_try_rate"]
    finally:
        analyze.tried_before_answer = real


def finish_log(open_last=True, with_request=True):
    """L1 with 4 steps; 1 solved, 2 solved, 3 answered, 4 open (the current step) at Finish."""
    st4 = steps[:4]
    out = [ev("lesson_started", 0, exercise=None, step=0),
           ev("exercise_ready", 10000, step=0, n_steps=4, steps=st4),
           ev("step_checked", 20000, step=0, status="wrong_range", cells={"A1": "wrong_range"}, trigger="button"),
           ev("step_checked", 25000, step=0, status="correct", cells={"A1": "correct"}, trigger="button"),
           ev("step_solved", 25000, step=0, hinted=False),
           ev("step_checked", 30000, step=1, status="no_formula", cells={"B1": "no_formula", "B2": "empty"}, trigger="auto"),
           ev("step_checked", 31000, step=1, status="wrong_function", cells={"B1": "wrong_function", "B2": "empty"},
              trigger="auto"),
           ev("step_checked", 40000, step=1, status="correct", cells={"B1": "correct", "B2": "correct"}, trigger="auto"),
           ev("step_solved", 40000, step=1, hinted=False),
           ev("hint_requested", 50000, step=2), ev("answer_requested", 60000, step=2),
           ev("step_checked", 70000, step=3, status="wrong_value", cells={"D1": "wrong_value"}, trigger="auto"),
           ev("cell_edit", 80000, step=3, sheet="S", cell="D1", content="=1+1", is_formula=True)]
    if with_request:
        out.append(ev("finish_requested", 100000, step=3))
    out += [ev("chat_message", 120000, step=3, where="exercise_finish", role="assistant", text="Well done.", fallback=False),
            ev("lesson_done", 120000, step=3),
            ev("cell_edit", 130000, step=3, sheet="S", cell="D1", content="=D2", is_formula=True)]
    return out


def test_mistake_kinds_per_step_and_student():
    rows, _, p = run_one(finish_log())
    assert [r["mistakes"] for r in rows] == ["wrong_range", "wrong_function no_formula", "", "wrong_value"], rows
    assert (p["mistakes_wrong_function"], p["mistakes_wrong_value"], p["mistakes_wrong_range"],
            p["mistakes_no_formula"]) == (1, 1, 1, 1), p
    rows, _, p = run_one(log)                            # an old log: no step_checked lines
    assert all(r["mistakes"] == "" for r in rows) and p["mistakes_wrong_range"] == 0, p


def test_edits_after_finish_not_counted():
    rows, _, _ = run_one(finish_log())
    assert rows[3]["formula_edits_in_cells"] == 1, rows[3]      # the edit at 130 s (after Finish) is left out


def test_steps_open_at_finish():
    rows, lessons, _ = run_one(finish_log())
    assert lessons[0]["steps_open_at_finish"] == 1 and lessons[0]["completed"] == "yes", lessons[0]
    r = rows[3]
    assert (r["started"], r["solved"], r["answered"], r["outcome"]) == ("yes", "no", "no", "open"), r
    _, lessons, _ = run_one(log)                         # old rule: done at the last step -> 1 open step (step 5)
    assert lessons[0]["steps_open_at_finish"] == 1, lessons[0]
    _, lessons, _ = run_one([e for e in finish_log() if e["type"] != "lesson_done"])
    assert lessons[0]["steps_open_at_finish"] == "", lessons[0]


def test_finish_wait_subtracted():
    _, lessons, _ = run_one(finish_log())
    l = lessons[0]
    assert l["wait_subtracted_minutes"] == 0.3 and l["lesson_minutes"] == 1.5 and l["minutes_with_wait"] == 2.0, l
    assert l["lesson_minutes_no_breaks"] == l["lesson_minutes"] and l["breaks"] == 0, l   # Finish wait skipped, no break
    _, lessons, _ = run_one(finish_log(with_request=False))
    l = lessons[0]
    assert l["wait_subtracted_minutes"] == 0.0 and l["lesson_minutes"] == 1.8, l


def test_text_length_columns():
    """document_ready carries the text length; old logs leave the four columns empty."""
    T = {"lesson": "L2", "condition": "Text", "exercise": None, "step": None}
    L = dict(words=650, n_points=4, n_tables=1, word_budget=600)

    def text_log(**fields):
        return [ev("lesson_started", 0, **T), ev("document_ready", 60000, **T, **fields), ev("lesson_done", 300000, **T)]

    for fields, want, note in ((L, (650, 4, 1, "yes"), "over the 600 budget: 1"), ({}, ("", "", "", ""), "n empty: 1")):
        rows, lessons, p = run_one(text_log(**fields))
        l = lessons[0]
        assert (l["text_words"], l["text_points"], l["text_tables"], l["text_over_budget"]) == want, l
        p.update(source="P3", participant_id=3, group="A", _no_try=0.0)
        text = analyze.summary([p], rows, [dict(l, source="P3")], ["P3"])
        line = next(x for x in text.splitlines() if x.startswith("Text length"))
        assert note in line, line
    assert "Text length (words, from document_ready): median 650, range 650-650, n = 1; over the 600 budget: 1; n empty: 0" \
        in analyze.summary([p], rows, [dict(run_one(text_log(**L))[1][0], source="P3")], ["P3"])


test_regen_wait_subtracted()
test_text_time_from_document_ready()
test_mistake_kinds_per_step_and_student()
test_edits_after_finish_not_counted()
test_steps_open_at_finish()
test_finish_wait_subtracted()
test_hint_alone_mean_median_and_both_splits()
test_tried_rule_is_one_function()
test_text_length_columns()

# ---- tried rule, computed T, breaks, sweep -------------------------------------------
def test_active_ms_break_rule():
    a = analyze.active_ms
    assert a([0, 1000, 400000, 401000], 0, 401000) == (2000, 1)
    assert a([0, 300000], 0, 300000) == (300000, 0)
    assert a([0, 300001], 0, 300001) == (0, 1)
    assert a([], 10, 5) == (0, 0)
    assert a([0, 100, 400100, 400200], 0, 400200, skip=[(100, 400100)]) == (200, 0)
    assert a([0, 10], None, 10) == (None, 0)


def tried_log():
    f = lambda t, c, v: ev("cell_edit", t, sheet="S", cell=c, content=v, is_formula=True)
    return [ev("lesson_started", 0, exercise=None, step=0), ev("exercise_ready", 10000, step=0, n_steps=5, steps=steps),
            f(15000, "A1", "=1"), ev("hint_requested", 20000, step=0), ev("answer_requested", 25000, step=0),
            ev("step_solved", 40000, step=0, hinted=True),
            f(70000, "B2", "=2"), ev("hint_requested", 80000, step=1), ev("answer_requested", 82000, step=1),
            ev("step_solved", 90000, step=1, hinted=True),
            ev("hint_requested", 100000, step=2), ev("answer_requested", 103000, step=2),
            ev("step_solved", 110000, step=2, hinted=True),
            f(113000, "D1", "=4"), ev("hint_requested", 513000, step=3), ev("answer_requested", 520000, step=3),
            ev("step_solved", 530000, step=3, hinted=True),
            f(560000, "E1", "=5"), ev("step_solved", 565000, step=4, hinted=False),
            ev("lesson_done", 570000, step=4)]


def test_tried_needs_formula_and_time():
    rows, lessons, p = run_one(tried_log())
    col = lambda k: [r[k] for r in rows]
    assert col("seconds_before_answer") == [15.0, 57.0, 21.0, 17.0, ""], rows
    assert col("tried_formula") == ["yes", "yes", "no", "yes", ""], rows
    assert col("tried_before_answer") == ["no", "yes", "no", "no", ""], rows
    assert col("hint_to_answer_s") == [5.0, 2.0, 3.0, 7.0, ""], rows
    # step 5 starts at step 4's answer (520 s, earlier than its solve at 530 s): 560 - 520 = 40 s
    assert col("first_own_formula_s") == [5.0, 45.0, "", 10.0, 40.0], rows
    assert col("first_hint_s") == [10.0, 55.0, 18.0, 10.0, ""], rows       # step 4: the 400 s break left out
    assert col("first_chat_s") == [""] * 5, rows
    assert col("own_formula_before_start") == ["no"] * 5, rows
    assert p["no_try_rate"] == "3/5 = 0.60" and p["no_try_rate_old_rule"] == "1/5 = 0.20", p
    assert p["answers_without_trying_old_rule"] == 1, p
    assert p["answers_fast_after_hint"] == 2 and p["fast_after_hint_share"] == "2/4 = 0.50", p
    l = lessons[0]
    assert (l["lesson_minutes"], l["lesson_minutes_no_breaks"], l["breaks"], l["minutes_with_wait"]) == (9.3, 2.7, 1, 9.5), l
    with tempfile.TemporaryDirectory() as d:
        write_log(d, tried_log())
        evs = analyze.load(d)
    rows = analyze.per_steps(evs, {}, t_s=10)
    lessons = analyze.per_lessons(evs, rows, "A", {})
    assert analyze.per_participant(evs, rows, lessons)["no_try_rate"] == "1/5 = 0.20"


def test_long_regen_wait_not_counted_twice():
    moved = [dict(e, t_ms=e["t_ms"] + 300000, ts=f"t{e['t_ms'] + 300000}")
             if e.get("exercise") == "ex-b" or e["type"] == "lesson_done" else e for e in log2]
    log5 = sorted(moved + [ev("new_exercise_requested", 90000, exercise="ex-a", step=0, old_exercise="ex-a", **L3)],
                  key=lambda e: e["t_ms"])
    _, lessons, _ = run_one(log5)
    l = lessons[0]
    assert (l["lesson_minutes"], l["lesson_minutes_no_breaks"], l["breaks"], l["wait_subtracted_minutes"],
            l["minutes_with_wait"]) == (2.5, 2.5, 0, 6.0, 9.5), l


def test_text_reading_over_5_min_is_cut():
    T = {"lesson": "L2", "condition": "Text", "exercise": None, "step": None}
    log4 = [ev("lesson_started", 0, **T), ev("document_ready", 90000, **T),
            ev("quiz_answered", 450000, q_index=0, q_type="single", question="q", answer="a", correct=True, **T),
            ev("lesson_done", 460000, **T)]
    _, lessons, _ = run_one(log4)
    l = lessons[0]
    assert (l["lesson_minutes"], l["lesson_minutes_no_breaks"], l["breaks"]) == (6.2, 0.2, 1), l


def test_unknown_start_uses_formula_only():
    import contextlib
    import io
    log6 = [ev("lesson_started", 0, exercise=None, step=0), ev("exercise_ready", 1000, step=0, n_steps=2, steps=steps[:2]),
            ev("cell_edit", 5000, sheet="S", cell="B1", content="=1", is_formula=True),
            ev("answer_requested", 6000, step=1)]
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rows, _, _ = run_one(log6)
    r = rows[1]
    assert r["seconds_before_answer"] == "" and r["tried_before_answer"] == "yes", r
    assert "WARNING" in err.getvalue() and "start" in err.getvalue(), err.getvalue()


def t_log(n):
    """One Doing L1 with n one-cell steps, each solved with no help; first own formula 2, 4, ... 2n s after the start."""
    st = [{"index": k, "sheet": "S", "cells": [f"A{k + 1}"], "goal": ""} for k in range(n)]
    out = [ev("lesson_started", 0, exercise=None, step=0), ev("exercise_ready", 0, step=0, n_steps=n, steps=st)]
    t = 0
    for k in range(n):
        out.append(ev("cell_edit", t + 2000 * (k + 1), sheet="S", cell=f"A{k + 1}", content="=1", is_formula=True))
        t += 2000 * (k + 1) + 1000
        out.append(ev("step_solved", t, step=k, hinted=False))
    out.append(ev("lesson_done", t + 1000, step=n - 1))
    return out


def run_main(logs):
    """logs: {folder name: events}. Returns (participants rows, steps rows, sweep rows, summary text)."""
    import csv
    with tempfile.TemporaryDirectory() as root:
        folders = []
        for name, events in logs.items():
            f = Path(root) / name
            f.mkdir()
            write_log(f, events)
            folders.append(str(f))
        out = Path(root) / "out"
        assert analyze.main(folders + ["--out", str(out)]) == 0
        read = lambda n: list(csv.DictReader(open(out / n, encoding="utf-8")))
        return read("participants.csv"), read("steps.csv"), read("no_try_sweep.csv"), (out / "summary.md").read_text()


def test_t_computed_or_fallback():
    rows20 = [{"outcome": "no_hint_solved", "first_own_formula_s": 2.0 * (k + 1)} for k in range(20)]
    rows20 += [{"outcome": "answer_requested", "first_own_formula_s": 1.0},
               {"outcome": "no_hint_solved", "first_own_formula_s": ""}]
    assert analyze.computed_t(rows20) == (11.5, 20, True), analyze.computed_t(rows20)
    assert analyze.computed_t(rows20[:19]) == (30, 19, False), analyze.computed_t(rows20[:19])
    people, _, _, text = run_main({"P3": t_log(20)})
    assert "T = 11.5 s, computed" in text and "on 20 steps solved with no help" in text, text
    assert people[0]["no_try_tried_seconds"] == "11.5", people
    people, _, _, text = run_main({"P3": t_log(19)})
    assert "T = 30 s (fallback): only 19 steps" in text, text
    assert people[0]["no_try_tried_seconds"] == "30", people


def sweep_logs():
    logs = {}
    for pid, body in (
        (911, [("cell_edit", 21000, dict(step=0, sheet="S", cell="A1", content="=1", is_formula=True)),
               ("hint_requested", 25000, dict(step=0)), ("answer_requested", 26000, dict(step=0)),
               ("step_solved", 27000, dict(step=0, hinted=True)),
               ("cell_edit", 36000, dict(step=1, sheet="S", cell="B1", content="=1", is_formula=True)),
               ("step_solved", 38000, dict(step=1, hinted=False)), ("lesson_done", 40000, dict(step=1))]),
        (912, [("chat_message", 6000, dict(step=0, where="exercise", role="user", text="help?", fallback=False)),
               ("chat_message", 9000, dict(step=0, where="exercise", role="assistant", text="Try SUM.", fallback=False)),
               ("hint_requested", 13000, dict(step=0)), ("answer_requested", 16000, dict(step=0)),
               ("step_solved", 17000, dict(step=0, hinted=True)),
               ("cell_edit", 56000, dict(step=1, sheet="S", cell="B1", content="=1", is_formula=True)),
               ("step_solved", 58000, dict(step=1, hinted=False)), ("lesson_done", 60000, dict(step=1))]),
        (913, [("cell_edit", 51000, dict(step=0, sheet="S", cell="A1", content="=1", is_formula=True)),
               ("hint_requested", 61000, dict(step=0)), ("answer_requested", 71000, dict(step=0)),
               ("step_solved", 72000, dict(step=0, hinted=True)),
               ("cell_edit", 76000, dict(step=1, sheet="S", cell="B2", content="=1", is_formula=True)),
               ("hint_requested", 161000, dict(step=1)), ("answer_requested", 166000, dict(step=1)),
               ("step_solved", 167000, dict(step=1, hinted=True)), ("lesson_done", 170000, dict(step=1))])):
        who = {"participant_id": pid, "group": "A", "exercise": f"ex{pid}"}
        logs[f"P{pid}"] = ([ev("lesson_started", 0, step=0, **dict(who, exercise=None)),
                            ev("exercise_ready", 1000, step=0, n_steps=2, steps=steps[:2], **who)]
                           + [ev(t, ms, **dict(who, **kw)) for t, ms, kw in body])
    return logs


def test_sweep_timings():
    people, step_rows, sweep, text = run_main(sweep_logs())
    by = {p["source"]: p for p in people}
    ids = ("P911", "P912", "P913")
    assert [by[i]["no_try_rate_num"] for i in ids] == ["0.5000", "0.5000", "0.0000"], people
    assert [by[i]["no_try_rate_old_rule"] for i in ids] == ["0/2 = 0.00", "1/2 = 0.50", "0/2 = 0.00"], people
    assert [by[i]["answers_fast_after_hint"] for i in ids] == ["1", "1", "0"], people
    assert all(by[i]["no_try_tried_seconds"] == "30" for i in ids), people
    sw = {(r["tried_seconds"], r["source"]): r for r in sweep}
    want = {"0": (("0.0000", "0.5000", "0.0000"), ("never", "at least once", "never"), ("often ask",) * 3),
            "10": (("0.0000", "0.5000", "0.0000"), ("never", "at least once", "never"), ("often ask",) * 3),
            "20": (("0.0000", "0.5000", "0.0000"), ("never", "at least once", "never"), ("often ask",) * 3),
            "30": (("0.5000", "0.5000", "0.0000"), ("at least once", "at least once", "never"),
                   ("often ask", "often ask", "rarely ask")),
            "60": (("0.5000", "0.5000", "0.0000"), ("at least once", "at least once", "never"),
                   ("often ask", "often ask", "rarely ask")),
            "90": (("0.5000",) * 3, ("at least once",) * 3, ("often ask",) * 3)}
    assert len(sweep) == 18, sweep
    for T, (rates, never, middle) in want.items():
        got = tuple(sw[(T, i)] for i in ids)
        assert tuple(r["no_try_rate_num"] for r in got) == rates, (T, got)
        assert tuple(r["no_try_group_never"] for r in got) == never, (T, got)
        assert tuple(r["no_try_group_middle"] for r in got) == middle, (T, got)
    chat = {(r["source"], r["step"]): r["first_chat_s"] for r in step_rows}
    assert chat.pop(("P912", "1")) == "5.0" and set(chat.values()) == {""}, chat
    for s in ("T = 30 s (fallback): only 2 steps", "(sets T): n = 2, 25th percentile 17.5 s, median 25.0 s",
              "answered steps: n = 4, 25th percentile 22.5 s, median 47.5 s",
              "first hint: n = 4, 25th percentile 21.0 s, median 42.0 s",
              "first exercise chat message: n = 1, 25th percentile 5.0 s, median 5.0 s",
              "clock time: n = 4", "median 4.0 s", "under 5 s: 2", "before trying the step on their own"):
        assert s in text, (s, text)


test_active_ms_break_rule()
test_tried_needs_formula_and_time()
test_long_regen_wait_not_counted_twice()
test_text_reading_over_5_min_is_cut()
test_unknown_start_uses_formula_only()
test_t_computed_or_fallback()
test_sweep_timings()


# ---- interactive answer review ---------------------------------------
def review_log(with_retry=True):
    """L1, 2 steps: hint on step 1, step 1 solved, review via Finish, playback, lesson_done; then a retry (try 2)."""
    st2 = steps[:2]
    out = [ev("lesson_started", 0, exercise=None, step=0),
           ev("exercise_ready", 10000, step=0, n_steps=2, steps=st2),
           ev("hint_requested", 20000, step=0), ev("step_solved", 30000, step=0, hinted=True),
           ev("review_requested", 40000, step=1, trigger="finish"),
           ev("step_checked", 40000, step=1, status="wrong_value", cells={"B1": "wrong_value"}, trigger="review"),
           ev("lesson_done", 40000, step=1, via="review"),
           ev("review_ready", 70000, step=1, wait_ms=30000, source="llm", fallback_reason=None, n_slides=2, **{"try": 1}),
           ev("slide_viewed", 71000, slide=0, kind="good", **{"try": 1}),
           ev("slide_viewed", 80000, slide=1, kind="fix", **{"try": 1}),
           ev("review_completed", 90000, watch_ms=50000, **{"try": 1})]
    if with_retry:
        t2 = {"try": 2, "exercise": "ex2"}
        out += [ev("new_exercise_requested", 95000, step=1, reason="retry", **{"try": 1}),
                ev("exercise_ready", 100000, step=0, n_steps=2, steps=st2, **t2),
                ev("hint_requested", 105000, step=0, **t2), ev("answer_requested", 106000, step=0, **t2),
                ev("step_solved", 110000, step=0, hinted=False, **t2),
                ev("chat_message", 111000, step=1, where="exercise", role="user", text="hi", **t2)]
    return out


def test_review_columns_and_retries_dropped():
    import contextlib
    import io
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rows, lessons, p = run_one(review_log())
        rows0, lessons0, p0 = run_one(review_log(with_retry=False))
    assert "how the review counts is not settled" in err.getvalue() and "Doing exercises" not in err.getvalue(), err.getvalue()
    assert [(r["exercise"], r["step"], r["outcome"]) for r in rows] == [("ex1", 1, "hint_alone"),
                                                                        ("ex1", 2, "open_at_review")], rows
    assert rows == rows0, (rows, rows0)                       # the try 2 events change nothing in step rows
    assert rows[1]["answered"] == "no" and rows[1]["mistakes"] == "wrong_value", rows[1]
    l = lessons[0]
    assert (l["review_trigger"], l["review_wait_s"], l["review_watch_s"], l["review_source"], l["review_end"],
            l["done_via"], l["n_tries"]) == ("finish", 30.0, 50.0, "llm", "completed", "review", 2), l
    assert l["lesson_minutes"] == 0.5 and l["wait_subtracted_minutes"] == 0.0 and l["steps_open_at_finish"] == 1, l
    assert lessons0[0]["n_tries"] == 1 and p["doing_chat_user_msgs"] == 0, (lessons0, p)
    assert p["answers_total"] == 0 and p["hinted_steps"] == 1 and p["exercises_left_out"] == 0, p
    # abandoned review, leave prompt: watch time to review_abandoned
    ab = [e for e in review_log(with_retry=False) if e["type"] not in ("review_completed",)]
    ab = [dict(e, trigger="leave_prompt") if e["type"] == "review_requested" else e for e in ab]
    ab.append(ev("review_abandoned", 85000, last_slide=1, reason="leave", **{"try": 1}))
    with contextlib.redirect_stderr(io.StringIO()):
        _, lessons, _ = run_one(ab)
    l = lessons[0]
    assert (l["review_trigger"], l["review_watch_s"], l["review_end"]) == ("leave_prompt", 45.0, "abandoned:leave"), l
    # an old log has none of the new columns
    _, lessons, _ = run_one(finish_log())
    assert all(lessons[0][k] == "" for k in ("review_trigger", "review_wait_s", "review_watch_s", "review_source",
                                             "review_end", "done_via", "n_tries")), lessons[0]


test_review_columns_and_retries_dropped()


# ---- final test: final_items, final_scores, condition compare, exact Wilcoxon -----------------------
def test_wilcoxon_exact():
    assert abs(analyze.wilcoxon_exact([50, 50, 50, 50, 50]) - 0.0625) < 1e-12
    assert analyze.wilcoxon_exact([100, -50]) == 1.0
    assert analyze.wilcoxon_exact([0, 0, 0]) is None and analyze.wilcoxon_exact([]) is None
    assert abs(analyze.wilcoxon_exact([0, 50, 50, 50, 50, 50]) - 0.0625) < 1e-12     # zeros dropped


ITEMS = [("i1", 1, "L2"), ("i2", 2, "L5"), ("i3", 3, "L8"), ("i4", 4, "L9")]


def final_log(pid, done, results, double=(), bad_condition=None):
    """Lessons in done finished, then the test. results: {lesson: (right, attempted)}. double: items logged twice."""
    group = "A" if pid % 2 else "B"
    who = {"participant_id": pid, "group": group, "exercise": None, "step": None}
    out, t = [], 0
    for L in done:
        cond = analyze.rule_condition(L, group)
        out += [ev("lesson_started", t, **dict(who, lesson=L, condition=cond)),
                ev("lesson_done", t + 1000, **dict(who, lesson=L, condition=cond))]
        t += 2000
    none = dict(who, lesson=None, condition=None)
    out += [ev("test_confirmed", t, lessons_not_done=[], **none),
            ev("test_started", t + 60000, run_id="r1", deadline=t + 1860000, **none),
            ev("test_submitted", t + 60000 + 12 * 60000, reason="button", n_right=0, n_attempted=0, **none)]
    t += 60000 + 12 * 60000
    for it, order, L in ITEMS:
        right, att = results[L]
        cond = bad_condition if bad_condition and L == "L2" else analyze.rule_condition(L, group)
        row = ev("test_item_result", t, **dict(who, lesson=L, condition=cond), participant=pid, item=it, item_order=order,
                 lesson_done=L in done, right=right, attempted=att, status="correct" if right else "wrong_value",
                 content="=X()" if att else "", time_on_item_ms=1000, snapshot_source="live", source=f"book {L}")
        out += [row] * (2 if it in double else 1)
    return out


def final_fixture():
    # P1 (group A: L2 Text, L5 Doing, L8 Text, L9 Doing) skipped L8; P2 (group B, opposite) did all
    return {"P1": final_log(1, ["L2", "L5", "L9"], {"L2": (True, True), "L5": (True, True), "L8": (False, False),
                                                    "L9": (False, True)}, double=("i1",)),
            "P2": final_log(2, ["L2", "L5", "L8", "L9"], {"L2": (True, True), "L5": (False, True), "L8": (True, True),
                                                         "L9": (False, True)})}


def test_final_items_dedupe_and_scores():
    import contextlib
    import io
    err = io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        write_log(d, final_fixture()["P1"])
        evs = analyze.load(d)
    with contextlib.redirect_stderr(err):
        items = analyze.final_items(evs, "A")
    assert err.getvalue() == "", err.getvalue()
    assert [(r["item"], r["condition"], r["lesson_done"], r["right"], r["attempted"]) for r in items] == [
        ("i1", "Text", "yes", "yes", "yes"), ("i2", "Doing", "yes", "yes", "yes"),
        ("i3", "Text", "no", "no", "no"), ("i4", "Doing", "yes", "no", "yes")], items
    assert items[0]["item_source"] == "book L2" and items[0]["content"] == "=X()", items[0]
    sc = analyze.final_scores(evs, items)
    assert sc == {"final_doing_pct": 50.0, "final_text_pct": 100.0, "final_doing_pct_all": 50.0,
                  "final_text_pct_all": 50.0, "final_score_0_4": 2, "final_score_done": 2, "final_not_attempted": 1,
                  "final_submit_reason": "button", "final_minutes": 12.0}, sc
    assert analyze.final_scores(evs, []) == {c: "" for c in analyze.FINAL_COLS}


def test_final_items_warnings():
    import contextlib
    import io
    log_ = final_log(1, ["L2", "L5", "L9"], {L: (True, True) for _, _, L in ITEMS}, bad_condition="Doing")
    log_ = [dict(e, lesson_done=True) if e.get("item") == "i3" else e for e in log_]    # L8 not done in the log
    with tempfile.TemporaryDirectory() as d:
        write_log(d, log_)
        evs = analyze.load(d)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        analyze.final_items(evs, "A")
    msg = err.getvalue()
    assert "item i1 (L2): condition Doing but the group rule gives Text" in msg, msg
    assert "item i3 (L8): lesson_done yes but the log has no lesson_done" in msg, msg


def test_cond_no_try_filled_with_test_data():
    import csv
    with tempfile.TemporaryDirectory() as root:
        folders = []
        for name, events in final_fixture().items():
            f = Path(root) / name
            f.mkdir()
            write_log(f, events)
            folders.append(str(f))
        out = Path(root) / "out"
        assert analyze.main(folders + ["--out", str(out)]) == 0
        read = lambda n: list(csv.DictReader(open(out / n, encoding="utf-8")))
        people, items, scatter = read("participants.csv"), read("final_items.csv"), read("no_try_scatter.csv")
        text = (out / "summary.md").read_text()
    by = {p["source"]: p for p in people}
    assert (by["P2"]["final_doing_pct"], by["P2"]["final_text_pct"], by["P2"]["final_score_0_4"]) == ("100.0", "0.0", "2")
    assert len(items) == 8 and {r["source"] for r in items} == {"P1", "P2"}, items
    assert [r["source"] for r in scatter] == ["P1", "P2"] and scatter[0]["final_score_done"] == "2", scatter
    r = analyze.cond_compare(people)
    assert (r["doing"], r["text"], r["tied"], r["not_comparable"], r["p"]) == (1, 1, 0, 0, 1.0), r
    r = analyze.cond_compare(people, "final_doing_pct_all", "final_text_pct_all")
    assert (r["doing"], r["text"], r["tied"]) == (1, 0, 1) and r["p"] == 1.0, r
    assert "Not computable" not in text and "better with Doing 1, better with Text 1, tied 0" in text, text
    assert "better with Doing 1, better with Text 0, tied 1" in text and "p = 1.0000" in text, text
    assert "- P1: 50 / 100; all 50 / 50" in text, text
    ppl = [{"source": "P1", "final_score_0_4": 1}, {"source": "P2", "final_score_0_4": 3}, {"source": "P3", "final_score_0_4": ""}]
    assert analyze.scores_text(["P1", "P2", "P3"], ppl) == "mean 2.00, range 1-3 (n = 2)"
    assert "Answer without trying needs the final test" not in text and "- P1: rate none; score 2; finished lessons only 2" in text, text


def test_old_log_not_computable():
    people, _, _, text = run_main({"P3": t_log(3)})
    assert "Not computable: needs the final test." in text and "Answer without trying needs the final test" in text, text
    assert people[0]["final_score_0_4"] == "" and "final score (0-4) mean and range: empty" in text, text
    assert analyze.cond_compare(people) == {"doing": 0, "text": 0, "tied": 0, "not_comparable": 1, "diffs": [], "p": None}


test_wilcoxon_exact()
test_final_items_dedupe_and_scores()
test_final_items_warnings()
test_cond_no_try_filled_with_test_data()
test_old_log_not_computable()
print("OK")
