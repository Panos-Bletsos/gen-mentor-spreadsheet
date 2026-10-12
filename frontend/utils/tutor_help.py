"""Static hint / answer helpers for the exercise page (D-08, D-09). No Streamlit import.

Hint and answer come from what the exercise generator wrote for each step; no LLM call.
"""

from __future__ import annotations

import re

HIGHLIGHT_COLOR = "#fff3cd"

# Copy of backend/modules/ai_chatbot_tutor/formula_guard.py (separate venvs).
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
