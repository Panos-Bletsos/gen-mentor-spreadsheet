"""AppTest: "Check my work" shows step-level feedback, and lesson_started logs no stale exercise id.

All writes go to tmp_path: the data store and the event log are patched before any run.
"""
import json
import os
import re
import sys
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND))

from streamlit.testing.v1 import AppTest  # noqa: E402

import config  # noqa: E402
import streamlit_js_eval as sje  # noqa: E402
import utils.event_log as event_log  # noqa: E402
import utils.state as state  # noqa: E402

LESSON = {"id": "L1", "number": 1, "topic": "SUM, AVERAGE, MAX, MIN", "scope_note": "x",
          "condition": "Doing", "band": "Foundational"}
SHEET = "Training Attendance"
STEPS = [
    {"goal": f"Step goal {i}", "hint": "h", "sheet": SHEET, "target": c, "formula": f, "explanation": "e", "cells": [c]}
    for i, (c, f) in enumerate([("E2", "=SUM(C2:C7)"), ("E3", "=AVERAGE(C2:C7)"),
                                ("E4", "=MAX(C2:C7)"), ("E5", "=MIN(C2:C7)")])
]
PLAN = {
    "exercise_id": "ex-new",
    "exercise_plan": {"scenario": "Attendance", "steps": STEPS},
    "spreadsheet_data": {"sheets": [{"name": SHEET, "cells": {"A1": "Date", "C1": "Attendees", "C2": 24}}]},
    "expected_values": {SHEET: {"E2": 135.0, "E3": 22.5, "E4": 25, "E5": 20}},
}
WRONG = {"1": {"4": {"f": "=SUM(C2,C7)", "v": 44}}, "2": {"4": {"f": "=AVERAGE(C2,C7)", "v": 22}},
         "3": {"4": {"f": "=MAX(C2,C7)", "v": 24}}, "4": {"4": {"f": "=MIN(C2,C7)", "v": 20}}}
RIGHT = {"1": {"4": {"f": "=SUM(C2:C7)", "v": 135}}, "2": {"4": {"f": "=AVERAGE(C2:C7)", "v": 22.5}},
         "3": {"4": {"f": "=MAX(C2:C7)", "v": 25}}, "4": {"4": {"f": "=MIN(C2:C7)", "v": 20}}}


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    store, events = tmp_path / "data_store.json", tmp_path / "events.jsonl"
    monkeypatch.setattr(state, "_get_data_store_path", lambda: store)
    monkeypatch.setattr(event_log, "LOG_PATH", events)
    monkeypatch.setattr(config, "participant_id", 1)
    monkeypatch.setattr(config, "review_force_fallback", True)  # a review never calls the backend here
    monkeypatch.chdir(FRONTEND)
    # Guard: never touch the real user_data files.
    assert state._get_data_store_path() == store and event_log.LOG_PATH == events
    return store, events


def _fake_js(cell_data):
    """streamlit_js_eval with the real one-render lag on a new key; cell_data["cd"] is the live sheet."""
    seen = set()

    def fake(**kw):
        key = kw["key"]
        if key not in seen:
            seen.add(key)
            return None
        snap = {"sheets": {"s1": {"name": SHEET, "cellData": cell_data["cd"]}}}
        return json.dumps({"snapshot": snap, "selection": None, "edits": [], "drain": "d-" + key})
    return fake


def _settle(at):
    for _ in range(6):
        if "_pending_tutor_action" not in at.session_state or at.session_state["_pending_tutor_action"] is None:
            return
        at.run()


def _click(at, label):
    """Click the button with this label; "Show hint" matches the hint row ("Show hint for step N")."""
    next(b for b in at.button if b.label == label or (label == "Show hint" and b.label.startswith("Show hint"))).click().run()
    _settle(at)


def _md(at):
    return " ".join(m.value for m in at.markdown)


