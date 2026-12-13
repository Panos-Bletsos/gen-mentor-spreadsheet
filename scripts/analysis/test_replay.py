#!/usr/bin/env python3
"""Tests for replay.py. Run: python3 scripts/analysis/test_replay.py (also runs under pytest).
All data here is synthetic and written inline: no real logs."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay  # noqa: E402

# ---- sheet rebuild -------------------------------------------------------------
START = {"spreadsheet_data": {"sheets": [{"name": "Orders", "cells": {"A1": "Item", "B1": "Qty", "A2": "Pens", "B2": 3,
                                                                       "A3": "Ink", "B3": 5}}]}}


def ed(t, cell, content, sheet="Orders", ex="ex1"):
    return {"type": "cell_edit", "t": t, "sheet": sheet, "cell": cell, "content": content, "exercise": ex,
            "is_formula": isinstance(content, str) and content.startswith("=")}


def snap(t, cells):  # cells: {A1: (content, value)}
    return {"t": t, "cells": {"Orders": {k: list(v) for k, v in cells.items()}}}


def test_start_then_edits_in_time_order():
    edits = [ed(300, "C2", "=B2*2"), ed(100, "C2", "=B2"), ed(200, "B3", None)]   # out of order on purpose
    s = replay.sheet_at(replay.cells_from_start(START), edits, [], 250)
    assert s["Orders"]["C2"] == ["=B2", "=B2", "f"], s
    assert "B3" not in s["Orders"] and s["Orders"]["B2"] == [3, 3, "v"], s


def test_snapshot_resets_and_wins():
    edits = [ed(100, "C2", "=B2*2"), ed(110, "D2", "=B2*3")]            # D2 later undone (not logged)
    snaps = [snap(200, {"A1": ("Item", "Item"), "B2": (3, 3), "C2": ("=B2*2", 6)})]
    s = replay.sheet_at(replay.cells_from_start(START), edits, snaps, 250)
    assert s["Orders"]["C2"] == ["=B2*2", 6, "s"] and "D2" not in s["Orders"] and "A2" not in s["Orders"], s


def test_edit_after_snapshot_is_grey_until_next_snapshot():
    snaps = [snap(200, {"C2": ("=B2*2", 6)})]
    s = replay.sheet_at({}, [ed(300, "C2", "=B2*4")], snaps, 350)
    assert s["Orders"]["C2"] == ["=B2*4", "=B2*4", "f"], s


def test_edit_back_to_snapshot_formula_keeps_value():
    snaps = [snap(200, {"C2": ("=B2*2", 6)})]
    edits = [ed(300, "C2", "=B2*4"), ed(400, "C2", "=B2*2")]
    assert replay.sheet_at({}, edits, snaps, 450)["Orders"]["C2"] == ["=B2*2", 6, "s"]


def test_edit_and_snapshot_same_ms_snapshot_applies_after():
    snaps = [snap(200, {"C2": ("=B2", 3)})]
    assert replay.sheet_at({}, [ed(200, "C2", "=B2*9")], snaps, 200)["Orders"]["C2"] == ["=B2", 3, "s"]


def test_suspects_flags_cells_the_next_snapshot_contradicts():
    edits = [ed(100, "D2", "=B2*3"), ed(100, "E2", "=B2*3")]
    snaps = [snap(500, {"E2": ("=B2*3", 9)})]
    assert replay.suspects({}, edits, snaps, 150) == ["Orders!D2"]
    assert replay.suspects({}, edits, snaps, 600) == []


def test_cells_from_univer():
    raw = {"sheetOrder": ["s1"], "sheets": {"s1": {"name": "Orders", "cellData": {
        "0": {"0": {"v": "Item"}}, "1": {"2": {"f": "=B2*2", "v": 6}, "3": {}}}}}}
    assert replay.cells_from_univer(raw) == {"Orders": {"A1": ["Item", "Item"], "C2": ["=B2*2", 6]}}


def test_a1():
    assert replay.a1(0, 0) == "A1" and replay.a1(1, 10) == "K2" and replay.col_letters(26) == "AA"


# ---- snapshot points and selection ---------------------------------------------
T0 = 1_800_000_000_000   # a made-up day, whole second


def raw_wb(cells, name="Orders"):
    cd = {}
    for ref, (f, v) in cells.items():
        r, c = replay.a1_rc(ref)
        cd.setdefault(str(r), {})[str(c)] = ({"f": f, "v": v} if f else {"v": v})
    return {"sheetOrder": ["s1"], "sheets": {"s1": {"name": name, "cellData": cd}}}


def chat_call(t, ex="ex1", cells=None, sel="C2", mode="exercise"):
    req = {"mode": mode, "exercise_id": ex,
           "exercise_context": {"sheet_snapshot": {"raw_snapshot": raw_wb(cells or {"A1": (None, "Item")})},
                                "selection": {"sheetName": "Orders", "cellRef": sel} if sel else None}}
    if mode != "exercise":
        req = {"messages": "x"}
    return {"t_ms": t, "path": "/chat-with-tutor", "req": req, "resp": {"response": "ok"}, "status": 200}


def ev(t, typ, **kw):
    return {"type": typ, "t": t, **kw}


def test_start_responses():
    calls = [{"t_ms": T0, "path": "/start-exercise", "req": {}, "resp": {"exercise_id": "ex1", "x": 1}, "status": 200},
             {"t_ms": T0, "path": "/start-exercise", "req": {}, "resp": "boom", "status": "error"},
             {"t_ms": T0, "path": "/start-exercise", "req": {}, "resp": None, "status": None}]
    assert replay.start_responses(calls) == {"ex1": {"exercise_id": "ex1", "x": 1}}


def test_snapshot_points_use_event_time():
    calls = [chat_call(T0 + 5000), chat_call(T0 + 9000, sel=None), chat_call(T0 + 6000, mode="floating"),
             chat_call(T0 + 7000, ex="ex2")]
    events = [ev(T0 + 4700, "chat_message", exercise="ex1", role="user", where="exercise", text="q")]
    pts = replay.snapshot_points(calls, events, "ex1")
    assert [p["t"] for p in pts] == [T0 + 4700, T0 + 9999], pts
    assert pts[0]["sel"] == {"sheet": "Orders", "cell": "C2"} and pts[1]["sel"] is None, pts
    assert pts[0]["cells"] == {"Orders": {"A1": ["Item", "Item"]}}, pts


def test_selection_prefers_chat_until_next_edit():
    snaps = [{"t": 200, "cells": {}, "sel": {"sheet": "Orders", "cell": "C2"}}]
    edits = [ed(300, "D5", "x")]
    assert replay.selection_at(edits, snaps, 250) == {"sheet": "Orders", "cell": "C2", "approx": False}
    assert replay.selection_at(edits, snaps, 350) == {"sheet": "Orders", "cell": "D5", "approx": True}


def test_selection_fill_batch_takes_first_cell():
    edits = [ed(100, "A9", "1"), ed(300, "H2", "=1"), ed(300, "I2", "=2"), ed(300, "J2", "=3")]
    assert replay.selection_at(edits, [], 400) == {"sheet": "Orders", "cell": "H2", "approx": True}


def test_selection_none_before_anything():
    assert replay.selection_at([ed(300, "H2", "=1")], [], 100) is None


# ---- step and review state -----------------------------------------------------
def test_steps_at_progress():
    evs = [ev(100, "step_checked", step=0, status="wrong_range", cells={"K2": "wrong_range"}),
           ev(150, "hint_requested", step=0), ev(200, "step_solved", step=0),
           ev(210, "step_viewed", shown_step=1, how="auto")]
    s = replay.steps_at(3, evs, 120)
    assert s == {"solved": [], "shown": 0, "current": 0, "status": {"0": "wrong_range"}, "hinted": []}, s
    s = replay.steps_at(3, evs, 160)
    assert s["hinted"] == [0] and s["solved"] == [] and s["current"] == 0, s
    s = replay.steps_at(3, evs, 250)
    assert s == {"solved": [0], "shown": 1, "current": 1, "status": {"0": "wrong_range"}, "hinted": [0]}, s
    assert replay.steps_at(2, [ev(1, "step_solved", step=0), ev(2, "step_solved", step=1)], 5)["current"] == 2


def test_review_states_and_captions():
    script = {"slides": [{"actions": [{"type": "select"}, {"type": "caption", "text": "A"}, {"type": "box"},
                                      {"type": "caption", "text": "B"}]}]}
    evs = [ev(100, "review_requested", trigger="finish"), ev(200, "review_ready", script=script),
           ev(300, "beat_shown", slide=0, beat=1), ev(400, "review_completed")]
    assert replay.review_at(evs, 50) is None
    assert replay.review_at(evs, 150) == {"state": "waiting", "slide": None, "beat": None, "caption": None}
    assert replay.review_at(evs, 250) == {"state": "playing", "slide": 0, "beat": 0, "caption": "A"}
    assert replay.review_at(evs, 350) == {"state": "playing", "slide": 0, "beat": 1, "caption": "B"}
    assert replay.review_at(evs, 450) == {"state": "done", "slide": None, "beat": None, "caption": None}


def test_step_result_mirrors_panel():
    st = {"solved": [0], "status": {"1": "wrong_value", "2": "empty", "3": "correct"}}
    assert [replay.step_result(i, st) for i in range(5)] == ["Done", "Not right yet", None, "Done", None]


# ---- hint mark windows ---------------------------------------------------------
def orders_resp(ex="ex1", tutor="Welcome. Start with step 1."):
    cells = {}
    for c, head in zip("ABCDEF", ["Dept", "Item", "Qty", "Price", "Day", "Ward"]):
        cells[f"{c}1"] = head
        for r in range(2, 10):
            cells[f"{c}{r}"] = f"{c.lower()}{r}" if c in "ABEF" else r * 2
    step = {"sheet": "Orders", "cells": ["K2"], "formula": '=COUNTIFS(B:B,"x",C:C,"y")', "goal": "Count rows",
            "hint": "Use a counting function."}
    steps = [{"sheet": "Orders", "cells": ["H2"], "formula": "=C2*2", "goal": "Double", "hint": "Multiply."},
             {"sheet": "Orders", "cells": ["I2"], "formula": "=C2*3", "goal": "Triple", "hint": "Multiply again."},
             step]
    return {"exercise_id": ex, "spreadsheet_data": {"sheets": [{"name": "Orders", "cells": cells}]},
            "exercise_plan": {"scenario": "A made-up shop.", "steps": steps}, "tutor_message": tutor}


def rng(r1, c1, r2, c2):
    return {"sheet": "Orders", "r1": r1, "c1": c1, "r2": r2, "c2": c2}


def test_hint_marks_rebuilt():
    resp = orders_resp()
    steps = replay.plan_steps(resp, {"steps": []})
    w = replay.hint_windows("ex1", steps, resp, [ev(1000, "hint_requested", step=2, exercise="ex1")])
    assert len(w) == 1, w
    m = w[0]["marks"]
    assert [(x["type"], x["color"]) for x in m] == [("box", "amber"), ("box", "blue"), ("box", "blue"),
                                                   ("arrow", "blue")], m
    assert m[0]["range"] == rng(1, 10, 1, 10) and m[0]["label"] == "step 3", m[0]
    assert m[1]["range"] == rng(1, 1, 8, 1) and m[2]["range"] == rng(1, 2, 8, 2), m
    assert m[3]["from"] == rng(1, 2, 8, 2) and m[3]["to"] == rng(1, 10, 1, 10), m[3]
    assert w[0]["caption"].startswith("Hint for step 3: ") and w[0]["sheet"] == "Orders", w[0]
    assert w[0]["ex"] == "ex1" and w[0]["step"] == 2 and w[0]["t_on"] == 1000


def test_window_ends_at_first_clearing_event():
    resp = orders_resp()
    evs = [ev(1000, "hint_requested", step=2), ev(6000, "chat_message", role="user", where="exercise", text="q"),
           ev(6000, "step_viewed", shown_step=1), ev(12000, "cell_edit", sheet="Orders", cell="K2", content="=1")]
    w = replay.hint_windows("ex1", replay.plan_steps(resp, {}), resp, evs)
    assert (w[0]["t_off"], w[0]["why_off"]) == (12000, "edit"), w


def test_window_ends_at_20_s():
    resp = orders_resp()
    w = replay.hint_windows("ex1", replay.plan_steps(resp, {}), resp, [ev(1000, "hint_requested", step=2)])
    assert (w[0]["t_off"], w[0]["why_off"]) == (21000, "timer"), w
    w = replay.hint_windows("ex1", replay.plan_steps(resp, {}), resp,
                            [ev(1000, "hint_requested", step=2), ev(5000, "hint_requested", step=1),
                             ev(8000, "review_requested")])
    assert [(x["t_off"], x["why_off"]) for x in w] == [(5000, "hint"), (8000, "review")], w


def test_hint_without_start_response():
    ready = {"steps": [{"index": 0, "sheet": "Orders", "cells": ["H2"], "goal": "Double", "hint": "Multiply."}]}
    w = replay.hint_windows("ex1", replay.plan_steps(None, ready), None, [ev(1000, "hint_requested", step=0)])
    assert w[0]["marks"] == [] and w[0]["caption"] == "Hint for step 1: Multiply.", w


def test_marks_at_window_and_force():
    ws = [{"ex": "ex1", "t_on": 100, "t_off": 200, "marks": [1]}, {"ex": "ex1", "t_on": 500, "t_off": 600, "marks": [2]},
          {"ex": "ex2", "t_on": 150, "t_off": 900, "marks": [3]}]
    assert replay.marks_at(ws, "ex1", 150)["marks"] == [1]
    assert replay.marks_at(ws, "ex1", 250) is None and replay.marks_at(ws, "ex1", 50) is None
    assert replay.marks_at(ws, "ex1", 250, force=True)["marks"] == [1]
    assert replay.marks_at(ws, "ex1", 650, force=True)["marks"] == [2]
    assert replay.marks_at(ws, "ex2", 550)["marks"] == [3]


def test_import_pulls_no_streamlit():
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import replay; assert 'streamlit' not in sys.modules"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# ---- chat and Text lessons -----------------------------------------------------
def doing_chat_events():
    return [ev(100, "exercise_ready", exercise="ex1", steps=[]),
            ev(300, "chat_message", exercise="ex1", where="exercise", role="user", text="why?", shown_step=1),
            ev(400, "chat_message", exercise="ex1", where="exercise", role="assistant", text="because", shown_step=1),
            ev(500, "chat_message", exercise=None, where="floating", role="user", text="side")]


def test_chat_lines_order_and_kinds():
    windows = [{"ex": "ex1", "step": 0, "t_on": 200, "caption": "Hint for step 1: x"}]
    lines = replay.chat_lines(doing_chat_events(), "doing", {"ex1": {"tutor_message": "Hello"}}, windows)
    assert [(l["t"], l["role"], l["kind"], l["text"]) for l in lines] == [
        (100, "assistant", "opening", "Hello"), (200, "assistant", "hint", "Hint for step 1: x"),
        (300, "user", "msg", "why?"), (400, "assistant", "msg", "because")], lines
    assert lines[2]["step"] == 1 and lines[1]["step"] == 0 and all(l["ex"] == "ex1" for l in lines)
    assert [l["text"] for l in replay.chat_lines(doing_chat_events(), "text", {}, [])] == ["side"]


def test_chat_at_waiting():
    lines = replay.chat_lines(doing_chat_events(), "doing", {"ex1": {"tutor_message": "Hello"}}, [])
    got, waiting = replay.chat_at(lines, "ex1", 350)
    assert [l["text"] for l in got] == ["Hello", "why?"] and waiting is True
    got, waiting = replay.chat_at(lines, "ex1", 450)
    assert len(got) == 3 and waiting is False


def test_chat_other_exercise_hidden():
    lines = [{"t": 10, "role": "assistant", "text": "a", "ex": "ex1"}, {"t": 20, "role": "assistant", "text": "b", "ex": "ex2"},
             {"t": 30, "role": "user", "text": "c", "ex": None}]
    assert [l["text"] for l in replay.chat_at(lines, "ex2", 100)[0]] == ["b", "c"]


QUIZ = {"single_choice_questions": [{"question": f"S{i}", "options": ["a", "b"], "correct_option": 1} for i in range(3)],
        "multiple_choice_questions": [{"question": "M", "options": ["a", "b", "c"], "correct_options": [0, 2]}],
        "true_false_questions": [{"question": "T", "correct_answer": True}],
        "short_answer_questions": [{"question": "Q", "expected_answer": "COUNT"}]}


def test_text_doc_key_and_quiz_order():
    ds = {"document_caches": {"0-1": {"document": "# Title\n\nBody", "quizzes": QUIZ}}}
    d = replay.text_doc(ds, "L2")
    assert d["markdown"].startswith("# Title"), d
    assert [q["q_index"] for q in d["quiz"]] == list(range(6))
    assert [q["type"] for q in d["quiz"]] == ["single"] * 3 + ["multi", "true_false", "short"]
    assert d["quiz"][3]["options"] == ["a", "b", "c"] and d["quiz"][3]["correct"] == ["a", "c"], d["quiz"][3]
    assert d["quiz"][0]["correct"] == "b" and d["quiz"][4]["options"] == ["True", "False"] and d["quiz"][4]["correct"] == "True"
    assert d["quiz"][5]["correct"] == "COUNT" and d["quiz"][5]["options"] == []
    assert replay.text_doc(ds, "L4") is None and replay.text_doc(None, "L2") is None


def test_answers_from():
    evs = [ev(900, "quiz_answered", q_index=1, answer="b", correct=True), ev(900, "quiz_answered", q_index=0, answer=None,
                                                                         correct=False), ev(950, "lesson_done")]
    assert replay.answers_from(evs) == [{"t": 900, "q_index": 1, "answer": "b", "correct": True},
                                        {"t": 900, "q_index": 0, "answer": None, "correct": False}]


# ---- frames, state_at, resolve_time --------------------------------------------
REVIEW_SCRIPT = {"slides": [{"actions": [{"type": "caption", "text": "Look here"}, {"type": "box"},
                                         {"type": "caption", "text": "Then here"}]}]}


def ready_steps(resp):
    return [{"index": i, "sheet": s["sheet"], "cells": s["cells"], "goal": s["goal"], "formula": s["formula"],
             "hint": s["hint"]} for i, s in enumerate(resp["exercise_plan"]["steps"])]


def fake_lesson(with_calls=True):
    """One made-up Doing lesson L1 with exercise ex1 (events and http calls)."""
    resp = orders_resp()
    L = dict(lesson="L1", condition="Doing")
    X = dict(L, exercise="ex1")
    evs = [ev(T0, "lesson_started", **L),
           ev(T0 + 1000, "exercise_ready", n_steps=3, steps=ready_steps(resp), **X),
           ev(T0 + 5000, "cell_edit", sheet="Orders", cell="H2", content="=C2*2", is_formula=True, **X),
           ev(T0 + 6000, "cell_edit", sheet="Orders", cell="H3", content="=C3*2", is_formula=True, **X),
           ev(T0 + 6000, "cell_edit", sheet="Orders", cell="H4", content="=C4*2", is_formula=True, **X),
           ev(T0 + 8000, "chat_message", where="exercise", role="user", text="is this right?", shown_step=0, **X),
           ev(T0 + 9000, "chat_message", where="exercise", role="assistant", text="Yes.", shown_step=0, **X),
           ev(T0 + 10000, "step_solved", step=0, hinted=False, **X),
           ev(T0 + 11000, "step_checked", step=2, status="wrong_range", cells={"K2": "wrong_range"}, **X),
           ev(T0 + 12000, "hint_requested", step=2, shown_step=2, marks=4, **X),
           ev(T0 + 23000, "cell_edit", sheet="Orders", cell="K2", content='=COUNTIFS(B:B,"x",C:C,"y")', **X),
           ev(T0 + 30000, "hint_requested", step=1, shown_step=1, marks=2, **X),
           ev(T0 + 60000, "review_requested", trigger="finish", **X),
           ev(T0 + 61000, "review_ready", script=REVIEW_SCRIPT, **X),
           ev(T0 + 62000, "beat_shown", slide=0, beat=1, **X),
           ev(T0 + 70000, "review_completed", **X)]
    for k, e in enumerate(evs):
        e["i"] = k
    snapcells = {"A1": (None, "Dept"), "C2": (None, 4), "H2": ("=C2*2", 8), "H3": ("=C3*2", 12), "H4": ("=C4*2", 16)}
    calls = [{"t_ms": T0, "path": "/start-exercise", "req": {}, "resp": resp, "status": 200},
             chat_call(T0 + 8000, cells=snapcells, sel="H4")] if with_calls else []
    return evs, calls


def test_frames_one_per_event_and_fill_batch():
    evs, calls = fake_lesson()
    lr = replay.lesson_replay("L1", "doing", evs, calls, None)
    fr = lr["frames"]
    assert len(fr) == len(evs) - 1 + 1, [f["type"] for f in fr]           # fill batch shares a frame; one marks_off
    assert [f["i"] for f in fr if f["type"] == "cell_edit"] == [2, 3, 10], fr
    assert fr[0]["ex"] is None and "full" not in fr[0] and "patch" not in fr[0]
    assert "full" in fr[1] and fr[1]["ex"] == "ex1" and fr[1]["full"]["Orders"]["A1"] == ["Dept", "Dept", "v"]
    assert fr[2]["patch"] == {"Orders": {"H2": ["=C2*2", "=C2*2", "f"]}}, fr[2]
    ex = lr["exercises"]["ex1"]
    assert ex["start_logged"] is True and ex["sheet_order"] == ["Orders"] and ex["scenario"] == "A made-up shop."
    assert [s["goal"] for s in ex["steps"]] == ["Double", "Triple", "Count rows"]
    assert ex["steps"][2]["hint"].startswith("Hint for step 3: ") and ex["steps"][2]["cells"] == ["K2"]


def test_patch_fold_equals_sheet_at():
    evs, calls = fake_lesson()
    lr = replay.lesson_replay("L1", "doing", evs, calls, None)
    start = replay.cells_from_start(orders_resp())
    edits = [e for e in evs if e["type"] == "cell_edit"]
    snaps = replay.snapshot_points(calls, evs, "ex1")
    for k, (f, sheet) in enumerate(zip(lr["frames"], replay.expand(lr))):
        if f["ex"] is None:
            assert sheet is None
            continue
        assert sheet == replay.sheet_at(start, edits, snaps, f["t"]), k


def test_state_at_between_events():
    evs, calls = fake_lesson()
    lr = replay.lesson_replay("L1", "doing", evs, calls, None)
    s = replay.state_at(lr, T0 + 15000)
    assert s["ex"] == "ex1" and s["marks"] and s["marks"]["step"] == 2, s["marks"]
    assert s["sheet"]["Orders"]["H2"] == ["=C2*2", 8, "s"], s["sheet"]["Orders"]["H2"]
    assert s["sel"] == {"sheet": "Orders", "cell": "H4", "approx": False}, s["sel"]
    assert s["steps"]["solved"] == [0] and s["steps"]["status"] == {"2": "wrong_range"}
    assert [l["kind"] for l in s["chat"]] == ["opening", "msg", "msg", "hint"] and s["waiting"] is False, s["chat"]
    s = replay.state_at(lr, T0 + 24000)
    assert s["marks"] is None and s["sel"] == {"sheet": "Orders", "cell": "K2", "approx": True}
    assert s["sheet"]["Orders"]["K2"][2] == "f"
    assert replay.state_at(lr, T0 + 24000, force_marks=True)["marks"]["step"] == 2
    s = replay.state_at(lr, T0 + 8500)
    assert s["waiting"] is True and s["chat"][-1]["text"] == "is this right?"
    s = replay.state_at(lr, T0 + 62500)
    assert s["review"] == {"state": "playing", "slide": 0, "beat": 1, "caption": "Then here"}, s["review"]


def test_marks_off_frame_added_for_timer():
    evs, calls = fake_lesson()
    lr = replay.lesson_replay("L1", "doing", evs, calls, None)
    off = [f for f in lr["frames"] if f["type"] == "marks_off"]
    assert [(f["t"], f["i"], f["ex"]) for f in off] == [(T0 + 50000, None, "ex1")], off
    ws = lr["marks"]
    assert [(w["step"], w["why_off"]) for w in ws] == [(2, "edit"), (1, "timer")], ws
    assert replay.state_at(lr, T0 + 49999)["marks"]["step"] == 1 and replay.state_at(lr, T0 + 50000)["marks"] is None


def test_two_exercises_do_not_mix():
    evs, calls = fake_lesson()
    resp2 = orders_resp(ex="ex2", tutor="Second exercise.")
    resp2["spreadsheet_data"]["sheets"][0]["cells"]["A1"] = "Other"
    X = dict(lesson="L1", condition="Doing", exercise="ex2")
    more = [ev(T0 + 80000, "exercise_ready", n_steps=3, steps=ready_steps(resp2), **X),
            ev(T0 + 85000, "cell_edit", sheet="Orders", cell="Z1", content="2", **X)]
    for k, e in enumerate(more):
        e["i"] = len(evs) + k
    calls = calls + [{"t_ms": T0 + 79000, "path": "/start-exercise", "req": {}, "resp": resp2, "status": 200}]
    lr = replay.lesson_replay("L1", "doing", evs + more, calls, None)
    f2 = next(f for f in lr["frames"] if f["ex"] == "ex2")
    assert "full" in f2 and f2["full"]["Orders"]["A1"] == ["Other", "Other", "v"] and "H2" not in f2["full"]["Orders"]
    s = replay.state_at(lr, T0 + 86000)
    assert s["ex"] == "ex2" and s["marks"] is None and s["sheet"]["Orders"]["Z1"] == ["2", "2", "v"]
    assert "H2" not in s["sheet"]["Orders"] and s["steps"]["solved"] == [] and s["review"] is None
    assert [l["text"] for l in s["chat"]] == ["Second exercise."], s["chat"]
    assert replay.state_at(lr, T0 + 86000, force_marks=True)["marks"] is None


def test_lesson_without_start_response():
    evs, _ = fake_lesson()
    lr = replay.lesson_replay("L1", "doing", evs, [], None)
    ex = lr["exercises"]["ex1"]
    assert ex["start_logged"] is False and ex["sheet_order"] == ["Orders"]
    assert lr["frames"][1]["full"] == {}, lr["frames"][1]
    s = replay.state_at(lr, T0 + 15000)
    assert s["sheet"]["Orders"]["H2"] == ["=C2*2", "=C2*2", "f"] and "A1" not in s["sheet"]["Orders"]
    assert all(w["marks"] == [] for w in lr["marks"]) and s["marks"]["marks"] == []
    assert [l["kind"] for l in lr["chat"]][:1] != ["opening"] and not any(l["kind"] == "opening" for l in lr["chat"])


def test_text_lesson_frames():
    L = dict(lesson="L2", condition="Text")
    evs = [ev(T0, "lesson_started", **L), ev(T0 + 1000, "document_ready", words=300, **L),
           ev(T0 + 2000, "chat_message", where="floating", role="user", text="what is COUNT?", **L),
           ev(T0 + 3000, "chat_message", where="floating", role="assistant", text="It counts.", **L)]
    evs += [ev(T0 + 9000, "quiz_answered", q_index=k, q_type="single", answer="b", correct=True, **L) for k in range(6)]
    for k, e in enumerate(evs):
        e["i"] = k
    ds = {"document_caches": {"0-1": {"document": "# Doc", "quizzes": QUIZ}}}
    lr = replay.lesson_replay("L2", "text", evs, [], ds)
    assert lr["kind"] == "text" and lr["doc"]["markdown"] == "# Doc" and len(lr["doc"]["quiz"]) == 6
    assert len(lr["frames"]) == len(evs) and all(f["ex"] is None for f in lr["frames"])
    assert replay.state_at(lr, T0 + 8999)["answers"] == [] and len(replay.state_at(lr, T0 + 9000)["answers"]) == 6
    assert [l["text"] for l in replay.state_at(lr, T0 + 2500)["chat"]] == ["what is COUNT?"]


def test_resolve_time():
    evs, calls = fake_lesson()          # T0 = 2027-01-15 08:00:00 UTC
    lr = replay.lesson_replay("L1", "doing", evs, calls, None)
    assert replay.resolve_time(lr, "08:00:05") == T0 + 5000
    assert replay.resolve_time(lr, "08:00:05.250") == T0 + 5250
    late = [dict(e, t=e["t"] + (15 * 3600 + 59 * 60 + 50) * 1000) for e in evs]   # starts 23:59:50
    lr2 = replay.lesson_replay("L1", "doing", late, [], None)
    assert replay.resolve_time(lr2, "00:00:10") == late[0]["t"] + 20000
    t = replay.resolve_time(lr, "07:59:00")
    assert t == T0 - 60000 and replay.state_at(lr, t)["frame"] == 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("OK")
