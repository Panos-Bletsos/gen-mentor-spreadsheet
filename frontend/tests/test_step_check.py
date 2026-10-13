import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.step_check import (  # noqa: E402
    check_cells,
    check_changes,
    mistake_kinds,
    step_status,
    check_message,
    current_step,
    lesson_done,
    newly_solved,
    snapshot_cells,
    step_correct,
    values_match,
)


def _snap():
    return {
        "sheetOrder": ["s1", "s2"],
        "sheets": {
            "s1": {"name": "Sales", "cellData": {
                "0": {"0": {"v": "Item"}, "3": {"v": "Total"}},
                "1": {"3": {"f": "=B2*C2", "v": 5}},
                "2": {"3": {"si": "abc", "v": 6}},
                "3": {"3": {"v": 7}},
                "4": {"3": {"f": "=B5*C5", "v": 99}},
            }},
            "s2": {"name": "Other", "cellData": {"0": {"27": {"v": "x"}}}},
        },
    }


def test_snapshot_cells_maps_names_and_a1():
    cells = snapshot_cells(_snap())
    assert cells["Sales"]["D2"] == {"f": "=B2*C2", "v": 5, "si": None}
    assert cells["Sales"]["D3"]["si"] == "abc"
    assert cells["Other"]["AB1"]["v"] == "x"


def test_values_match():
    assert values_match(0.1 + 0.2, 0.3)
    assert values_match("12", 12)
    assert values_match(True, 1) and values_match("TRUE", True) and values_match(0, False)
    assert values_match("High ", "high")
    assert values_match(None, "")
    assert not values_match(5, 6)
    assert not values_match("Low", "High")


def test_check_cells_statuses():
    expected = {"Sales": {"D2": 5, "D3": 6, "D4": 7, "D5": 8, "D6": 9}}
    res = check_cells(_snap(), expected)["Sales"]
    assert res == {"D2": "correct", "D3": "correct", "D4": "no_formula",
                   "D5": "wrong_value", "D6": "empty"}


STEPS = [
    {"sheet": "Sales", "cells": ["D2", "D3"]},
    {"sheet": "", "cells": ["E2"]},
    {"sheet": "Sales", "cells": ["H2"]},
]


def _res(d2="correct", d3="correct", e2="empty", h2="empty"):
    return {"Sales": {"D2": d2, "D3": d3, "E2": e2, "H2": h2}}


def test_newly_solved():
    assert newly_solved({}, _res(), STEPS) == [0]
    assert newly_solved(_res(), _res(), STEPS) == []
    assert newly_solved(_res(), _res(d3="wrong_value"), STEPS) == []
    assert newly_solved(_res(), _res(e2="correct"), STEPS) == [1]


def test_current_step_and_lesson_done():
    none = _res(d2="empty", d3="empty")
    assert current_step(STEPS, none) == 0
    assert current_step(STEPS, _res()) == 1
    assert current_step(STEPS, none, answered=[0]) == 1
    assert current_step(STEPS, _res(d2="empty", h2="correct")) == 0
    all_done = _res(e2="correct", h2="correct")
    assert current_step(STEPS, all_done) == 3
    assert lesson_done(STEPS, all_done, [])
    assert lesson_done(STEPS, _res(e2="correct"), [2])
    assert not lesson_done(STEPS, _res(), [])


# --- D-15: a formula must use a cell reference or a function call ---

import pytest  # noqa: E402

from utils.step_check import formula_uses_cells  # noqa: E402


@pytest.mark.parametrize(
    "formula,expected",
    [
        ("=42", False),
        ("=100+9", False),
        ("=B2*C2", True),
        ("=$B$2*C2", True),
        ("=SUM(B2:B9)", True),
        ("=SUM(B:B)", True),
        ("=TODAY()", True),
        ("=Sales!B2*2", True),
        ("='My Sheet'!A1", True),
        ('="B2"', False),
        ("=1E5", False),
    ],
)
def test_formula_uses_cells(formula, expected):
    assert formula_uses_cells(formula) is expected


def _one_cell_snap(cell):
    return {"sheets": {"s1": {"name": "Sales", "cellData": {"1": {"3": cell}}}}}


def test_check_cells_hardcoded_formula_is_no_formula():
    assert check_cells(_one_cell_snap({"f": "=100+9", "v": 109}), {"Sales": {"D2": 109}})["Sales"]["D2"] == "no_formula"
    assert check_cells(_one_cell_snap({"f": "=B2*C2", "v": 5}), {"Sales": {"D2": 5}})["Sales"]["D2"] == "correct"
    assert check_cells(_one_cell_snap({"si": "x", "f": "=42", "v": 42}), {"Sales": {"D2": 42}})["Sales"]["D2"] == "no_formula"
    assert check_cells(_one_cell_snap({"si": "x", "v": 42}), {"Sales": {"D2": 42}})["Sales"]["D2"] == "correct"