def test_check_my_work_shows_step_feedback(sandbox, monkeypatch):
    _, events = sandbox
    live = {"cd": WRONG}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))
    at = AppTest.from_file(str(FRONTEND / "pages" / "exercise.py"), default_timeout=30)
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "exercising"
    at.session_state["exercise_plan"] = json.loads(json.dumps(PLAN))
    at.session_state["exercise_id"] = "ex-new"
    at.session_state["exercise_origin_session_id"] = "L1"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}
    at.run()
    at.run()
    assert not at.exception

    _click(at, "Check my work")
    assert not at.exception
    msg = "0 of 4 steps done. Step 1 is not right yet."
    assert msg in [t.value for t in at.toast]
    assert "Not right yet" in _md(at)                 # the step card's result line

    _click(at, "Show hint")
    assert not at.exception

    live["cd"] = RIGHT
    _click(at, "Check my work")
    assert not at.exception
    assert "All steps done." in [t.value for t in at.toast]
    assert "✓ Done" in _md(at)
    assert not at.session_state["lessons_done"].get("L1")          # done only when the review starts
    types = [json.loads(line)["type"] for line in events.read_text().splitlines()]
    assert "lesson_done" not in types


def test_lesson_started_has_no_stale_exercise(sandbox, monkeypatch):
    store, events = sandbox
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    at.session_state["exercise_id"] = "old-ex"
    at.session_state["current_step_index"] = 3
    at.session_state["hinted_steps"] = [1]
    at.session_state["answered_steps"] = [1]
    at.session_state["cell_results"] = {"S": {"E2": "correct"}}
    at.session_state["active_highlights"] = [{"sheet": "S", "ranges": ["E2"]}]
    at.session_state["exercise_origin_session_id"] = "L0"
    at.session_state["lessons_done"] = {}
    at.run()
    next(b for b in at.button if b.key == "start_L1_False").click().run()
    lines = [json.loads(line) for line in events.read_text().splitlines()]
    started = [e for e in lines if e["type"] == "lesson_started"]
    assert len(started) == 1
    assert started[0]["lesson"] == "L1" and started[0]["condition"] == "Doing"
    assert started[0]["exercise"] is None and started[0]["step"] == 0

    saved = json.loads(store.read_text())
    for src in (at.session_state, saved):
        assert src["hinted_steps"] == [] and src["answered_steps"] == []
        assert src["cell_results"] == {} and src["active_highlights"] is None
        assert src["current_step_index"] == 0
        assert src["exercise_regenerated_from"] is None


def _lines(events):
    return [json.loads(l) for l in events.read_text().splitlines()] if events.exists() else []


def _exercise_app():
    """A fresh AppTest = a fresh browser session; state comes only from data_store.json."""
    return AppTest.from_file(str(FRONTEND / "pages" / "exercise.py"), default_timeout=30)


def _seed(at):
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "exercising"
    at.session_state["exercise_plan"] = json.loads(json.dumps(PLAN))
    at.session_state["exercise_id"] = "ex-new"
    at.session_state["exercise_origin_session_id"] = "L1"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}


def test_exercise_ready_on_generation_resets_step_state(sandbox, monkeypatch):
    _, events = sandbox
    import utils.request_api as api
    monkeypatch.setattr(api, "start_exercise", lambda **kw: dict(json.loads(json.dumps(PLAN)), tutor_message="hi",
                                                                quality_summary={"quality_passed": False}))
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app()
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "loading"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}
    at.session_state["hinted_steps"] = [2]          # stale, from another exercise
    at.session_state["answered_steps"] = [2]
    at.run(); at.run(); at.run()
    assert not at.exception
    assert at.session_state["exercise_phase"] == "exercising"
    assert at.session_state["hinted_steps"] == [] and at.session_state["answered_steps"] == []
    ready = [e for e in _lines(events) if e["type"] == "exercise_ready"]
    assert len(ready) == 1
    r = ready[0]
    assert r["exercise"] == "ex-new" and r["lesson"] == "L1" and r["n_steps"] == 4 and r["step"] == 0
    assert r["quality_passed"] is False
    assert r["steps"][2] == {"index": 2, "sheet": SHEET, "cells": ["E4"], "goal": "Step goal 2",
                             "formula": "=MAX(C2:C7)", "expected": {"E4": 25}, "hint": "h", "explanation": "e"}


