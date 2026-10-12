import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.tutor_help import (  # noqa: E402
    answer_text,
    can_answer,
    can_hint,
    exercise_start_args,
    hint_text,
    leaks_formula,
    step_formula,
    step_highlight,
)

COL_STEP = {
    "goal": "Compute revenue for each row",
    "hint": "Revenue is price times quantity.",
    "sheet": "Sales",
    "target": "Revenue",
    "formula": "=B{row}*C{row}",
    "explanation": "Multiplying price by quantity gives the revenue of that row.",
    "cells": ["D2", "D3", "D4"],
}
CELL_STEP = {
    "goal": "Total revenue",
    "hint": "Add up the revenue column.",
    "sheet": "Sales",
    "target": "D5",
    "formula": "=SUM(D2:D4)",
    "explanation": "",
    "cells": ["D5"],
}


def test_exercise_start_args():
    lesson = {"id": "L3", "number": 3, "topic": "SUMIF", "scope_note": "Only SUMIF, one criterion."}
    topic, ctx = exercise_start_args(lesson)
    assert topic == "L3: SUMIF"
    assert "Only SUMIF, one criterion." in ctx
    assert ctx.startswith("Lesson scope")


def test_step_formula():
    assert step_formula(COL_STEP) == "=B2*C2"
    assert step_formula(CELL_STEP) == "=SUM(D2:D4)"


def test_hint_text_uses_hint():
    t = hint_text(COL_STEP, 0)
    assert t.startswith("Hint for step 1:")
    assert "price times quantity" in t


def test_hint_text_fallbacks():
    empty = dict(COL_STEP, hint="")
    assert hint_text(empty, 0) == "Hint for step 1: Look at the highlighted cells. " + COL_STEP["goal"]
    leaky = dict(COL_STEP, hint="Type =B2*C2 into D2.")
    t = hint_text(leaky, 0)
    assert not leaks_formula(t, "=B2*C2")
    assert COL_STEP["goal"] in t


def test_answer_text_column_step():
    t = answer_text(COL_STEP, 0)
    assert "`=B2*C2`" in t
    assert "D2" in t
    assert "fill it down" in t
    assert COL_STEP["explanation"] in t
    assert "yourself" in t


def test_answer_text_single_cell_falls_back_to_goal():
    t = answer_text(CELL_STEP, 1)
    assert "`=SUM(D2:D4)`" in t
    assert "fill it down" not in t
    assert CELL_STEP["goal"] in t


def test_step_highlight_shape():
    assert step_highlight(COL_STEP) == [{"sheet": "Sales", "ranges": ["D2", "D3", "D4"], "color": "#fff3cd"}]


def test_can_hint_can_answer():
    hinted, answered = [], []
    assert can_hint(hinted, 0)
    assert not can_answer(hinted, answered, 0)
    hinted.append(0)
    assert not can_hint(hinted, 0)
    assert can_answer(hinted, answered, 0)
    answered.append(0)
    assert not can_answer(hinted, answered, 0)
    assert can_hint(hinted, 1)
