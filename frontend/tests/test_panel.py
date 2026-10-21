"""Unit tests for utils/panel.py (step-selection rule, hint row, pills)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.panel import first_open, hint_row, pill_state, shown_after_check, step_result  # noqa: E402

S = "Sheet"
STEPS = [{"sheet": S, "cells": [c]} for c in ("E2", "E3", "E4", "E5")]


def _res(**cells):
    return {S: {a1: v for a1, v in cells.items()}}


def test_first_open():
    assert first_open(STEPS, [], _res(E2="correct")) == 1
    assert first_open(STEPS, [0, 1, 2, 3], {}) == 4


def test_button_check_moves_off_solved_shown_step():
    res = _res(E2="correct")
    assert shown_after_check(0, STEPS, [0], res, "button") == 1


def test_auto_check_never_moves_the_card():
    res = _res(E2="correct")
    assert shown_after_check(0, STEPS, [0], res, "auto") == 0


def test_browsing_kept_on_button_check():
    # Shown step 3 is not solved: the card stays there even though step 2 is the first open one.
    assert shown_after_check(2, STEPS, [0], _res(E2="correct"), "button") == 2


def test_out_of_range_or_none_goes_to_first_open():
    assert shown_after_check(None, STEPS, [], {}, "auto") == 0
    assert shown_after_check(7, STEPS, [0], _res(E2="correct"), "auto") == 1


def test_all_done_keeps_a_real_step():
    res = _res(E2="correct", E3="correct", E4="correct", E5="correct")
    assert shown_after_check(3, STEPS, [0, 1, 2, 3], res, "button") == 3
    assert shown_after_check(None, STEPS, [0, 1, 2, 3], res, "auto") == 3


def test_step_result():
    assert step_result(STEPS[0], {}, False) is None
    assert step_result(STEPS[0], _res(E2="wrong_value"), False) == "Not right yet"
    assert step_result(STEPS[0], _res(E2="correct"), False) == "Done"
    assert step_result(STEPS[0], {}, True) == "Done"


def test_hint_row_states():
    assert hint_row(1, 1, [], 4) == ("hint", 1)
    assert hint_row(1, 1, [1], 4) == ("used", 1)
    assert hint_row(3, 1, [], 4) == ("goto", 1)
    assert hint_row(2, 4, [0], 4) == ("none", None)


def test_pill_state():
    assert pill_state(0, 1, [0]) == "done"
    assert pill_state(1, 1, [0]) == "cur"
    assert pill_state(2, 1, [0]) == "todo"