def test_hint_state_survives_reload(sandbox, monkeypatch):
    store, events = sandbox
    live = {"cd": dict(WRONG, **{"4": RIGHT["4"]})}   # step 4 (E5) is already right
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    _click(at, "Show hint")                          # step 1 hinted
    assert at.session_state["hinted_steps"] == [0]
    saved = json.loads(store.read_text())
    assert saved["hinted_steps"] == [0] and saved["current_step_index"] == 0
    assert saved["active_highlights"][0]["ranges"] == ["E2"]

    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))   # new browser session
    at2 = _exercise_app()
    at2.run(); at2.run()
    assert not at2.exception
    answer = next(b for b in at2.button if b.label == "Show answer")
    assert not any(b.label.startswith("Show hint") for b in at2.button) and not answer.disabled
    assert "Hint for step 1: h" in _md(at2)          # the used hint shows in the card
    lines = _lines(events)
    assert sum(e["type"] == "hint_requested" for e in lines) == 1
    hint_line = next(e for e in lines if e["type"] == "hint_requested")
    assert hint_line["marks"] >= 1 and hint_line["ranges"] == [{"sheet": saved["active_highlights"][0]["sheet"], "ranges": ["E2"]}]
    assert sum(e["type"] == "step_solved" for e in lines) == 1      # step 4 not re-logged after reload
    assert not any(e["type"] == "exercise_ready" for e in lines)    # only logged at generation


def _pill(at, i):
    return next(b for b in at.button if b.key == f"pill_{i}")


def _solved(events, step):
    return sum(e["type"] == "step_solved" and e["step"] == step for e in _lines(events))


def test_bad_snapshot_does_not_untick_solved_step(sandbox, monkeypatch):
    """A half-loaded snapshot (formula, no value yet) must not un-solve a step."""
    _, events = sandbox
    live = {"cd": dict(WRONG, **{"1": RIGHT["1"]})}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    _click(at, "Check my work")
    assert _solved(events, 0) == 1

    live["cd"] = dict(WRONG, **{"1": {"4": {"f": "=SUM(C2:C7)", "v": None}}})
    _click(at, "Check my work")
    assert not at.exception
    assert at.session_state["solved_steps"] == [0]
    assert at.session_state["current_step_index"] == 1
    assert _pill(at, 0).label == "✓"

    live["cd"] = RIGHT
    _click(at, "Check my work")
    _click(at, "Check my work")
    assert _solved(events, 0) == 1                       # never logged twice
    assert sum(e["type"] == "lesson_done" for e in _lines(events)) == 0   # no Finish: the lesson stays open


def test_iframe_gets_sheet_key_before_univer_js(sandbox, monkeypatch):
    """The saved-sheet key is set before univer.js runs; a hint draws in the live iframe, never reloads it."""
    import streamlit.components.v1 as components
    htmls, calls = [], []
    monkeypatch.setattr(components, "html", lambda html, **kw: htmls.append(html))
    fake = _fake_js({"cd": WRONG})
    monkeypatch.setattr(sje, "streamlit_js_eval", lambda **kw: (calls.append(kw), fake(**kw))[1])
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    assert not at.exception
    html = htmls[-1]
    assert html.index('window.__SHEET_KEY__ = "ex-new"') < html.index("var univerAPI;")
    _click(at, "Show hint")
    assert not at.exception
    assert htmls[-1] == html
    hint = [c for c in calls if c["key"] == "show_hint_ex-new_1"]
    js = hint[-1]["js_expressions"] if hint else ""
    assert "showHintMarks" in js and '"r1": 1, "c1": 4' in js   # amber box over E2 (0-based)


def test_chat_fallback_is_logged_when_backend_down(sandbox, monkeypatch):
    """The assistant fallback line is logged like any other chat reply."""
    _, events = sandbox
    import utils.request_api as api
    monkeypatch.setattr(api, "chat_with_tutor_exercise", lambda *a, **kw: None)
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    at.chat_input[0].set_value("help").run()
    _settle(at)
    assert not at.exception
    fallback = "I'm having trouble connecting. Please try again."
    chats = [(e["role"], e["text"]) for e in _lines(events) if e["type"] == "chat_message"]
    assert chats == [("user", "help"), ("assistant", fallback)]
    assert at.session_state["exercise_messages"][-1] == {"role": "assistant", "content": fallback}


@pytest.mark.parametrize("scenario", ["Attendance", "word " * 24])
def test_exercise_scenario_shown_in_full(sandbox, monkeypatch, scenario):
    """The scenario is shown in full in the panel's scenario card; the top bar names the lesson."""
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.session_state["exercise_plan"]["exercise_plan"]["scenario"] = scenario.strip()
    at.run(); at.run()
    assert not at.exception
    assert at.caption[0].value == scenario.strip()
    assert any(m.value == "**Exercise 1** · SUM, AVERAGE, MAX, MIN" for m in at.markdown)


