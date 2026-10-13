"""Static hint / answer helpers for the exercise page (D-08, D-09). No Streamlit import.

Hint and answer come from what the exercise generator wrote for each step; no LLM call.
"""

from __future__ import annotations

import re

from utils.step_check import MISTAKES, mistake_kinds

HIGHLIGHT_COLOR = "#fff3cd"

# Copy of backend/modules/ai_chatbot_tutor/formula_guard.py (separate venvs).
BLOCKED_MSG = (
    "I can't give the formula for this step in chat. "
    "Try the 'Get a hint' button, or 'Show answer' after it."
)
_REF = re.compile(r"([A-Z]{1,3})\d+")


def _norm(s) -> str:
    s = re.sub(r"[\s$]", "", str(s or "").upper())
    if s.startswith("="):
        s = s[1:]
    return _REF.sub(r"\1#", s)


def leaks_formula(text, formula) -> bool:
    f = _norm(formula or "")
    return len(f) >= 4 and f in _norm(text)


def exercise_start_args(lesson: dict) -> tuple[str, str]:
    topic = f"L{lesson.get('number')}: {lesson.get('topic', '')}"
    extra_context = "Lesson scope (stay inside it):\n" + (lesson.get("scope_note") or "")
    return topic, extra_context


def step_formula(step: dict) -> str:
    formula = step.get("formula") or ""
    cells = step.get("cells") or []
    row = re.sub(r"^[A-Za-z]+", "", cells[0]) if cells else "2"
    return formula.replace("{row}", row)


def hint_text(step: dict, idx: int) -> str:
    hint = (step.get("hint") or "").strip()
    if not hint or leaks_formula(hint, step_formula(step)):
        hint = "Look at the highlighted cells. " + step.get("goal", "")
    return f"Hint for step {idx + 1}: {hint}"


def answer_text(step: dict, idx: int) -> str:
    cells = step.get("cells") or []
    where = f" in {cells[0]}" if cells else ""
    fill = ", then fill it down to the other highlighted cells" if len(cells) > 1 else ""
    why = (step.get("explanation") or "").strip() or step.get("goal", "")
    return (
        f"Answer for step {idx + 1}: type `{step_formula(step)}`{where}{fill}.\n\n"
        f"{why}\n\nType it into the sheet yourself."
    )


def step_highlight(step: dict) -> list[dict]:
    return [{"sheet": step.get("sheet", ""), "ranges": list(step.get("cells") or []), "color": HIGHLIGHT_COLOR}]


def can_hint(hinted, i: int) -> bool:
    return i not in hinted


def can_answer(hinted, answered, i: int) -> bool:
    return i in hinted and i not in answered


KIND_TEXT = {"wrong_function": "wrong function", "wrong_value": "wrong value",
             "wrong_range": "wrong range", "no_formula": "a typed value instead of a formula"}
KIND_MEANING = {
    "wrong_function": "another function than the one needed",
    "wrong_value": "the result was not right",
    "wrong_range": "the formula did not cover the whole range (often a range that moved when filled down; $ keeps it fixed)",
    "no_formula": "a number typed in, not a formula",
}


def _steps_word(idx) -> str:
    nums = [str(i + 1) for i in idx]
    return ("step " if len(nums) == 1 else "steps ") + ", ".join(nums)


def step_status_lines(steps, solved, answered, hinted=(), history=()) -> str:
    """One line per step for the finish summary. Answered wins over solved, same as the step list.

    Plan 12: solved after a hint is marked; done steps list their mistake kinds; open steps never do.
    """
    lines = []
    for i, step in enumerate(steps):
        if i in answered:
            status = "answer shown (not the student's own work)."
        elif i in solved:
            status = "solved by the student (after a hint)." if i in hinted else "solved by the student."
        else:
            lines.append(f"Step {i + 1} ({step.get('goal', '')}): not done yet.")
            continue
        kinds = mistake_kinds(history, i)
        if kinds:
            status += " Mistakes on the way: " + ", ".join(KIND_TEXT[k] for k in kinds)
            status += ", then fixed." if i in solved and i not in answered else "."
        lines.append(f"Step {i + 1} ({step.get('goal', '')}): {status}")
    return "\n".join(lines)


def mistakes_by_kind(steps, solved, answered, history) -> str:
    """One line per mistake kind (solved and answered steps only), or "none."."""
    done = [i for i in range(len(steps)) if i in solved or i in answered]
    lines = []
    for k in MISTAKES:
        idx = [i for i in done if k in mistake_kinds(history, i)]
        if idx:
            lines.append(f"- {KIND_TEXT[k]} ({KIND_MEANING[k]}): {_steps_word(idx)}")
    return "\n".join(lines) or "none."


def finish_instruction(steps, solved, answered, hinted=(), history=()) -> str:
    return (
        "[SYSTEM] The student has finished the exercise. Write the end-of-exercise feedback.\n"
        'For this reply only, ignore the "1-3 sentences" and "do not recap" rules: '
        "write 4-6 short, friendly sentences.\n\n"
        "Step status:\n" + step_status_lines(steps, solved, answered, hinted, history) + "\n\n"
        "Mistakes by kind (done steps only):\n" + mistakes_by_kind(steps, solved, answered, history) + "\n\n"
        "How to write it:\n"
        "- Praise only steps marked solved. Say which steps needed a hint, and for answered steps say the answer was shown.\n"
        "- Coach on patterns: name each kind of mistake once with its steps, say if it was fixed, "
        "and name one or two things to practise next.\n"
        "- For steps not done yet, say they are still open and do not give their formula or say what is wrong with them.\n"
        "- No links, no outside resources, no cell addresses.\n"
        "- Do not say the exercise is complete unless every step is solved or answered."
    )


def finish_reply_ok(text, steps, solved, answered) -> bool:
    """False for a blank or blocked reply, or one that holds the formula of any open step."""
    text = (text or "").strip()
    if not text or text == BLOCKED_MSG:
        return False
    return not any(leaks_formula(text, step_formula(s)) for i, s in enumerate(steps)
                   if i not in solved and i not in answered)


def finish_fallback(steps, solved, answered, hinted=(), history=()) -> str:
    """Plain status summary when the Finish reply cannot be shown. No LLM, no formulas."""
    groups = [
        ("Solved on your own", [i for i in range(len(steps)) if i in solved and i not in answered and i not in hinted]),
        ("Solved after a hint", [i for i in range(len(steps)) if i in solved and i not in answered and i in hinted]),
        ("Answer shown", [i for i in range(len(steps)) if i in answered]),
        ("Still open", [i for i in range(len(steps)) if i not in solved and i not in answered]),
    ]
    parts = ["Here is a short summary of your work."]
    parts += [f"{label}: {_steps_word(idx)}." for label, idx in groups if idx]
    notes = []
    for i in range(len(steps)):
        if i not in solved and i not in answered:
            continue
        fixed = " (fixed)" if i in solved and i not in answered else ""
        notes += [f"{KIND_TEXT[k]} on step {i + 1}{fixed}" for k in mistake_kinds(history, i)]
    if notes:
        parts.append("Mistakes on the way: " + "; ".join(notes) + ".")
    return " ".join(parts)
