"""Build frontend/assets/final_test.json from scripts/final_test/items.src.json.

Run with the backend venv (it has the `formulas` library):
    backend/.venv/bin/python scripts/build_final_test.py           # build and write
    backend/.venv/bin/python scripts/build_final_test.py --check   # fail if stale or a self-check fails

For each item it fills the expected value with compute_expected() (the same code the
exercise generator uses), then runs self-checks:
  - the item's formula marks "correct" through step_check
  - every probe {input, want} gets its `want` status
  - every data sheet has 30+ data rows
  - no whole-column / whole-row refs (A:A, 2:2) and no malformed refs in the formula
  - exactly one answer cell; ids and order values unique
  - warning only: the formula uses a function that is not in the lesson's topic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "scripts" / "final_test" / "items.src.json"
OUT = ROOT / "frontend" / "assets" / "final_test.json"
CURRICULUM = ROOT / "frontend" / "assets" / "curriculum.json"
MIN_ROWS = 30


def _load(name: str, path: Path):
    # By path: the packages' __init__ files pull in Streamlit / LangChain.
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


expected_mod = _load("fx_expected", ROOT / "backend" / "modules" / "exercise_generator" / "expected.py")
step_check = _load("fx_step_check", ROOT / "frontend" / "utils" / "step_check.py")
_A1 = re.compile(r"^([A-Z]+)([0-9]+)$")


def col_letter(i: int) -> str:
    return expected_mod._col_letter(i)


def sheet_cells(sheet: dict) -> dict:
    """A1 cells from the authoring form: `columns` (header row) + `rows`, then `cells` on top."""
    cells: dict = {}
    for c, name in enumerate(sheet.get("columns") or []):
        cells[f"{col_letter(c)}1"] = name
    for r, row in enumerate(sheet.get("rows") or []):
        for c, v in enumerate(row):
            if v is not None and v != "":
                cells[f"{col_letter(c)}{r + 2}"] = v
    for a1, v in (sheet.get("cells") or {}).items():
        cells[a1.upper()] = v
    return cells


def data_rows(cells: dict) -> int:
    """Distinct rows (2+) that hold a value."""
    return len({int(m.group(2)) for a1 in cells if (m := _A1.match(a1)) and int(m.group(2)) >= 2})


def evaluate(formula: str, sheet: str, cell: str, sheets_data: list[dict]):
    """(value, errors) of `formula` placed in sheet!cell, using the formulas library."""
    plan = {"sheets": [{"name": s["name"]} for s in sheets_data],
            "steps": [{"sheet": sheet, "target": cell, "formula": formula}]}
    _, expected, errors = expected_mod.compute_expected(plan, sheets_data)
    return expected.get(sheet, {}).get(cell), errors


def fake_snapshot(sheet: str, cell: str, f: str | None, v) -> dict:
    """A minimal Univer workbook.save() shape holding one cell."""
    m = _A1.match(cell)
    r, c = int(m.group(2)) - 1, expected_mod._col_index(m.group(1))
    data = {} if f is None and v in (None, "") else {str(r): {str(c): {"f": f, "v": v}}}
    return {"sheets": {"s1": {"name": sheet, "cellData": data}}}


def mark(item: dict, user_input: str, sheets_data: list[dict]) -> str:
    """step_check status of `user_input` typed into the item's answer cell."""
    sheet, cell = item["answer_sheet"], item["answer_cells"][0]
    text = str(user_input)
    if text.startswith("="):
        v, errors = evaluate(text, sheet, cell, sheets_data)
        snap = fake_snapshot(sheet, cell, text, "#ERROR" if errors else v)
    else:
        v = text
        try:
            v = float(text) if "." in text else int(text)
        except ValueError:
            pass
        snap = fake_snapshot(sheet, cell, None, v)
    step = item["exercise_plan"]["steps"][0]
    results = step_check.check_cells(snap, item["expected_values"], [step])
    return step_check.step_status(step_check.step_cell_results(step, results))


def topic_functions(topic: str) -> set[str]:
    return {w.upper() for w in re.findall(r"[A-Za-z]+", topic or "")}