def test_try_again_sends_one_request_per_click(sandbox, monkeypatch):
    import utils.request_api as api
    calls = []
    monkeypatch.setattr(api, "start_exercise", lambda **kw: calls.append(kw) or None)
    at = _exercise_app()
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "loading"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}
    at.run()
    assert not at.exception and len(calls) == 1
    next(b for b in at.button if b.label == "Try again").click().run()
    assert len(calls) == 2
    assert at.session_state["exercise_phase"] == "loading"


def test_new_exercise_button_only_when_quality_failed(sandbox, monkeypatch):
    """The button shows only for quality_passed False, and not once the lesson is done."""
    cases = [({"quality_passed": False}, {}, True), ({"quality_passed": True}, {}, False),
             (None, {}, False), ({"quality_passed": False}, {"L1": True}, False)]
    for quality, done, shown in cases:
        monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
        at = _exercise_app(); _seed(at)
        if quality is not None:
            at.session_state["exercise_plan"]["quality_summary"] = quality
        at.session_state["lessons_done"] = done
        at.run(); at.run()
        assert not at.exception
        assert any(b.label == "Get a new exercise" for b in at.button) is shown, (quality, done)


def test_new_exercise_replaces_broken_one(sandbox, monkeypatch):
    """A new exercise with the same topic, empty chat and steps; regenerated logged before ready."""
    _, events = sandbox
    import streamlit.components.v1 as components
    import utils.request_api as api
    from utils.tutor_help import exercise_start_args
    htmls, calls = [], []
    monkeypatch.setattr(components, "html", lambda html, **kw: htmls.append(html))
    new = dict(json.loads(json.dumps(PLAN)), exercise_id="ex-2", tutor_message="hi",
               quality_summary={"quality_passed": True})
    monkeypatch.setattr(api, "start_exercise", lambda **kw: calls.append(kw) or json.loads(json.dumps(new)))
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.session_state["exercise_plan"]["quality_summary"] = {"quality_passed": False}
    at.session_state["hinted_steps"] = [0]
    at.session_state["answered_steps"] = [1]
    at.session_state["solved_steps"] = [2]
    at.session_state["exercise_messages"] = [{"role": "assistant", "content": "old"}]
    at.session_state["_lessons_started"] = ["L1"]
    at.run(); at.run()
    _click(at, "Get a new exercise")
    at.run(); at.run()
    assert not at.exception
    assert at.session_state["exercise_phase"] == "exercising"
    assert at.session_state["exercise_id"] == "ex-2"
    for k in ("hinted_steps", "answered_steps", "solved_steps"):
        assert at.session_state[k] == []
    assert at.session_state["exercise_messages"] == [{"role": "assistant", "content": "hi"}]
    assert at.session_state["exercise_regenerated_from"] is None
    topic, extra = exercise_start_args(LESSON)
    assert len(calls) == 1 and calls[0]["topic"] == topic and calls[0]["extra_context"] == extra
    lines = _lines(events)
    types = [e["type"] for e in lines]
    assert "lesson_started" not in types
    regen = next(e for e in lines if e["type"] == "exercise_regenerated")
    assert regen["old_exercise"] == "ex-new" and regen["new_exercise"] == "ex-2"
    assert regen["exercise"] == "ex-2" and regen["lesson"] == "L1" and regen["condition"] == "Doing"
    ready = [e for e in lines if e["type"] == "exercise_ready"]
    assert len(ready) == 1 and ready[0]["exercise"] == "ex-2"
    assert types.index("exercise_regenerated") < types.index("exercise_ready")
    assert types.index("new_exercise_requested") < types.index("exercise_regenerated")
    req = next(e for e in lines if e["type"] == "new_exercise_requested")
    assert req["t_ms"] <= ready[0]["t_ms"]
    assert req["reason"] == "quality"
    assert not any(b.label == "Get a new exercise" for b in at.button)
    assert 'window.__SHEET_KEY__ = "ex-2"' in htmls[-1]


