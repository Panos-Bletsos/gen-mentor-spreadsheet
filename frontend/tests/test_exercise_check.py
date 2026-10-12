"""AppTest: "Check my work" shows step-level feedback, and lesson_started logs no stale exercise id.

All writes go to tmp_path: the data store and the event log are patched before any run.
"""
import json
import os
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
    next(b for b in at.button if b.label == label).click().run()
    _settle(at)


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
    assert [w.value for w in at.warning] == [msg]

    _click(at, "Get a hint")
    assert not at.exception
    assert not at.warning and not at.success

    live["cd"] = RIGHT
    _click(at, "Check my work")
    assert not at.exception
    assert "All steps done." in [t.value for t in at.toast]
    assert [s.value for s in at.success] == ["All steps done."]
    assert at.session_state["lessons_done"]["L1"] is True
    types = [json.loads(line)["type"] for line in events.read_text().splitlines()]
    assert "lesson_done" in types


def test_lesson_started_has_no_stale_exercise(sandbox, monkeypatch):
    store, events = sandbox
    at = AppTest.from_file(str(FRONTEND / "pages" / "lessons.py"), default_timeout=30)
    at.session_state["exercise_id"] = "old-ex"
    at.session_state["current_step_index"] = 3
    at.session_state["hinted_steps"] = [1]
    at.session_state["answered_steps"] = [1]
    at.session_state["cell_results"] = {"S": {"E2": "correct"}}
    at.session_state["active_highlights"] = [{"sheet": "S", "ranges": ["E2"]}]
    at.session_state["exercise_origin_session_id"] = "L0"
    at.session_state["lessons_done"] = {}
    at.run()
    next(b for b in at.button if b.key == "open_L1").click().run()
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
    monkeypatch.setattr(api, "start_exercise", lambda **kw: dict(json.loads(json.dumps(PLAN)), tutor_message="hi"))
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
    assert r["steps"][2] == {"index": 2, "sheet": SHEET, "cells": ["E4"], "goal": "Step goal 2"}


def test_hint_state_survives_reload(sandbox, monkeypatch):
    store, events = sandbox
    live = {"cd": dict(WRONG, **{"4": RIGHT["4"]})}   # step 4 (E5) is already right
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    _click(at, "Get a hint")                         # step 1 hinted
    assert at.session_state["hinted_steps"] == [0]
    saved = json.loads(store.read_text())
    assert saved["hinted_steps"] == [0] and saved["current_step_index"] == 0
    assert saved["active_highlights"][0]["ranges"] == ["E2"]

    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js(live))   # new browser session
    at2 = _exercise_app()
    at2.run(); at2.run()
    assert not at2.exception
    hint = next(b for b in at2.button if b.label == "Get a hint")
    answer = next(b for b in at2.button if b.label == "Show answer")
    assert hint.disabled and not answer.disabled
    _click(at2, "Show answer")
    lines = _lines(events)
    assert sum(e["type"] == "hint_requested" for e in lines) == 1
    assert sum(e["type"] == "answer_requested" for e in lines) == 1
    assert sum(e["type"] == "step_solved" for e in lines) == 1      # step 4 not re-logged after reload
    assert not any(e["type"] == "exercise_ready" for e in lines)    # only logged at generation
    assert json.loads(store.read_text())["answered_steps"] == [0]


def test_iframe_gets_sheet_key_before_univer_js(sandbox, monkeypatch):
    """Q-09: the saved-sheet key is set before univer.js runs and changes on every hint."""
    import streamlit.components.v1 as components
    htmls = []
    monkeypatch.setattr(components, "html", lambda html, **kw: htmls.append(html))
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.run(); at.run()
    assert not at.exception
    html = htmls[-1]
    assert html.index('window.__SHEET_KEY__ = "ex-new:0"') < html.index("var univerAPI;")
    _click(at, "Get a hint")
    assert 'window.__SHEET_KEY__ = "ex-new:1"' in htmls[-1]


def test_chat_fallback_is_logged_when_backend_down(sandbox, monkeypatch):
    """F4: the assistant fallback line is logged like any other chat reply."""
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
def test_exercise_title_cut_at_word_boundary(sandbox, monkeypatch, scenario):
    """F6: a long scenario is cut at a word boundary with an ellipsis; a short one is unchanged."""
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake_js({"cd": WRONG}))
    at = _exercise_app(); _seed(at)
    at.session_state["exercise_plan"]["exercise_plan"]["scenario"] = scenario.strip()
    at.run(); at.run()
    assert not at.exception
    title = at.header[0].value
    if len(scenario.strip()) <= 80:
        assert title == scenario
    else:
        assert len(scenario.strip()) > 110
        assert title.endswith("…") and len(title) <= 81
        assert title[:-1].endswith("word") and scenario.startswith(title[:-1] + " ")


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