def build(src: dict, topics: dict) -> tuple[list[dict], list[str], list[str]]:
    """(built items, errors, warnings)."""
    items, errors, warnings = [], [], []
    seen_ids, seen_orders = set(), set()
    for raw in src.get("items", []):
        iid = raw.get("id", "?")
        err = lambda msg: errors.append(f"{iid}: {msg}")  # noqa: E731
        if iid in seen_ids:
            err("duplicate id")
        seen_ids.add(iid)
        if raw.get("order") in seen_orders:
            err(f"duplicate order {raw.get('order')}")
        seen_orders.add(raw.get("order"))
        if raw.get("lesson") not in topics:
            err(f"unknown lesson {raw.get('lesson')}")

        answer_cells = [str(a).upper() for a in raw.get("answer_cells") or []]
        if len(answer_cells) != 1:
            err(f"needs exactly one answer cell, has {answer_cells}")
            continue
        cell, sheet = answer_cells[0], raw.get("answer_sheet", "")
        formula = str(raw.get("formula") or "")

        sheets_data = [{"name": s["name"], "cells": sheet_cells(s)} for s in raw.get("sheets", [])]
        names = [s["name"] for s in sheets_data]
        if sheet not in names:
            err(f"answer_sheet '{sheet}' is not one of {names}")
            continue
        for s in sheets_data:
            n = data_rows(s["cells"])
            if n < MIN_ROWS:
                err(f"sheet '{s['name']}' has {n} data rows, needs {MIN_ROWS}+")
        if cell in next(s for s in sheets_data if s["name"] == sheet)["cells"]:
            err(f"answer cell {cell} already holds data")

        for ref in expected_mod.whole_line_refs(formula):
            err(f"whole-column/row range {ref} in formula")
        for p in expected_mod.malformed_refs(formula):
            err(f"formula: {p}")
        extra = step_check.function_names(formula) - topic_functions(topics.get(raw.get("lesson"), ""))
        if extra:
            warnings.append(f"{iid}: uses {sorted(extra)}, not in {raw.get('lesson')} topic "
                            f"'{topics.get(raw.get('lesson'), '')}'")

        plan = {"sheets": [{"name": n} for n in names],
                "steps": [{"sheet": sheet, "target": cell, "formula": formula}]}
        plan_with_cells, expected_values, calc_errors = expected_mod.compute_expected(plan, sheets_data)
        for e in calc_errors:
            err(e)
        step = plan_with_cells["steps"][0]
        item = {
            "id": iid,
            "lesson": raw.get("lesson"),
            "order": raw.get("order"),
            "source": raw.get("source", ""),
            "title": raw.get("title", ""),
            "story": raw.get("story", ""),
            "task": raw.get("task", ""),
            "answer_sheet": sheet,
            "answer_cells": answer_cells,
            "exercise_plan": {"steps": [{k: step[k] for k in ("sheet", "target", "formula", "cells")}]},
            "spreadsheet_data": {"sheets": sheets_data},
            "expected_values": expected_values,
            "probes": raw.get("probes", []),
        }
        if calc_errors:
            continue
        got = mark(item, formula, sheets_data)
        if got != "correct":
            err(f"expected formula {formula} marks '{got}', not 'correct'")
        for p in item["probes"]:
            got = mark(item, p.get("input", ""), sheets_data)
            if got != p.get("want"):
                err(f"probe {p.get('input')!r}: got '{got}', want '{p.get('want')}'")
        items.append(item)
    items.sort(key=lambda it: it["order"])
    return items, errors, warnings


def render(items: list[dict]) -> str:
    return json.dumps({"items": items}, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if the built asset is stale or a self-check fails")
    args = ap.parse_args()

    src = json.loads(SRC.read_text(encoding="utf-8"))
    topics = {l["id"]: l.get("topic", "") for l in json.loads(CURRICULUM.read_text(encoding="utf-8"))}
    items, errors, warnings = build(src, topics)

    for it in items:
        sheet, cell = it["answer_sheet"], it["answer_cells"][0]
        print(f"ok   {it['order']} {it['id']} ({it['lesson']}): {sheet}!{cell} {it['exercise_plan']['steps'][0]['formula']}"
              f" = {it['expected_values'].get(sheet, {}).get(cell)!r}, {len(it['probes'])} probes")
    for w in warnings:
        print(f"WARN {w}")
    for e in errors:
        print(f"FAIL {e}")
    if errors:
        print(f"{len(errors)} self-check failure(s); {OUT.relative_to(ROOT)} not written")
        return 1

    text = render(items)
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print(f"STALE {OUT.relative_to(ROOT)}: run backend/.venv/bin/python scripts/build_final_test.py")
            return 1
        print(f"{OUT.relative_to(ROOT)} is up to date ({len(items)} items)")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(items)} items)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