def test_new_exercise_click_logged_before_generation(sandbox, monkeypatch):
    """The click is logged at once (wait start for lesson time), also when the generation then fails."""
    _, events = sandbox
    import utils.request_api as api
    monkeypatch.setattr(api, "start_exercise", lambda **kw: None)
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.session_state["exercise_plan"]["quality_summary"] = {"quality_passed": False}
    at.session_state["_lessons_started"] = ["L1"]
    at.run(); at.run()
    _click(at, "Get a new exercise")
    at.run()
    assert not at.exception
    lines = _lines(events)
    req = [e for e in lines if e["type"] == "new_exercise_requested"]
    assert len(req) == 1, lines
    r = req[0]
    assert r["old_exercise"] == "ex-new" and r["exercise"] == "ex-new"
    assert r["lesson"] == "L1" and r["condition"] == "Doing"
    assert not any(e["type"] == "exercise_regenerated" for e in lines)


# ---------------------------------------------------------------------------
# step_checked; Finish at any time ends the lesson (now through the review)
# ---------------------------------------------------------------------------

def _fake_js_cached(cell_data):
    """Like _fake_js, but a key keeps the value it first returned, as a real component does."""
    seen, cache = set(), {}

    def fake(**kw):
        key = kw["key"]
        if key not in seen:
            seen.add(key)
            return None
        if key not in cache:
            snap = {"sheets": {"s1": {"name": SHEET, "cellData": json.loads(json.dumps(cell_data["cd"]))}}}
            cache[key] = json.dumps({"snapshot": snap, "selection": None, "edits": [], "drain": "d-" + key})
        return cache[key]
    return fake


def _of(events, kind):
    return [e for e in _lines(events) if e["type"] == kind]


def _btn(at, label):
    return next((b for b in at.button if b.label == label), None)


def _stub_chat(monkeypatch, reply=None, calls=None):
    import utils.request_api as api
    reply = reply or {"response": "Well done on the steps you solved. Practise ranges.", "tool_calls": []}

    def fake(*a, **kw):
        if calls is not None:
            calls.append(json.loads(json.dumps((a, kw), default=str)))
        return reply
    monkeypatch.setattr(api, "chat_with_tutor_exercise", fake)


def _start(monkeypatch, live, quality=None):
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js_cached(live))
    at = _exercise_app(); _seed(at)
    if quality is not None:
        at.session_state["exercise_plan"]["quality_summary"] = quality
    at.run(); at.run()
    assert not at.exception
    return at


def _reload(store, monkeypatch, live):
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js_cached(live))
    at = _exercise_app()
    at.run(); at.run()
    assert not at.exception
    return at


def _card(at, n):
    """(toggle value, action button) of the L{n} card on the Learning Path page."""
    toggle = next(t for t in at.toggle if t.key == f"if_learned_L{n}")
    button = next(b for b in at.button if b.key.startswith(f"start_L{n}_"))
    return toggle.value, button


def _path_app(store):
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    for k, v in json.loads(store.read_text()).items():
        at.session_state[k] = v
    at.run()
    assert not at.exception
    return at


def test_step_checked_logged_once_per_change(sandbox, monkeypatch):
    """Also checks that a reload logs no new line."""
    store, events = sandbox
    live = {"cd": WRONG}
    at = _start(monkeypatch, live)
    _click(at, "Check my work")
    at.run(); at.run()
    live["cd"] = RIGHT
    _click(at, "Check my work")
    live["cd"] = WRONG
    _click(at, "Check my work")
    assert not at.exception
    checks = _of(events, "step_checked")
    assert [(e["step"], e["status"], e["trigger"]) for e in checks] == [
        (0, "wrong_value", "auto"), (1, "wrong_value", "auto"), (2, "wrong_value", "auto"), (3, "wrong_range", "auto"),
        (0, "correct", "button"), (1, "correct", "button"), (2, "correct", "button"), (3, "correct", "button")]
    assert checks[3]["cells"] == {"E5": "wrong_range"}
    lines = _lines(events)
    for i in range(4):
        c = next(k for k, e in enumerate(lines) if e["type"] == "step_checked" and e["step"] == i and e["status"] == "correct")
        s = next(k for k, e in enumerate(lines) if e["type"] == "step_solved" and e["step"] == i)
        assert c < s
    assert len(at.session_state["check_history"]) == 8

    at2 = _reload(store, monkeypatch, live)                     # reload, same (WRONG) sheet
    assert len(_of(events, "step_checked")) == 8
    assert len(at2.session_state["check_history"]) == 8


