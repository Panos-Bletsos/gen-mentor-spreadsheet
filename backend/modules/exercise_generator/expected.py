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
_WHOLE_LINE = re.compile(r"(?<![A-Z0-9$])(\$?[A-Z]{1,3}:\$?[A-Z]{1,3}|\$?[0-9]+:\$?[0-9]+)(?![A-Z0-9$])")


def whole_line_refs(formula: str) -> list[str]:
    """Whole-column or whole-row ranges (E:E, $C:$C, 2:2) in a formula; quoted text is ignored."""
    return _WHOLE_LINE.findall(re.sub(r'"[^"]*"', '""', str(formula or "")).upper())


_CHAIN = re.compile(
    r"(?<![A-Z0-9$_.])(\$?[A-Z]{1,3}\$?[0-9]+(?::\$?[A-Z]{1,3}\$?[0-9]+){2,}|\$?[A-Z]{1,3}(?::\$?[A-Z]{1,3}){2,})(?![A-Z0-9_(])"
)


def malformed_refs(formula: str) -> list[str]:
    """Shape problems the formulas lib accepts but Univer does not: chained ranges (C2:C2:C9, which
    Univer shows as #VALUE!) and unbalanced parentheses. Quoted text and sheet names are ignored."""
    body = re.sub(r"'(?:[^']|'')*'", "''", re.sub(r'"(?:[^"]|"")*"', '""', str(formula or ""))).upper()
    problems = [f"chained range {r}" for r in _CHAIN.findall(body)]
    depth = 0
    for ch in body:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            break
    if depth != 0:
        problems.append("unbalanced parentheses")
    return problems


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


_CRITERIA_CALL = re.compile(
    r"\b(COUNTIFS?|SUMIFS?|AVERAGEIFS?|MAXIFS|MINIFS|VLOOKUP|XLOOKUP|MATCH)\s*\(([^)]*)\)", re.IGNORECASE
)
_STEP_PREFIX = re.compile(r"^step (\d+):")


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def _step_literals(formula: str) -> list[tuple[str, str | None]]:
    """(criterion, column of the range before it) for quoted criteria inside
    COUNTIF/SUMIF/.../VLOOKUP/MATCH calls that must match a data value."""
    out = []
    for m in _CRITERIA_CALL.finditer(formula):
        args = m.group(2)
        for q in re.finditer(r'"([^"]*)"', args):
            s = q.group(1).strip()
            if not s or s[0] in "<>=" or "*" in s or "?" in s or _is_number(s):
                continue
            cols = re.findall(r"\$?([A-Z]+)\$?\d*:", args[: q.start()].upper())
            out.append((s, cols[-1] if cols else None))
    return out


def check_sheet_steps(plan: dict, sheets_data: list[dict], sheet_name: str) -> list[str]:
    """Problems with the steps on one sheet: formula errors, quoted criteria that are not
    in the data, and criteria steps whose every expected value is 0."""
    plan_with_cells, expected, errors = compute_expected(plan, sheets_data)
    steps = plan_with_cells.get("steps", [])
    first = (plan.get("sheets") or [{}])[0].get("name", "")
    on_sheet = {i for i, s in enumerate(steps) if (s.get("sheet") or first) == sheet_name}

    problems = []
    for e in errors:
        m = _STEP_PREFIX.match(e)
        if m and int(m.group(1)) - 1 in on_sheet:
            problems.append(e)

    # Data values (rows 2+) of every sheet, with their column letter for the message.
    seen: dict[str, str] = {}
    by_col: dict[tuple[str, str], list[str]] = {}
    for s in sheets_data:
        for a1, v in s.get("cells", {}).items():
            m = _A1.match(a1.upper())
            if not m or int(m.group(2)) < 2 or v is None or v == "":
                continue
            text = str(v).strip()
            seen.setdefault(text.lower(), m.group(1))
            vals = by_col.setdefault((s.get("name", ""), m.group(1)), [])
            if text not in vals:
                vals.append(text)

    for i in sorted(on_sheet):
        formula = str(steps[i].get("formula") or "")
        for ref in whole_line_refs(formula):
            col = ref.split(":")[0].lstrip("$")
            if col.isalpha():
                problems.append(f"step {i + 1}: whole-column range {ref}; use a bounded range such as {col}2:{col}<last data row>")
            else:
                problems.append(f"step {i + 1}: whole-row range {ref}; use a bounded range such as A{col}:<last column>{col}")
        for p in malformed_refs(formula):
            if p.startswith("chained"):
                problems.append(f"step {i + 1}: {p}; use a single range like C2:C9, never C2:C2:C9")
            else:
                problems.append(f"step {i + 1}: {p}")
        for lit, col in _step_literals(formula):
            if lit.lower() in seen:
                continue
            sample = next((v for (sh, c), v in by_col.items() if c == col and sh == sheet_name), None) if col else None
            hint = f" (seen in column {col}: {', '.join(sample[:5])}, ...)" if sample else ""
            problems.append(f'step {i + 1}: criterion "{lit}" is not in the data{hint}')
        if _CRITERIA_CALL.search(formula):
            vals = [expected.get(steps[i].get("sheet") or first, {}).get(a1) for a1 in steps[i].get("cells", [])]
            if vals and all(v in (0, "", False) for v in vals):
                problems.append(f"step {i + 1}: every expected value is 0")
    return problems
