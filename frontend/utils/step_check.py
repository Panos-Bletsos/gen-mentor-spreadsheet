"""Pure step-checking helpers (no Streamlit import).

Compares the student's live workbook (Univer `workbook.save()` output) with the expected
values computed by the backend at generation time. A cell is right when it holds a formula
that uses a cell reference or a function call, its value matches, and it refers to every cell
of each range in the step's expected formula (D-15). Status `no_formula` = no formula, or a
formula with no cell reference and no function call. Status `wrong_range` = right value, but
the formula skips cells of an expected range (e.g. `=MIN(C2,C7)` for `=MIN(C2:C7)`). Status
`wrong_function` = right value and ranges, but the formula leaves out a function the expected
formula uses (e.g. `=COUNTA(C2:C9)` for `=COUNT(C2:C9)`); extra functions are allowed. The
current step is the first step that is neither solved nor answered (D-07).
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable

_STR = re.compile(r'"(?:[^"]|"")*"')
_SHEET = r"(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!"
_REF = re.compile(
    rf"(?<![\w.])(?:{_SHEET})?(?:\$?[A-Za-z]{{1,3}}\$?\d+\b|\$?[A-Za-z]{{1,3}}:\$?[A-Za-z]{{1,3}}\b|\$?\d+:\$?\d+\b)"
)
_FUNC = re.compile(r"\b[A-Za-z_][\w.]*\s*\(")


def formula_uses_cells(f: str) -> bool:
    """True when the formula has a cell/range reference or a function call (string literals ignored)."""
    body = _STR.sub('""', f or "")
    return bool(_REF.search(body) or _FUNC.search(body))


_RANGE = re.compile(
    r"(?<![\w.$])(?:(?P<sheet>'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?"
    r"(?:\$?(?P<c1>[A-Za-z]{1,3})\$?(?P<r1>\d+)(?::\$?(?P<c2>[A-Za-z]{1,3})\$?(?P<r2>\d+))?"
    r"|\$?(?P<k1>[A-Za-z]{1,3}):\$?(?P<k2>[A-Za-z]{1,3}))(?![\w(!])"
)
_ALL_ROWS = 1_048_576


def _col_num(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def ref_boxes(formula: str, sheet: str) -> list[tuple[str, int, int, int, int]]:
    """Every cell/range ref as (sheet, col1, row1, col2, row2); `C:C` = all rows. Strings ignored."""
    body = _STR.sub('""', formula or "")
    out = []
    for m in _RANGE.finditer(body):
        s = m["sheet"]
        s = s[1:-1].replace("''", "'") if s and s.startswith("'") else (s or sheet)
        if m["k1"]:
            c1, c2, r1, r2 = _col_num(m["k1"]), _col_num(m["k2"]), 1, _ALL_ROWS
        else:
            c1, r1 = _col_num(m["c1"]), int(m["r1"])
            c2, r2 = (_col_num(m["c2"]), int(m["r2"])) if m["c2"] else (c1, r1)
        out.append((s.casefold(), min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)))
    return out


def covers_expected_ranges(student: str, expected: str, sheet: str) -> bool:
    """True when the student's formula refers to every cell of each range in the expected formula.

    List range (one row or column): every cell. Table range (2+ rows and columns, e.g. a
    VLOOKUP table): every row, in any of its columns. Single cells and whole columns are skipped.
    """
    have = ref_boxes(student, sheet)

    def hit(s, c_lo, c_hi, r):
        return any(hs == s and hc1 <= c_hi and hc2 >= c_lo and hr1 <= r <= hr2
                   for hs, hc1, hr1, hc2, hr2 in have)

    for s, c1, r1, c2, r2 in ref_boxes(expected, sheet):
        if (c1 == c2 and r1 == r2) or r2 - r1 > 10_000:
            continue
        if c1 != c2 and r1 != r2:
            if not all(hit(s, c1, c2, r) for r in range(r1, r2 + 1)):
                return False
        elif not all(hit(s, c, c, r) for c in range(c1, c2 + 1) for r in range(r1, r2 + 1)):
            return False
    return True


def function_names(f: str) -> set[str]:
    """Upper-cased names of the functions called in the formula (string literals ignored)."""
    body = _STR.sub('""', f or "")
    return {m.group(0).rstrip("( \t").upper() for m in _FUNC.finditer(body)}


def uses_expected_functions(student: str, expected: str) -> bool:
    """Every function in the expected formula is in the student's formula (extra functions allowed)."""
    return function_names(expected) <= function_names(student)


def expected_formulas(steps: list[dict]) -> dict[str, dict[str, str]]:
    """{sheet: {a1: expected formula with {row} filled}} from plan steps."""
    out: dict[str, dict[str, str]] = {}
    for step in steps or []:
        f = str(step.get("formula") or "")
        if not f:
            continue
        for a1 in step.get("cells") or []:
            row = re.sub(r"^[A-Za-z]+", "", a1)
            out.setdefault(step.get("sheet") or "", {})[a1] = f.replace("{row}", row)
    return out


def _col_letter(index: int) -> str:
    s = ""
    n = index + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(ord("A") + rem) + s
    return s


def snapshot_cells(raw_snapshot: dict) -> dict[str, dict[str, dict]]:
    """{sheet_name: {a1: {"f", "v", "si"}}} from workbook.save() output."""
    out: dict[str, dict[str, dict]] = {}
    sheets = (raw_snapshot or {}).get("sheets") or {}
    for sheet_id, info in sheets.items():
        if not isinstance(info, dict):
            continue
        cells: dict[str, dict] = {}
        for r, row in (info.get("cellData") or {}).items():
            if not isinstance(row, dict):
                continue
            for c, cell in row.items():
                if not isinstance(cell, dict):
                    continue
                a1 = f"{_col_letter(int(c))}{int(r) + 1}"
                cells[a1] = {"f": cell.get("f"), "v": cell.get("v"), "si": cell.get("si")}
        out[info.get("name", sheet_id)] = cells
    return out


