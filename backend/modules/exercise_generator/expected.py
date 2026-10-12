"""Expected values for exercise steps (pure, no LLM).

Each step owns a list of A1 cells on one sheet plus an expected formula. At generation
time we evaluate the whole workbook once with the `formulas` library and keep the value
of every step cell. The frontend compares the student's live values against these.
"""

from __future__ import annotations

import copy
import re
from typing import Any

_A1 = re.compile(r"^([A-Z]+)([0-9]+)$")
_KEY = re.compile(r"^'?\[ex\.xlsx\](.+?)'?!([A-Z]+[0-9]+)$")


def _col_letter(index: int) -> str:
    s = ""
    n = index + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(ord("A") + rem) + s
    return s


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1


def step_cells(step: dict, sheet_plan: dict, sheet_cells: dict) -> list[str]:
    """Cells a step owns: a whole student_fills column (rows 2..last data row) or one A1 cell."""
    target = str(step.get("target") or "").strip()
    columns = sheet_plan.get("columns", [])
    if target and target in columns:
        letter = _col_letter(columns.index(target))
        max_row = 1
        for key in sheet_cells:
            m = _A1.match(key.upper())
            if m and _col_index(m.group(1)) < len(columns):
                max_row = max(max_row, int(m.group(2)))
        return [f"{letter}{r}" for r in range(2, max_row + 1)]
    if _A1.match(target.upper()):
        return [target.upper()]
    return []


def _sheet_plan(plan: dict, name: str) -> dict:
    sheets = plan.get("sheets", [])
    for sp in sheets:
        if sp.get("name") == name:
            return sp
    return sheets[0] if sheets and not name else {}


def template_for_sheet(plan: dict, sheet_name: str) -> str:
    """'D{row}=B{row}*C{row}; ...' for the column-target steps on a sheet (feeds _check_solvability).

    Skips cross-sheet formulas and formulas with text literals: the old gate cannot resolve
    other sheets, and its template format (split on ';', refs scanned by regex) cannot carry
    quoted text safely. compute_expected checks those properly.
    """
    first = (plan.get("sheets") or [{}])[0].get("name")
    columns = _sheet_plan(plan, sheet_name).get("columns", [])
    clauses = []
    for step in plan.get("steps", []):
        if (step.get("sheet") or first) != sheet_name:
            continue
        target, formula = step.get("target", ""), step.get("formula", "")
        if target not in columns or not formula or "!" in formula or '"' in formula:
            continue
        clauses.append(f"{_col_letter(columns.index(target))}{{row}}={formula.lstrip('=')}")
    return "; ".join(clauses)


def _to_python(v: Any) -> Any:
    if hasattr(v, "item"):  # numpy scalar
        v = v.item()
    return v


def compute_expected(plan: dict, sheets_data: list[dict]) -> tuple[dict, dict, list[str]]:
    """Fill step['cells'] and compute the expected value of every step cell.

    Returns (plan_with_cells, {sheet_name: {a1: value}}, errors).
    """
    import formulas  # type: ignore[import]

    plan = copy.deepcopy(plan)
    errors: list[str] = []
    data_by_name = {s.get("name"): s.get("cells", {}) for s in sheets_data}
    first = (plan.get("sheets") or [{}])[0].get("name", "")

    def key(sheet: str, a1: str) -> str:
        return f"'[ex.xlsx]{sheet.upper()}'!{a1}"

    book: dict[str, Any] = {}
    for name, cells in data_by_name.items():
        for a1, v in cells.items():
            if v is not None and v != "":
                book[key(name, a1.upper())] = v

    owned: list[tuple[int, str, str]] = []  # (step index, sheet name, a1)
    for i, step in enumerate(plan.get("steps", [])):
        sheet = step.get("sheet") or first
        step["sheet"] = sheet
        cells = step_cells(step, _sheet_plan(plan, sheet), data_by_name.get(sheet, {}))
        step["cells"] = cells
        formula = str(step.get("formula") or "")
        if not cells:
            errors.append(f"step {i + 1}: no cells for target '{step.get('target', '')}' on sheet '{sheet}'")
            continue
        if not formula.startswith("="):
            errors.append(f"step {i + 1}: formula '{formula}' does not start with '='")
            continue
        for a1 in cells:
            row = _A1.match(a1).group(2)  # type: ignore[union-attr]
            book[key(sheet, a1)] = formula.replace("{row}", row)
            owned.append((i, sheet, a1))

    expected: dict[str, dict[str, Any]] = {}
    if owned:
        try:
            sol = formulas.ExcelModel().from_dict(book).calculate()
        except Exception as e:  # pragma: no cover - library failure
            return plan, {}, errors + [f"formula evaluation failed: {e!r}"]
        values: dict[tuple[str, str], Any] = {}
        for k, v in sol.items():
            m = _KEY.match(str(k))
            if m and hasattr(v, "value"):
                values[(m.group(1).upper(), m.group(2))] = v.value[0, 0]
        bad_steps: set[int] = set()
        for i, sheet, a1 in owned:
            v = values.get((sheet.upper(), a1))
            if v is None or isinstance(v, formulas.tokens.operand.XlError) or not isinstance(
                _to_python(v), (int, float, str, bool)
            ):
                if i not in bad_steps:  # one error line per step is enough
                    bad_steps.add(i)
                    errors.append(f"step {i + 1}: {sheet}!{a1} = {v}")
                continue
            expected.setdefault(sheet, {})[a1] = _to_python(v)
    return plan, expected, errors
