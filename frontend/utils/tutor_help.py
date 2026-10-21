"""Static hint helpers for the exercise page (D-09). No Streamlit import.

The hint comes from what the exercise generator wrote for each step; no LLM call.
"""

from __future__ import annotations

import re

from utils.review_script import LABEL_MAX, _a1_rc, _real_sheet, _resolve, canon_formula, cells_range, step_sheet
from utils.step_check import _ALL_ROWS, ref_boxes

HIGHLIGHT_COLOR = "#fff3cd"

# Copy of backend/modules/ai_chatbot_tutor/formula_guard.py (separate venvs).
BLOCKED_MSG = (
    "I can't give the formula for this step in chat. "
    "Try the 'Get a hint' button, or 'Show answer' to see the tutor solve every step."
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
    formula = canon_formula(step.get("formula") or "")  # a chained range (C2:C2:C9) as one range
    cells = step.get("cells") or []
    row = re.sub(r"^[A-Za-z]+", "", cells[0]) if cells else "2"
    return formula.replace("{row}", row)


def hint_text(step: dict, idx: int) -> str:
    hint = (step.get("hint") or "").strip()
    if not hint or leaks_formula(hint, step_formula(step)):
        hint = "Look at the highlighted cells. " + step.get("goal", "")
    return f"Hint for step {idx + 1}: {hint}"


def step_highlight(step: dict) -> list[dict]:
    return [{"sheet": step.get("sheet", ""), "ranges": list(step.get("cells") or []), "color": HIGHLIGHT_COLOR}]


def can_hint(hinted, i: int) -> bool:
    return i not in hinted


# Visual hint: False = only the box over the step's cells, True = also point at the formula's inputs.
HINT_POINT_INPUTS = True
MAX_INPUTS = 3


def data_last_rows(sheets: list[dict]) -> dict[str, int]:
    """Per sheet name, the last row (1-based) holding a cell in the generated data."""
    out = {}
    for s in sheets or []:
        rows = [_a1_rc(a1)[0] + 1 for a1 in (s.get("cells") or {}) if re.match(r"^[A-Za-z]{1,3}\d+$", a1)]
        out[s.get("name", "")] = max(rows, default=1)
    return out


def _overlaps(a: dict, b: dict) -> bool:
    return a["r1"] <= b["r2"] and b["r1"] <= a["r2"] and a["c1"] <= b["c2"] and b["c1"] <= a["c2"]


def _gap(a: dict, b: dict) -> int:
    """Cells between two ranges (0 when they touch), to pick the input nearest the target."""
    dr = max(a["r1"] - b["r2"], b["r1"] - a["r2"], 0)
    dc = max(a["c1"] - b["c2"], b["c1"] - a["c2"], 0)
    return dr + dc


def _inputs(step: dict, sheet: str, sheet_sizes: dict, last_rows: dict) -> tuple[list[dict], list[str]]:
    """The formula's refs on the step's sheet (as 0-based ranges) and the other sheets it reads.
    Raises ValueError for a ref on an unknown sheet or outside the sheet."""
    same, others = [], []
    for s, c1, r1, c2, r2 in ref_boxes(step_formula(step), sheet):
        real = _real_sheet(s, sheet_sizes)
        if real is None:
            raise ValueError(f"unknown sheet {s!r}")
        if real != sheet:
            if real not in others:
                others.append(real)
            continue
        if r2 >= _ALL_ROWS:   # whole column: only the data rows (row 2 to the last)
            r1, r2 = 2, max(2, (last_rows or {}).get(sheet, 2))
        rows, cols = sheet_sizes[sheet]
        if c2 > cols or r2 > rows:
            raise ValueError(f"ref outside sheet {sheet}")
        same.append({"sheet": sheet, "r1": r1 - 1, "c1": c1 - 1, "r2": r2 - 1, "c2": c2 - 1})
    return same, others


def hint_marks(step: dict, idx: int, sheet_sizes: dict, first_sheet: str, last_rows: dict | None = None) -> dict:
    """Marks for showHintMarks() in univer.js, in the shapes the review player draws.
    Amber box over the step's cells, blue marks on up to 3 inputs on the same sheet, one blue arrow
    from the nearest input to the first step cell. No formula text in any label."""
    caption = hint_text(step, idx)
    sheet = _real_sheet(step_sheet(step, first_sheet), sheet_sizes) or step_sheet(step, first_sheet)
    cells = list(step.get("cells") or [])
    if not cells:
        return {"sheet": sheet, "caption": caption, "marks": []}
    try:
        target = _resolve(cells_range(cells), sheet, sheet_sizes)
        first = _resolve(cells[0], sheet, sheet_sizes)
    except (ValueError, AttributeError):
        return {"sheet": sheet, "caption": caption, "marks": []}
    box = {"type": "box", "range": target, "color": "amber", "label": f"step {idx + 1}"}
    if not HINT_POINT_INPUTS:
        return {"sheet": sheet, "caption": caption, "marks": [box]}
    try:
        refs, others = _inputs(step, sheet, sheet_sizes, last_rows)
    except ValueError:
        return {"sheet": sheet, "caption": caption, "marks": [box]}
    picked = []
    for g in refs:
        if not _overlaps(g, target) and g not in picked and len(picked) < MAX_INPUTS:
            picked.append(g)
    if others:
        box["label"] = (box["label"] + " · uses " + ", ".join(others))[:LABEL_MAX]
    marks = [box]
    for g in picked:
        single = g["r1"] == g["r2"] and g["c1"] == g["c2"]
        marks.append({"type": "circle", "range": g, "color": "blue"} if single
                     else {"type": "box", "range": g, "color": "blue", "label": ""})
    if picked:
        near = min(picked, key=lambda g: _gap(g, first))
        marks.append({"type": "arrow", "from": near, "to": first, "color": "blue"})
    return {"sheet": sheet, "caption": caption, "marks": marks}
