import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.tutor_help import (  # noqa: E402
    BLOCKED_MSG,
    answer_text,
    finish_fallback,
    finish_reply_ok,
    can_answer,
    can_hint,
    exercise_start_args,
    finish_instruction,
    hint_text,
    leaks_formula,
    step_formula,
    step_highlight,
    step_status_lines,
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


THREE_STEPS = [
    {"goal": "First two letters", "formula": "=LEFT(A{row},2)", "cells": ["B2", "B3"]},
    {"goal": "Last two letters", "formula": "=RIGHT(A{row},2)", "cells": ["C2", "C3"]},
    {"goal": "Middle part", "formula": "=MID(A{row},5,4)", "cells": ["D2", "D3"]},
]


def test_step_status_lines_mixed():
    lines = step_status_lines(THREE_STEPS, [0, 2], [1]).split("\n")
    assert lines[0] == "Step 1 (First two letters): solved by the student."
    assert lines[1] == "Step 2 (Last two letters): answer shown (not the student's own work)."
    assert lines[2] == "Step 3 (Middle part): solved by the student."
    assert "correct" not in lines[1]


def test_step_status_lines_answered_wins_over_solved():
    assert "answer shown" in step_status_lines(THREE_STEPS, [1], [1]).split("\n")[1]


def test_step_status_lines_empty():
    lines = step_status_lines(THREE_STEPS, [], []).split("\n")
    assert len(lines) == 3
    assert all(line.endswith("not done yet.") for line in lines)


def test_finish_instruction_mid_exercise():
    msg = finish_instruction(THREE_STEPS, [0], [])
    assert msg.startswith("[SYSTEM] The student has finished the exercise.")
    assert "Step 2 (Last two letters): not done yet." in msg
    assert "Praise only steps marked solved." in msg
    assert "do not give their formula" in msg
    for s in THREE_STEPS:
        assert not leaks_formula(msg, step_formula(s))


def _h(step, status):
    return {"step": step, "status": status, "cells": {"X1": status}, "trigger": "button"}


def test_step_status_lines_marks_after_hint():
    lines = step_status_lines(THREE_STEPS, [0, 1], [], hinted=[1]).split("\n")
    assert lines[1].endswith("solved by the student (after a hint).")
    assert "(after a hint)" not in lines[0]


def test_finish_instruction_fixed_range_mistake():
    history = [_h(1, "wrong_range"), _h(1, "correct")]
    msg = finish_instruction(THREE_STEPS, [0, 1], [], hinted=[1], history=history)
    assert ("Step 2 (Last two letters): solved by the student (after a hint). "
            "Mistakes on the way: wrong range, then fixed.") in msg
    line = next(l for l in msg.split("\n") if l.startswith("- wrong range ("))
    assert line.endswith(": step 2")


def test_finish_instruction_open_step_hides_formula_and_mistakes():
    history = [_h(2, "wrong_function")]
    msg = finish_instruction(THREE_STEPS, [0], [1], hinted=[1, 2], history=history)
    for s in THREE_STEPS:
        assert not leaks_formula(msg, step_formula(s))
    assert "wrong function" not in msg
    step3 = next(l for l in msg.split("\n") if l.startswith("Step 3"))
    assert step3.endswith("not done yet.")


def test_finish_instruction_overrides_reply_rules():
    msg = finish_instruction(THREE_STEPS, [0], [])
    assert "For this reply only" in msg and "4-6" in msg and "No links" in msg


def test_finish_reply_ok():
    assert not finish_reply_ok(BLOCKED_MSG, THREE_STEPS, [0], [1])
    assert not finish_reply_ok("   ", THREE_STEPS, [0], [1])
    assert not finish_reply_ok("For step 3 use =MID(A2,5,4).", THREE_STEPS, [0], [1])
    assert finish_reply_ok("Step 2 was =RIGHT(A2,2), shown to you.", THREE_STEPS, [0], [1])
    assert finish_reply_ok("Well done on step 1!", THREE_STEPS, [0], [1])


def test_finish_fallback_summary():
    four = THREE_STEPS + [{"goal": "Upper", "formula": "=UPPER(A{row})", "cells": ["E2"]}]
    history = [_h(1, "wrong_range"), _h(1, "correct"), _h(3, "wrong_function")]
    text = finish_fallback(four, [0, 1], [2], hinted=[1, 2], history=history)
    assert text == ("Here is a short summary of your work. Solved on your own: step 1. "
                    "Solved after a hint: step 2. Answer shown: step 3. Still open: step 4. "
                    "Mistakes on the way: wrong range on step 2 (fixed).")
    for s in four:
        assert not leaks_formula(text, step_formula(s))
    plain = finish_fallback(THREE_STEPS, [0], [], history=[_h(1, "wrong_value")])
    assert "Mistakes" not in plain and "wrong" not in plain
    assert plain == "Here is a short summary of your work. Solved on your own: step 1. Still open: steps 2, 3."


def test_blocked_msg_copy_matches_backend():
    import ast
    from pathlib import Path
    src = Path(__file__).resolve().parents[2] / "backend" / "modules" / "ai_chatbot_tutor" / "formula_guard.py"
    tree = ast.parse(src.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "BLOCKED_MSG")
    assert ast.literal_eval(node.value) == BLOCKED_MSG