def test_finish_with_open_steps_ends_lesson(sandbox, monkeypatch):
    """Finish starts the review (plain script here); the lesson shows as Completed on the path."""
    store, events = sandbox
    at = _start(monkeypatch, {"cd": WRONG})
    assert not _btn(at, "Finish Exercise").disabled
    _click(at, "Finish Exercise")
    assert not at.exception
    assert len(_of(events, "lesson_done")) == 1 and at.session_state["lessons_done"]["L1"] is True
    assert at.session_state["exercise_finished"] is True
    path = _path_app(store)
    done, button = _card(path, 1)
    assert done is True and button.label == "Completed" and button.disabled
    done, button = _card(path, 2)
    assert done is False and button.label == "Learning" and not button.disabled


def test_new_exercise_button_hidden_when_all_steps_done(sandbox, monkeypatch):
    at = _start(monkeypatch, {"cd": RIGHT}, quality={"quality_passed": False})
    assert at.session_state["solved_steps"] == [0, 1, 2, 3]
    assert not at.session_state["lessons_done"].get("L1") and not at.session_state["exercise_finished"]
    assert _btn(at, "Get a new exercise") is None


def test_learning_path_no_locks_and_conditions(sandbox, monkeypatch):
    import utils.request_api as api
    from utils.curriculum import CURRICULUM_GOAL_NAME

    def boom(*a, **kw):
        raise AssertionError("no scheduling on the Learning Path page")
    monkeypatch.setattr(api, "schedule_learning_path", boom)
    monkeypatch.setattr(api, "reschedule_learning_path", boom)
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    at.session_state["lessons_done"] = {}
    at.run()
    assert not at.exception
    learning = [b for b in at.button if b.label == "Learning"]
    assert len(learning) == 10 and not any(b.disabled for b in learning)
    conds = [c.value for c in at.caption if c.value.startswith("Lesson type: ")]
    assert conds[:2] == ["Lesson type: Doing", "Lesson type: Text"] and len(conds) == 10
    assert not any(c.value.startswith("Condition") or "group" in c.value for c in at.caption)
    assert not any("Re-schedule" in b.label for b in at.button)
    assert not any(e.label in ("View Skill Details", "Re-schedule Learning Path") for e in at.expander)
    assert at.session_state["goals"][0]["learning_goal"] == CURRICULUM_GOAL_NAME


def test_learning_path_out_of_order_routing(sandbox):
    store, events = sandbox
    at = _path_app_fresh()
    next(b for b in at.button if b.key == "start_L5_False").click().run()   # switch_page cannot resolve under AppTest; state is set before it
    assert at.session_state["current_lesson"]["id"] == "L5"
    assert at.session_state["exercise_phase"] == "loading"
    started = _of(events, "lesson_started")
    assert [(e["lesson"], e["condition"]) for e in started] == [("L5", "Doing")]

    at2 = _path_app(store)
    next(b for b in at2.button if b.key == "start_L4_False").click().run()   # switch_page cannot resolve under AppTest; state is set before it
    assert at2.session_state["selected_session_id"] == 3
    started = _of(events, "lesson_started")
    assert [(e["lesson"], e["condition"]) for e in started] == [("L5", "Doing"), ("L4", "Text")]


def test_learning_path_done_state_and_finish_message(sandbox):
    finish = "You have finished the course. Press **Start final test** at the bottom of the page."
    at = _path_app_fresh({})
    assert any(b.label == "Start final test" for b in at.button)  # shown even with 0 lessons done
    at = _path_app_fresh({"L3": True})
    done, button = _card(at, 3)
    assert done is True and button.label == "Completed" and button.disabled
    assert any("1/10 sessions completed" in m.value for m in at.markdown)
    assert finish not in [s.value for s in at.success]

    at = _path_app_fresh({f"L{n}": True for n in range(1, 11)})
    assert finish in [s.value for s in at.success]
    assert not any(b.label == "Learning" for b in at.button)


def _open_test_dialog(at):
    next(b for b in at.button if b.label == "Start final test").click().run()
    assert not at.exception
    return at


def test_final_test_dialog_cancel_changes_nothing(sandbox):
    _, events = sandbox
    at = _open_test_dialog(_path_app_fresh({"L1": True}))
    text = " ".join(m.value for m in at.markdown)
    assert "L2:" in text and "L10:" in text and "L1:" not in text
    assert "30 minutes" in at.warning[0].value and "only once" in at.warning[0].value
    next(b for b in at.button if b.label == "Cancel").click().run()
    assert "final_test" not in at.session_state
    assert not events.exists() or "test_confirmed" not in events.read_text()


