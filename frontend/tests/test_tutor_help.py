import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.tutor_help import (  # noqa: E402
    BLOCKED_MSG,
    can_hint,
    data_last_rows,
    exercise_start_args,
    hint_marks,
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


def test_step_highlight_shape():
    assert step_highlight(COL_STEP) == [{"sheet": "Sales", "ranges": ["D2", "D3", "D4"], "color": "#fff3cd"}]


def test_can_hint():
    hinted = []
    assert can_hint(hinted, 0)
    hinted.append(0)
    assert not can_hint(hinted, 0)
    assert can_hint(hinted, 1)


def test_blocked_msg_copy_matches_backend():
    import ast
    from pathlib import Path
    src = Path(__file__).resolve().parents[2] / "backend" / "modules" / "ai_chatbot_tutor" / "formula_guard.py"
    tree = ast.parse(src.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "BLOCKED_MSG")
    assert ast.literal_eval(node.value) == BLOCKED_MSG


# ---------- hint_marks: review-style marks for "Get a hint" ----------

SIZES = {"Sales": (1000, 20), "Summary": (1000, 20), "Appointment Log": (1000, 20)}


def _r(sheet, r1, c1, r2=None, c2=None):
    return {"sheet": sheet, "r1": r1, "c1": c1, "r2": r1 if r2 is None else r2, "c2": c1 if c2 is None else c2}


def test_hint_marks_range_input_l2_shape():
    step = {"goal": "Total", "hint": "Add the attendees.", "sheet": "Sales", "formula": "=SUM(C2:C7)", "cells": ["E2"]}
    p = hint_marks(step, 0, SIZES, "Sales")
    assert p["sheet"] == "Sales"
    assert p["caption"] == hint_text(step, 0)
    assert p["marks"] == [
        {"type": "box", "range": _r("Sales", 1, 4), "color": "amber", "label": "step 1"},
        {"type": "box", "range": _r("Sales", 1, 2, 6, 2), "color": "blue", "label": ""},
        {"type": "arrow", "from": _r("Sales", 1, 2, 6, 2), "to": _r("Sales", 1, 4), "color": "blue"},
    ]


def test_hint_marks_column_step_circles_and_nearest_arrow():
    p = hint_marks(COL_STEP, 1, SIZES, "Sales")
    assert p["marks"] == [
        {"type": "box", "range": _r("Sales", 1, 3, 3, 3), "color": "amber", "label": "step 2"},
        {"type": "circle", "range": _r("Sales", 1, 1), "color": "blue"},
        {"type": "circle", "range": _r("Sales", 1, 2), "color": "blue"},
        {"type": "arrow", "from": _r("Sales", 1, 2), "to": _r("Sales", 1, 3), "color": "blue"},
    ]


L10_STEP = {
    "goal": "Count appointments by department and status.",
    "hint": "Use the counting function with two conditions.",
    "sheet": "Summary",
    "formula": "=COUNTIFS('Appointment Log'!C:C,A{row},'Appointment Log'!E:E,B{row})",
    "cells": ["D2", "D3", "D4"],
}


def test_hint_marks_other_sheet_inputs_only_named_in_label():
    p = hint_marks(L10_STEP, 0, SIZES, "Appointment Log")
    marks = p["marks"]
    assert p["sheet"] == "Summary"
    for m in marks:
        for k in ("range", "from", "to"):
            if k in m:
                assert m[k]["sheet"] == "Summary"
    assert [m["range"] for m in marks if m["type"] == "circle"] == [_r("Summary", 1, 0), _r("Summary", 1, 1)]
    label = marks[0]["label"]
    assert "Appointment Log" in label and label.startswith("step 1") and len(label) <= 30
    assert [m["type"] for m in marks].count("arrow") == 1
    assert marks[-1]["from"] == _r("Summary", 1, 1)


def test_hint_marks_label_cut_to_label_max():
    sizes = {"Summary": (1000, 20), "A Very Long Appointment Log Name": (1000, 20)}
    step = dict(L10_STEP, formula="=COUNTIF('A Very Long Appointment Log Name'!C:C,A{row})")
    assert len(hint_marks(step, 0, sizes, "Summary")["marks"][0]["label"]) == 30


def test_hint_marks_same_sheet_whole_column_clamped_to_data_rows():
    step = {"goal": "Total", "hint": "", "sheet": "Sales", "formula": "=SUM(C:C)", "cells": ["E2"]}
    p = hint_marks(step, 0, SIZES, "Sales", {"Sales": 7})
    assert p["marks"][1] == {"type": "box", "range": _r("Sales", 1, 2, 6, 2), "color": "blue", "label": ""}


def test_hint_marks_at_most_three_inputs():
    step = {"goal": "x", "hint": "", "sheet": "Sales", "formula": "=A{row}+B{row}+C{row}+F{row}+G{row}", "cells": ["D2"]}
    marks = hint_marks(step, 0, SIZES, "Sales")["marks"]
    assert [m["type"] for m in marks] == ["box", "circle", "circle", "circle", "arrow"]


def test_hint_marks_skips_target_overlap_and_duplicates():
    step = {"goal": "x", "hint": "", "sheet": "Sales", "formula": "=B{row}+B{row}+D{row}", "cells": ["D2"]}
    marks = hint_marks(step, 0, SIZES, "Sales")["marks"]
    assert [m["type"] for m in marks] == ["box", "circle", "arrow"]


def test_hint_marks_no_cells_caption_only():
    p = hint_marks(dict(COL_STEP, cells=[]), 0, SIZES, "Sales")
    assert p["marks"] == [] and p["caption"].startswith("Hint for step 1")


def test_hint_marks_bad_input_ref_falls_back_to_target_box():
    for formula in ("=SUM('Nope'!C2:C7)", "=SUM(Z2:AZ900000)"):
        step = {"goal": "x", "hint": "", "sheet": "Sales", "formula": formula, "cells": ["E2"]}
        marks = hint_marks(step, 0, SIZES, "Sales")["marks"]
        assert marks == [{"type": "box", "range": _r("Sales", 1, 4), "color": "amber", "label": "step 1"}]


def test_hint_marks_target_only_switch(monkeypatch):
    import utils.tutor_help as th
    monkeypatch.setattr(th, "HINT_POINT_INPUTS", False)
    marks = hint_marks(COL_STEP, 0, SIZES, "Sales")["marks"]
    assert [m["type"] for m in marks] == ["box"]


def test_hint_marks_do_not_leak_the_formula():
    for step in (COL_STEP, CELL_STEP, L10_STEP):
        p = hint_marks(step, 0, SIZES, "Sales")
        assert not leaks_formula(json.dumps(p), step_formula(step))


def test_data_last_rows():
    sheets = [{"name": "Sales", "cells": {"A1": "x", "C7": 3, "B12": None}}, {"name": "Empty", "cells": {}}]
    assert data_last_rows(sheets) == {"Sales": 12, "Empty": 1}
