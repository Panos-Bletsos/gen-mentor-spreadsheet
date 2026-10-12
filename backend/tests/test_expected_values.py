"""Unit tests for expected-value computation (no LLM).

Run with: .venv/bin/python -m pytest --noconftest tests/test_expected_values.py -q
"""

import json
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from modules.exercise_generator.expected import (  # noqa: E402
    compute_expected,
    step_cells,
    template_for_sheet,
)


def _sales_sheet(rows=4):
    cells = {"A1": "Item", "B1": "Units", "C1": "Price", "D1": "Total", "E1": "Band"}
    for i in range(rows):
        r = i + 2
        cells[f"A{r}"] = f"Item{i}"
        cells[f"B{r}"] = i + 1
        cells[f"C{r}"] = 2.5
    return {"name": "Sales", "cells": cells}


def _sales_plan(steps):
    return {
        "sheets": [{
            "name": "Sales",
            "columns": ["Item", "Units", "Price", "Total", "Band"],
            "prefilled": ["Item", "Units", "Price"],
            "student_fills": ["Total", "Band"],
            "constants": [],
        }],
        "steps": steps,
    }


def test_column_target_values_and_cells():
    plan = _sales_plan([{"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=B{row}*C{row}"}])
    out_plan, expected, errors = compute_expected(plan, [_sales_sheet()])
    assert errors == []
    assert out_plan["steps"][0]["cells"] == ["D2", "D3", "D4", "D5"]
    assert expected["Sales"] == {"D2": 2.5, "D3": 5.0, "D4": 7.5, "D5": 10.0}


def test_chained_if_text_and_single_cell_total():
    plan = _sales_plan([
        {"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=B{row}*C{row}"},
        {"goal": "g", "sheet": "Sales", "target": "Band", "formula": '=IF(D{row}>5,"High","Low")'},
        {"goal": "g", "sheet": "Sales", "target": "H2", "formula": "=SUM(D2:D5)"},
    ])
    out_plan, expected, errors = compute_expected(plan, [_sales_sheet()])
    assert errors == []
    assert expected["Sales"]["E2"] == "Low"
    assert expected["Sales"]["E5"] == "High"
    assert out_plan["steps"][2]["cells"] == ["H2"]
    assert expected["Sales"]["H2"] == 25.0


def test_cross_sheet_vlookup_with_space_in_name():
    prices = {"name": "Price List", "cells": {"A1": "Item", "B1": "Price", "A2": "Item0", "B2": 3, "A3": "Item1", "B3": 4}}
    orders = {"name": "Orders", "cells": {"A1": "Item", "B1": "Price", "A2": "Item0", "A3": "Item1"}}
    plan = {
        "sheets": [
            {"name": "Price List", "columns": ["Item", "Price"], "prefilled": ["Item", "Price"], "student_fills": []},
            {"name": "Orders", "columns": ["Item", "Price"], "prefilled": ["Item"], "student_fills": ["Price"]},
        ],
        "steps": [{"goal": "g", "sheet": "Orders", "target": "Price",
                   "formula": "=VLOOKUP(A{row},'Price List'!$A$2:$B$3,2,FALSE)"}],
    }
    _, expected, errors = compute_expected(plan, [prices, orders])
    assert errors == []
    assert expected["Orders"] == {"B2": 3, "B3": 4}


def test_na_and_unknown_target_are_errors():
    plan = _sales_plan([
        {"goal": "g", "sheet": "Sales", "target": "Total", "formula": '=VLOOKUP("nope",A2:B5,2,FALSE)'},
        {"goal": "g", "sheet": "Sales", "target": "NoSuchColumn", "formula": "=1"},
    ])
    _, _, errors = compute_expected(plan, [_sales_sheet()])
    assert len(errors) == 2
    assert any("#N/A" in e for e in errors)
    assert any("NoSuchColumn" in e for e in errors)


def test_step_cells_first_sheet_default_and_a1():
    sheet = _sales_sheet(3)
    sp = _sales_plan([])["sheets"][0]
    assert step_cells({"target": "Band"}, sp, sheet["cells"]) == ["E2", "E3", "E4"]
    assert step_cells({"target": "h7"}, sp, sheet["cells"]) == ["H7"]
    assert step_cells({"target": ""}, sp, sheet["cells"]) == []


def test_template_for_sheet_passes_solvability_gate():
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    plan = _sales_plan([
        {"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=B{row}*C{row}"},
        {"goal": "g", "sheet": "Sales", "target": "H2", "formula": "=SUM(D2:D5)"},
    ])
    tpl = template_for_sheet(plan, "Sales")
    assert tpl == "D{row}=B{row}*C{row}"
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": tpl}
    ok, msg = _check_solvability(sheet_dict, _sales_sheet())
    assert ok, msg


def test_result_is_json_serialisable():
    plan = _sales_plan([
        {"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=B{row}*C{row}"},
        {"goal": "g", "sheet": "Sales", "target": "H2", "formula": "=SUM(D2:D5)"},
        {"goal": "g", "sheet": "Sales", "target": "H3", "formula": "=B2>1"},
    ])
    out_plan, expected, errors = compute_expected(plan, [_sales_sheet()])
    assert errors == []
    assert expected["Sales"]["H3"] is False
    json.dumps({"plan": out_plan, "expected": expected})


def _ticket_sheet_and_plan(steps):
    cells = {"A1": "Ticket Code", "B1": "City", "C1": "Dept"}
    for r, code in zip((2, 3, 4), ("BOS-IT-1045-P2", "NYC-HR-2201-P1", "LAX-OP-3307-P3")):
        cells[f"A{r}"] = code
    plan = {
        "sheets": [{
            "name": "Tickets",
            "columns": ["Ticket Code", "City", "Dept"],
            "prefilled": ["Ticket Code"],
            "student_fills": ["City", "Dept"],
            "constants": [],
        }],
        "steps": steps,
    }
    return {"name": "Tickets", "cells": cells}, plan


def test_solvability_gate_accepts_text_results():
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    sheet, plan = _ticket_sheet_and_plan([
        {"goal": "g", "sheet": "Tickets", "target": "City", "formula": "=LEFT(A{row},3)"},
        {"goal": "g", "sheet": "Tickets", "target": "Dept", "formula": "=MID(A{row},5,2)"},
    ])
    tpl = template_for_sheet(plan, "Tickets")
    assert tpl == "B{row}=LEFT(A{row},3); C{row}=MID(A{row},5,2)"
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": tpl}
    ok, msg = _check_solvability(sheet_dict, sheet)
    assert ok, msg


def test_solvability_gate_rejects_formula_errors():
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    sheet, plan = _ticket_sheet_and_plan([
        {"goal": "g", "sheet": "Tickets", "target": "City", "formula": "=A{row}*2"},
    ])
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": template_for_sheet(plan, "Tickets")}
    ok, msg = _check_solvability(sheet_dict, sheet)
    assert not ok
    assert "#VALUE!" in msg
