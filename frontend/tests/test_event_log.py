import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
from utils.event_log import build_event, collect_quiz_answers, edits_to_events, log_event, step_map  # noqa: E402

LESSON = {"id": "L3", "number": 3, "topic": "LEFT", "scope_note": "x", "condition": "Doing", "band": "F"}


def test_build_event_context_and_overrides(monkeypatch):
    monkeypatch.setattr(config, "participant_id", 3)
    now = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)
    state = {"current_lesson": LESSON, "exercise_id": "ex1", "current_step_index": 1}
    e = build_event("hint_requested", state, {}, now=now)
    assert e["type"] == "hint_requested"
    assert e["participant_id"] == 3 and e["group"] == "A"
    assert e["lesson"] == "L3" and e["condition"] == "Doing"
    assert e["exercise"] == "ex1" and e["step"] == 1
    assert e["t_ms"] == int(now.timestamp() * 1000)
    assert e["ts"] == "2026-01-02T03:04:05.678Z"

    e = build_event("x", {"current_lesson": None}, {"step": 3, "t_ms": 5})
    assert e["lesson"] is None and e["condition"] is None
    assert e["step"] == 3 and e["t_ms"] == 5


def test_log_event_appends_lines(tmp_path):
    path = tmp_path / "sub" / "events.jsonl"
    log_event("chat_message", state={"current_lesson": LESSON}, path=path, text="Γεια σου")
    log_event("answer_requested", state={}, path=path, step=0)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first, second = (json.loads(l) for l in lines)
    assert first["type"] == "chat_message" and first["text"] == "Γεια σου"
    assert second["type"] == "answer_requested" and second["step"] == 0
    blocker = tmp_path / "file"
    blocker.write_text("x")
    log_event("x", state={}, path=blocker / "events.jsonl")  # must not raise


def test_edits_to_events():
    raw = [
        {"t_ms": 1000, "lesson": "L1", "sheet": "Sales", "cell": "D2", "f": "=SUM(B2:B3)", "v": None},
        {"t_ms": 2000, "lesson": "L1", "sheet": "Sales", "cell": "B2", "f": None, "v": 5},
        {"t_ms": 3000, "lesson": "L1", "sheet": "Sales", "f": "=1"},
    ]
    out = edits_to_events(raw)
    assert len(out) == 2
    assert out[0]["is_formula"] is True and out[0]["content"] == "=SUM(B2:B3)"
    assert out[0]["t_ms"] == 1000 and out[0]["lesson"] == "L1" and out[0]["cell"] == "D2"
    assert out[0]["ts"].startswith("1970-01-01T00:00:01")
    assert out[1]["is_formula"] is False and out[1]["content"] == 5


def test_collect_quiz_answers():
    quiz = {
        "single_choice_questions": [{"question": "S?", "options": ["a", "b"], "correct_option": 1}],
        "multiple_choice_questions": [{"question": "M?", "options": ["x", "y", "z"], "correct_options": [0, 2]}],
        "true_false_questions": [{"question": "T?", "correct_answer": True}],
        "short_answer_questions": [{"question": "A?", "expected_answer": "Sum "}],
    }
    state = {
        "single_0": "b",  # right
        "multi_0_option_0": True, "multi_0_option_1": True, "multi_0_option_2": False,  # wrong
        "tf_0": None,  # blank
        "short_0": " sum",  # right
    }
    out = collect_quiz_answers(quiz, state)
    assert [a["q_index"] for a in out] == [0, 1, 2, 3]
    assert [a["q_type"] for a in out] == ["single", "multi", "true_false", "short"]
    assert [a["correct"] for a in out] == [True, False, False, True]
    assert out[1]["answer"] == ["x", "y"]
    assert out[2]["answer"] is None
    assert out[0]["question"] == "S?"


def test_lesson_started_fields_override_old_exercise():
    state = {"current_lesson": LESSON, "exercise_id": "old-ex", "current_step_index": 2}
    e = build_event("lesson_started", state, {"exercise": None, "step": None})
    assert e["exercise"] is None and e["step"] is None


def test_step_map_resolves_first_sheet_and_copies_cells():
    result = {
        "exercise_plan": {"steps": [
            {"goal": "Total", "sheet": "", "cells": ["E2"], "formula": "=SUM(C{row})", "hint": "h0",
             "explanation": "x0"},
            {"goal": "Avg", "sheet": "Other", "cells": ["B2", "B3"]},
            {"goal": "No cells"},
        ]},
        "spreadsheet_data": {"sheets": [{"name": "Data", "cells": {}}, {"name": "Other", "cells": {}}]},
        "expected_values": {"Data": {"E2": 1}},
    }
    assert step_map(result) == [
        {"index": 0, "sheet": "Data", "cells": ["E2"], "goal": "Total", "formula": "=SUM(C{row})",
         "expected": {"E2": 1}, "hint": "h0", "explanation": "x0"},
        {"index": 1, "sheet": "Other", "cells": ["B2", "B3"], "goal": "Avg", "formula": "",
         "expected": {"B2": None, "B3": None}, "hint": "", "explanation": ""},
        {"index": 2, "sheet": "Data", "cells": [], "goal": "No cells", "formula": "",
         "expected": {}, "hint": "", "explanation": ""},
    ]
    assert step_map({}) == [] and step_map(None) == []


def test_edit_keeps_its_own_exercise(tmp_path):
    raw = [{"t_ms": 1000, "lesson": "L1", "exercise": "old-ex", "sheet": "S", "cell": "E2", "f": "=1", "v": 1},
           {"t_ms": 2000, "lesson": "L1", "sheet": "S", "cell": "E3", "f": "=2", "v": 2}]  # pre-change edit
    path = tmp_path / "events.jsonl"
    state = {"current_lesson": LESSON, "exercise_id": "new-ex", "current_step_index": 0}
    for e in edits_to_events(raw):
        log_event("cell_edit", state=state, path=path, **e)
    lines = [json.loads(l) for l in path.read_text().splitlines()]
    assert [l["exercise"] for l in lines] == ["old-ex", "new-ex"]
    assert [l["lesson"] for l in lines] == ["L1", "L1"]


def test_univer_stamps_exercise():
    root = Path(__file__).resolve().parents[1]
    assert "exercise: window.__EXERCISE_ID__" in (root / "assets/univer/univer.js").read_text()
    assert "window.__EXERCISE_ID__ = " in (root / "pages/exercise.py").read_text()