def test_final_test_dialog_confirm_locks_and_logs(sandbox, monkeypatch):
    import streamlit as st
    import utils.final_test as ft
    _, events = sandbox
    switched = []
    monkeypatch.setattr(st, "switch_page", lambda page: switched.append(page) or st.stop())
    # AppTest 1.40 has no fragment reruns, so a click inside st.dialog never reaches it.
    # Render the dialog inline and press "Start final test" then "Start test" in one run.
    real_button = st.button
    monkeypatch.setattr(st, "dialog", lambda *a, **k: (lambda f: f))
    monkeypatch.setattr(st, "button", lambda label, *a, **k: real_button(label, *a, **k)
                        or label in ("Start final test", "Start test"))
    at = _path_app_fresh({"L1": True, "L3": True})
    assert switched == ["pages/final_test.py"]
    monkeypatch.setattr(st, "button", real_button)
    t = at.session_state["final_test"]
    assert ft.is_locked(t) and t["phase"] == "rules" and t["lessons_done_at_start"] == ["L1", "L3"]
    assert at.session_state["current_lesson"] is None
    line = [json.loads(l) for l in events.read_text().splitlines() if '"test_confirmed"' in l][-1]
    assert line["lessons_not_done"] == ["L2"] + [f"L{n}" for n in range(4, 11)]


def test_lock_guard_sends_lesson_pages_to_the_test(sandbox, monkeypatch):
    import streamlit as st
    import utils.final_test as ft
    switched = []
    monkeypatch.setattr(st, "switch_page", lambda page: switched.append(page) or st.stop())
    locked = ft.create(1, [], ft.load_items(), 0.0)
    for page in ("learning_path.py", "exercise.py", "knowledge_document.py"):
        at = AppTest.from_file(str(FRONTEND / "pages" / page), default_timeout=30)
        at.session_state["final_test"] = locked
        at.run()
        assert not at.exception, page
    assert switched == ["pages/final_test.py"] * 3


def _path_app_fresh(done=None):
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    at.session_state["lessons_done"] = done or {}
    at.run()
    assert not at.exception
    return at


def test_normal_chat_payload_unchanged(sandbox, monkeypatch):
    _, events = sandbox
    calls = []
    _stub_chat(monkeypatch, reply={"response": "SUM adds numbers.", "tool_calls": []}, calls=calls)
    at = _start(monkeypatch, {"cd": WRONG})
    assert at.session_state["check_history"]
    at.chat_input[0].set_value("what does SUM do?").run()
    _settle(at)
    assert not at.exception
    args, kw = calls[-1]
    assert kw["mode"] == "exercise" and kw.get("lifecycle") is None
    assert set(kw["exercise_context"]) == {"plan", "sheet_snapshot", "selection", "current_step", "forbidden_formula"}
    assert args[0][-1] == {"role": "user", "content": "what does SUM do?", "step": 0}
    assert args[0] == at.session_state["exercise_messages"][:-1]
    assert "Mistakes" not in str(args) and "Mistakes" not in str(kw)
    assert {e["trigger"] for e in _of(events, "step_checked")} == {"auto"}


# ---------------------------------------------------------------------------
# Exercise panel: one step at a time
# ---------------------------------------------------------------------------

def _key(at, key):
    return next(b for b in at.button if b.key == key)


def test_pill_and_arrows_change_shown_step(sandbox, monkeypatch):
    _, events = sandbox
    at = _start(monkeypatch, {"cd": WRONG})
    assert at.session_state["shown_step"] == 0
    assert "Step 1 of 4" in _md(at)
    _key(at, "pill_2").click().run()
    assert at.session_state["shown_step"] == 2 and "Step 3 of 4" in _md(at)
    assert "Hints are for step 1, your current step." in _md(at)
    _key(at, "step_next").click().run()
    assert at.session_state["shown_step"] == 3
    _key(at, "go_step").click().run()
    assert at.session_state["shown_step"] == 0
    assert any(b.label == "Show hint for step 1" for b in at.button)
    views = [(e["shown_step"], e["how"]) for e in _of(events, "step_viewed")]
    assert views == [(2, "pill"), (3, "arrow"), (0, "pill")]