def _four_steps():
    return [{"goal": f"g{i}", "sheet": "S", "cells": [c]} for i, c in enumerate(["E2", "E3", "E4", "E5"])]


def test_check_message():
    steps = _four_steps()
    one_right = {"S": {"E2": "wrong_value", "E3": "wrong_value", "E4": "wrong_value", "E5": "correct"}}
    assert check_message(steps, one_right) == (False, "1 of 4 steps done. Step 1 is not right yet.")
    first_answered = {"S": {"E2": "wrong_value", "E3": "wrong_value", "E4": "wrong_value", "E5": "wrong_value"}}
    assert check_message(steps, first_answered, [0]) == (False, "1 of 4 steps done. Step 2 is not right yet.")
    all_right = {"S": {c: "correct" for c in ["E2", "E3", "E4", "E5"]}}
    assert check_message(steps, all_right) == (True, "All steps done.")
    half = {"S": {"E2": "correct", "E3": "correct", "E4": "empty", "E5": "no_formula"}}
    assert check_message(steps, half, [2, 3]) == (True, "All steps done.")
    for res, ans in [(one_right, ()), (first_answered, [0]), (all_right, ())]:
        _, text = check_message(steps, res, ans)
        assert not any(c in text for c in ["E2", "E3", "E4", "E5"])


# --- D-15 range check: the formula must refer to every cell of each expected range ---

from utils.step_check import covers_expected_ranges, expected_formulas  # noqa: E402


@pytest.mark.parametrize(
    "student,expected,ok",
    [
        # near-misses that match the value by luck
        ("=MIN(C2,C7)", "=MIN(C2:C7)", False),
        ("=MIN(C2:C6)", "=MIN(C2:C7)", False),
        ("=MIN(C3:C7)", "=MIN(C2:C7)", False),
        ('=COUNTIF(B2:B30,">100")', '=COUNTIF(B2:B31,">100")', False),
        ("=B2+D2", "=SUM(B2:D2)", False),
        ("=VLOOKUP(A2,$F$2:$H$9,3,FALSE)", "=VLOOKUP(A2,$F$2:$H$10,3,FALSE)", False),
        ("=SUM(B2:B9)", "=SUM(Other!B2:B9)", False),
        # correct formulas, written another way
        ("=MIN(C2:C7)", "=MIN(C2:C7)", True),
        ("=min(c2:c7)", "=MIN(C2:C7)", True),
        ("=MIN(C:C)", "=MIN(C2:C7)", True),
        ("=COUNTIF(E:E,F2)", "=COUNTIF(E2:E9,F2)", True),
        ("=B2+B3+B4+B5+B6+B7+B8+B9", "=SUM(B2:B9)", True),
        ("=SUM(B2:B5)+SUM(B6:B9)", "=SUM(B2:B9)", True),
        ("=SUM(B1:B20)", "=SUM(B2:B9)", True),
        ("=INDEX($H$2:$H$10,MATCH(A2,$F$2:$F$10,0))", "=VLOOKUP(A2,$F$2:$H$10,3,FALSE)", True),
        ("=D2*0.2", "=D2*$H$1", True),
        ("=SUM('My Data'!B2:B9)", "=SUM('my data'!B2:B9)", True),
        ("=LOG10(B2)+SUM(B2:B9)", "=SUM(B2:B9)", True),
        ("=CONCAT(A2,B2,C2)", '=TEXTJOIN("",TRUE,A2:C2)', True),
        ('=SUM(B2:B5)&"B6:B9"', "=SUM(B2:B9)", False),
        ("=SUM(B2:B9)", "", True),
    ],
)
def test_covers_expected_ranges(student, expected, ok):
    assert covers_expected_ranges(student, expected, "Sales") is ok


MIN_STEP = [{"sheet": "Sales", "cells": ["D2"], "formula": "=MIN(C2:C7)"}]


def test_check_cells_near_miss_range():
    exp = {"Sales": {"D2": 1}}
    assert check_cells(_one_cell_snap({"f": "=MIN(C2,C7)", "v": 1}), exp, MIN_STEP)["Sales"]["D2"] == "wrong_range"
    assert check_cells(_one_cell_snap({"f": "=MIN(C2:C7)", "v": 1}), exp, MIN_STEP)["Sales"]["D2"] == "correct"
    # steps=None keeps the old value-only behaviour
    assert check_cells(_one_cell_snap({"f": "=MIN(C2,C7)", "v": 1}), exp)["Sales"]["D2"] == "correct"
    assert check_cells(_one_cell_snap({"f": "=MIN(C2,C7)", "v": 1}), exp, None)["Sales"]["D2"] == "correct"