def _to_number(x):
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        try:
            return float(x.strip())
        except ValueError:
            return None
    return None


def values_match(actual: Any, expected: Any, tol: float = 1e-6) -> bool:
    if actual in (None, "") and expected in (None, ""):
        return True
    if isinstance(expected, bool):
        if isinstance(actual, str):
            return actual.strip().upper() == ("TRUE" if expected else "FALSE")
        n = _to_number(actual)
        return n is not None and n == float(expected)
    e, a = _to_number(expected), _to_number(actual)
    if e is not None and a is not None:
        return math.isclose(a, e, rel_tol=tol, abs_tol=tol)
    if actual is None or expected is None:
        return False
    return str(actual).strip().casefold() == str(expected).strip().casefold()


def check_cells(raw_snapshot: dict, expected: dict[str, dict[str, Any]],
                steps: list[dict] | None = None) -> dict[str, dict[str, str]]:
    snap = snapshot_cells(raw_snapshot)
    exp_f = expected_formulas(steps or [])
    results: dict[str, dict[str, str]] = {}
    for sheet, cells in (expected or {}).items():
        live = snap.get(sheet, {})
        sheet_res = results.setdefault(sheet, {})
        for a1, exp in cells.items():
            cell = live.get(a1, {})
            has_formula = bool(cell.get("si")) or str(cell.get("f") or "").startswith("=")
            v = cell.get("v")
            text = str(cell.get("f") or "")
            want = (exp_f.get(sheet) or exp_f.get("", {})).get(a1, "")
            if not has_formula:
                sheet_res[a1] = "empty" if v in (None, "") else "no_formula"
            elif text and not formula_uses_cells(text):
                # A `si`-only cell (no `f`) is a filled-down formula whose text could not be read: accept on value.
                sheet_res[a1] = "no_formula"
            elif not values_match(v, exp):
                sheet_res[a1] = "wrong_value"
            elif text and not covers_expected_ranges(text, want, sheet):
                sheet_res[a1] = "wrong_range"
            elif text and not uses_expected_functions(text, want):
                sheet_res[a1] = "wrong_function"
            else:
                sheet_res[a1] = "correct"
    return results


def _step_sheet(step: dict, results: dict) -> str:
    return step.get("sheet") or next(iter(results), "")


def step_correct(step: dict, results: dict) -> bool:
    cells = step.get("cells") or []
    sheet_res = (results or {}).get(_step_sheet(step, results or {}), {})
    return bool(cells) and all(sheet_res.get(a1) == "correct" for a1 in cells)


# Plan 12: per-step check results, kept in check_history and logged as step_checked.
MISTAKES = ("wrong_function", "wrong_value", "wrong_range", "no_formula")


def step_cell_results(step: dict, results: dict) -> dict:
    """{a1: status} for the step's own cells; a cell missing from results = "empty"."""
    sheet_res = (results or {}).get(_step_sheet(step, results or {}), {})
    return {a1: sheet_res.get(a1, "empty") for a1 in step.get("cells") or []}


def step_status(cells: dict) -> str:
    """"correct" if all correct; "empty" if all empty (or no cells); else the first of MISTAKES
    found among the cells; else "partly" (only correct and empty)."""
    vals = set((cells or {}).values())
    if not vals or vals == {"empty"}:
        return "empty"
    if vals == {"correct"}:
        return "correct"
    return next((m for m in MISTAKES if m in vals), "partly")


def check_changes(steps, results, history, skip=()) -> list[dict]:
    """[{"step", "status", "cells"}] for each step not in skip whose step_cell_results differ
    from the "cells" of its last entry in history (no entry = all cells empty)."""
    last = {}
    for entry in history or []:
        last[entry["step"]] = entry["cells"]
    out = []
    for i, step in enumerate(steps or []):
        if i in set(skip or ()):
            continue
        cells = step_cell_results(step, results)
        before = last.get(i, {a1: "empty" for a1 in cells})
        if cells != before:
            out.append({"step": i, "status": step_status(cells), "cells": cells})
    return out


def mistake_kinds(history, i) -> list[str]:
    """Kinds from MISTAKES seen in any cell of step i's entries, in MISTAKES order."""
    seen = {v for e in history or [] if e.get("step") == i for v in (e.get("cells") or {}).values()}
    return [m for m in MISTAKES if m in seen]


def current_step(steps: list[dict], results: dict, answered: Iterable[int] = ()) -> int:
    answered = set(answered or ())
    for i, step in enumerate(steps):
        if i not in answered and not step_correct(step, results):
            return i
    return len(steps)


def lesson_done(steps: list[dict], results: dict, answered: Iterable[int]) -> bool:
    """THE done rule (D-07): every step solved or answered."""
    return current_step(steps, results, answered) == len(steps)


def check_message(steps: list[dict], results: dict, answered: Iterable[int] = ()) -> tuple[bool, str]:
    """(all_done, text) for the "Check my work" button. Step-level only: never names cells or reasons."""
    n = len(steps)
    answered = set(answered or ())
    cur = current_step(steps, results, answered)
    if cur >= n:
        return True, "All steps done."
    done = sum(1 for i, s in enumerate(steps) if i in answered or step_correct(s, results))
    return False, f"{done} of {n} steps done. Step {cur + 1} is not right yet."


def newly_solved(prev: dict, new: dict, steps: list[dict]) -> list[int]:
    return [i for i, s in enumerate(steps) if step_correct(s, new) and not step_correct(s, prev or {})]