def test_check_moves_card_only_on_button(sandbox, monkeypatch):
    _, events = sandbox
    live = {"cd": WRONG}
    _stub_chat(monkeypatch)
    at = _start(monkeypatch, live)
    live["cd"] = dict(WRONG, **{"1": RIGHT["1"]})
    at.chat_input[0].set_value("hi").run()            # auto check: step 1 solved, card stays
    _settle(at)
    assert at.session_state["solved_steps"] == [0] and at.session_state["shown_step"] == 0
    assert "✓ Done" in _md(at)
    _click(at, "Check my work")                        # button: moves to the first open step
    assert at.session_state["shown_step"] == 1
    assert [(e["shown_step"], e["how"]) for e in _of(events, "step_viewed")] == [(1, "auto")]


def test_chat_event_has_shown_step_and_label(sandbox, monkeypatch):
    _, events = sandbox
    calls = []
    _stub_chat(monkeypatch, reply={"response": "ok", "tool_calls": []}, calls=calls)
    at = _start(monkeypatch, {"cd": WRONG})
    _key(at, "pill_1").click().run()
    at.chat_input[0].set_value("is this right?").run()
    _settle(at)
    assert not at.exception
    user = next(e for e in _of(events, "chat_message") if e["role"] == "user")
    assert user["shown_step"] == 1 and user["step"] == 0
    reply = next(e for e in _of(events, "chat_message") if e["role"] == "assistant")
    assert reply["shown_step"] == 1
    _, kw = calls[-1]
    assert kw["exercise_context"]["current_step"]["number"] == 2
    assert kw["exercise_context"]["current_step"]["goal"] == "Step goal 1"
    assert '<span class="step-tag">Step 2</span>' in _md(at)


def test_hint_event_has_shown_step(sandbox, monkeypatch):
    _, events = sandbox
    at = _start(monkeypatch, {"cd": WRONG})
    _click(at, "Show hint")
    h = _of(events, "hint_requested")
    assert len(h) == 1 and h[0]["step"] == 0 and h[0]["shown_step"] == 0
    assert "Hint for step 1: h" in _md(at)


def test_fold_logs_panel_toggled(sandbox, monkeypatch):
    _, events = sandbox
    at = _start(monkeypatch, {"cd": WRONG})
    _key(at, "fold_scenario_btn").click().run()
    assert not any(c.value == "Attendance" for c in at.caption)
    _key(at, "fold_step_btn").click().run()
    assert not any(b.key == "pill_0" for b in at.button)
    assert '<div class="sb"><b>Step 1 of 4</b>' in _md(at)
    _key(at, "unfold_step_btn").click().run()
    _key(at, "fold_scenario_btn").click().run()
    assert any(c.value == "Attendance" for c in at.caption) and any(b.key == "pill_0" for b in at.button)
    toggles = [(e["part"], e["open"]) for e in _of(events, "panel_toggled")]
    assert toggles == [("scenario", False), ("step", False), ("step", True), ("scenario", True)]


def test_learning_path_as_first_script_loads_saved_state(sandbox):
    """Regression: right after a server (re)start, a browser on /learning_path runs the page without main.py
    (Streamlit's pages/ fallback). The page must still load data_store.json, or it saves over it and the
    final-test dialog sees no lessons done (wrong lessons_done_at_start)."""
    store, events = sandbox
    store.write_text(json.dumps({"lessons_done": {"L1": True}, "_lessons_started": ["L1"]}))
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    at.run()                                        # nothing seeded: a fresh session
    assert not at.exception
    assert at.session_state["lessons_done"] == {"L1": True}
    saved = json.loads(store.read_text())
    assert saved["lessons_done"] == {"L1": True} and saved["_lessons_started"] == ["L1"]
    _toggle, button = _card(at, 1)
    assert button.label == "Completed"


def test_learning_path_as_first_script_keeps_the_lock(sandbox):
    """Same entry path: a saved, confirmed final test must still close the lessons."""
    from utils import final_test as ft
    store, events = sandbox
    store.write_text(json.dumps({"final_test": ft.create(1, [], ft.load_items(), 0.0)}))
    at = AppTest.from_file(str(FRONTEND / "pages" / "learning_path.py"), default_timeout=30)
    at.run()                                        # switch_page cannot resolve under AppTest; nothing renders
    assert not [b for b in at.button if b.label == "Learning"]
    assert "Learning Path" not in [t.value for t in at.title]