def test_check_cells_near_miss_unqualified_step_sheet():
    steps = [{"sheet": "", "cells": ["D2"], "formula": "=MIN(C2:C7)"}]
    exp = {"Sales": {"D2": 1}}
    assert check_cells(_one_cell_snap({"f": "=MIN(C2,C7)", "v": 1}), exp, steps)["Sales"]["D2"] == "wrong_range"


def test_check_cells_si_only_keeps_value_check():
    assert check_cells(_one_cell_snap({"si": "x", "v": 1}), {"Sales": {"D2": 1}}, MIN_STEP)["Sales"]["D2"] == "correct"


def test_expected_formulas_fills_row():
    steps = [{"sheet": "Sales", "cells": ["D2", "D3"], "formula": "=SUM(B{row}:C{row})"}]
    assert expected_formulas(steps) == {"Sales": {"D2": "=SUM(B2:C2)", "D3": "=SUM(B3:C3)"}}


# --- D-15 function check: the formula must use every function of the expected formula ---

from utils.step_check import uses_expected_functions  # noqa: E402


@pytest.mark.parametrize(
    "student,expected,ok",
    [
        ("=COUNTA(C2:C9)", "=COUNT(C2:C9)", False),
        ("=count(c2:c9)", "=COUNT(C2:C9)", True),
        ("=ROUND(COUNT(C2:C9),0)", "=COUNT(C2:C9)", True),
        ('=COUNTA(C2:C9)&"COUNT("', "=COUNT(C2:C9)", False),
        ("=COUNTA(C2:C9)", "", True),
        ("=INDEX($H$2:$H$10,MATCH(A2,$F$2:$F$10,0))", "=VLOOKUP(A2,$F$2:$H$10,3,FALSE)", False),
    ],
)
def test_uses_expected_functions(student, expected, ok):
    assert uses_expected_functions(student, expected) is ok


COUNT_STEP = [{"sheet": "Sales", "cells": ["D2"], "formula": "=COUNT(C2:C9)"}]


def test_check_cells_wrong_function():
    exp = {"Sales": {"D2": 8}}
    wrong = check_cells(_one_cell_snap({"f": "=COUNTA(C2:C9)", "v": 8}), exp, COUNT_STEP)
    right = check_cells(_one_cell_snap({"f": "=COUNT(C2:C9)", "v": 8}), exp, COUNT_STEP)
    assert wrong["Sales"]["D2"] == "wrong_function"
    assert right["Sales"]["D2"] == "correct"
    assert not step_correct(COUNT_STEP[0], wrong)
    assert step_correct(COUNT_STEP[0], right)
    assert check_message(COUNT_STEP, wrong) == (False, "0 of 1 steps done. Step 1 is not right yet.")
    si_only = check_cells(_one_cell_snap({"si": "x", "v": 8}), exp, COUNT_STEP)
    assert si_only["Sales"]["D2"] == "correct"


def test_step_status_from_cells():
    assert step_status({"D2": "correct", "D3": "correct"}) == "correct"
    assert step_status({"D2": "empty", "D3": "empty"}) == "empty"
    assert step_status({"D2": "correct", "D3": "wrong_range"}) == "wrong_range"
    assert step_status({"D2": "correct", "D3": "empty"}) == "partly"
    assert step_status({}) == "empty"


def test_check_changes_only_on_change():
    res = _res(d2="wrong_value", d3="correct")
    first = check_changes(STEPS, res, [])
    assert first == [{"step": 0, "status": "wrong_value", "cells": {"D2": "wrong_value", "D3": "correct"}}]
    history = list(first)
    assert check_changes(STEPS, res, history) == []
    assert check_changes(STEPS, _res(), history, skip={0}) == []
    assert check_changes(STEPS, _res(d2="empty", d3="empty"), []) == []      # untouched step: nothing
    changed = check_changes(STEPS, _res(), history)
    assert changed == [{"step": 0, "status": "correct", "cells": {"D2": "correct", "D3": "correct"}}]
    history += changed
    history.append({"step": 1, "status": "no_formula", "cells": {"E2": "no_formula"}})
    assert mistake_kinds(history, 0) == ["wrong_value"]
    assert mistake_kinds(history, 1) == ["no_formula"]
    assert mistake_kinds(history, 2) == []
