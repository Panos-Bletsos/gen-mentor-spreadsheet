"""Unit tests for expected-value computation (no LLM).

Run with: .venv/bin/python -m pytest --noconftest tests/test_expected_values.py -q
"""

import json
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from modules.exercise_generator.expected import (  # noqa: E402
    check_sheet_steps,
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


def _orders_sheet():
    cells = {"A1": "Order", "B1": "Event", "C1": "Meal", "D1": "Value", "E1": "Guests",
             "G1": "Question", "H1": "Answer"}
    rows = [("Training Session", "Vegan", 620, 30), ("Client Meeting", "Standard", 285, 15),
            ("Client Meeting", "Vegan", 410, 22), ("Training Session", "Standard", 150, 8)]
    for i, (ev, meal, val, g) in enumerate(rows):
        r = i + 2
        cells.update({f"A{r}": f"O-{r}", f"B{r}": ev, f"C{r}": meal, f"D{r}": val, f"E{r}": g})
    return {"name": "Orders", "cells": cells}


def _orders_plan(formulas_, sheet="Orders"):
    return {
        "sheets": [
            {"name": "Orders", "columns": ["Order", "Event", "Meal", "Value", "Guests"],
             "prefilled": ["Order", "Event", "Meal", "Value", "Guests"], "student_fills": []},
            {"name": "Other", "columns": ["X"], "prefilled": ["X"], "student_fills": []},
        ],
        "steps": [{"goal": "g", "sheet": sheet, "target": f"H{i + 2}", "formula": f}
                  for i, f in enumerate(formulas_)],
    }


def _check(formulas_, sheets=None, sheet="Orders", on="Orders"):
    return check_sheet_steps(_orders_plan(formulas_, sheet), sheets or [_orders_sheet()], on)


def test_step_check_missing_criterion_named():
    problems = _check(['=COUNTIF(C:C,"Vegetarian")'])
    assert any('"Vegetarian"' in p and p.startswith("step 1:") for p in problems)
    assert any("Vegan" in p for p in problems)  # message shows what is in column C


def test_step_check_exact_match_not_substring():
    problems = _check(['=SUMIF(B:B,"Training",D:D)'])
    assert any('"Training"' in p for p in problems)


def test_step_check_case_insensitive_ok():
    assert _check(['=AVERAGEIF(B2:B5,"client meeting",E2:E5)']) == []


def test_step_check_comparison_criteria_and_all_zero():
    assert _check(['=COUNTIF(D2:D5,">500")']) == []
    assert _check(['=COUNTIF(D2:D5,">100000")']) == ["step 1: every expected value is 0"]


def test_step_check_ignores_if_literals_and_cell_criteria():
    sheet = _orders_sheet()
    sheet["cells"]["G2"] = "Vegan"
    assert _check(['=IF(D2>300,"High","Low")', "=COUNTIF(C2:C5,G2)"], [sheet]) == []


def test_step_check_other_sheet_errors_not_reported():
    other = {"name": "Other", "cells": {"A1": "X", "A2": 1}}
    problems = check_sheet_steps(
        {**_orders_plan([]), "steps": [{"goal": "g", "sheet": "Other", "target": "B2",
                                        "formula": '=VLOOKUP("nope",A2:A2,1,FALSE)'}]},
        [_orders_sheet(), other], "Orders")
    assert problems == []


def test_step_check_na_on_this_sheet_reported():
    problems = _check(['=VLOOKUP("O-99",A2:D5,4,FALSE)'])
    assert any("#N/A" in p for p in problems)


# B-P902b-4: the gate must pass range inputs ($F$2:$H$4) to the compiled formula.
def _catalog_sheet_and_plan(steps, codes=("P1", "P2", "P3", "P2")):
    cells = {"A1": "Order", "B1": "Code", "C1": "Qty", "D1": "Name", "E1": "Pos",
             "F1": "Code", "G1": "Name", "H1": "Price", "I1": "Rate", "I2": 2}
    for i, code in enumerate(codes):
        r = i + 2
        cells.update({f"A{r}": f"O-{r}", f"B{r}": code, f"C{r}": 10 * (i + 1)})
    for r, (code, name, price) in zip((2, 3, 4), (("P1", "Pen", 1.5), ("P2", "Pad", 3), ("P3", "Ink", 7))):
        cells.update({f"F{r}": code, f"G{r}": name, f"H{r}": price})
    plan = {
        "sheets": [{"name": "Orders", "columns": ["Order", "Code", "Qty", "Name", "Pos"],
                    "prefilled": ["Order", "Code", "Qty"], "student_fills": ["Name", "Pos"], "constants": []}],
        "steps": steps,
    }
    return {"name": "Orders", "cells": cells}, plan


def _gate(steps, **kw):
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    sheet, plan = _catalog_sheet_and_plan(steps, **kw)
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": template_for_sheet(plan, "Orders")}
    return _check_solvability(sheet_dict, sheet)


VLOOKUP_STEP = {"goal": "g", "sheet": "Orders", "target": "Name", "formula": "=VLOOKUP(B{row},$F$2:$H$4,2,FALSE)"}
MATCH_STEP = {"goal": "g", "sheet": "Orders", "target": "Pos", "formula": "=MATCH(B{row},$F$2:$F$4,0)"}


def test_solvability_gate_vlookup_dollar_range():
    ok, msg = _gate([VLOOKUP_STEP])
    assert ok, msg


def test_solvability_gate_match_dollar_range():
    ok, msg = _gate([MATCH_STEP])
    assert ok, msg


def test_solvability_gate_mixed_refs():
    ok, msg = _gate([{"goal": "g", "sheet": "Orders", "target": "Pos", "formula": "=$C{row}*I$2"}])
    assert ok, msg


def test_solvability_gate_range_missing_key_fails():
    ok, msg = _gate([VLOOKUP_STEP], codes=("P1", "P9", "P3", "P2"))
    assert not ok
    assert "#N/A" in msg


def test_compute_expected_dollar_ranges():
    steps = [{"goal": "g", "sheet": "Orders", "target": "D3", "formula": "=VLOOKUP(B3,$F$2:$H$4,2,FALSE)"},
             {"goal": "g", "sheet": "Orders", "target": "E4", "formula": "=MATCH(B4,$F$2:$F$4,0)"}]
    sheet, plan = _catalog_sheet_and_plan(steps)
    _, expected, errors = compute_expected(plan, [sheet])
    assert errors == []
    assert expected["Orders"] == {"D3": "Pad", "E4": 3}
    assert check_sheet_steps(plan, [sheet], "Orders") == []


def test_step_literals_dollar_range():
    from modules.exercise_generator.expected import _step_literals

    assert _step_literals('=COUNTIF($B$2:$B$9,"North")') == [("North", "B")]


def test_whole_line_refs():
    from modules.exercise_generator.expected import whole_line_refs

    assert whole_line_refs("=COUNTIF(E:E,F{row})") == ["E:E"]
    assert whole_line_refs("=SUMIF($C:$C,A2,B:B)") == ["$C:$C", "B:B"]
    assert whole_line_refs("=SUM(2:2)") == ["2:2"]
    for f in ("=SUM(A2:B9)", "=F{row}*2", "=MATCH(B2,$E$2:$E$9,0)", '=COUNTIF(A2:A9,"10:30")'):
        assert whole_line_refs(f) == [], f


def test_check_sheet_steps_flags_whole_column():
    sheet = _sales_sheet(rows=3)
    sheet["cells"].update({"E2": "x", "E3": "x", "E4": "y"})
    bad = {"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=COUNTIF(E:E,E{row})"}
    problems = check_sheet_steps(_sales_plan([bad]), [sheet], "Sales")
    assert problems == ["step 1: whole-column range E:E; use a bounded range such as E2:E<last data row>"]
    ok = {**bad, "formula": "=COUNTIF(E2:E4,E{row})"}
    assert check_sheet_steps(_sales_plan([ok]), [sheet], "Sales") == []


def test_solvability_gate_whole_column_is_structural():
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    plan = _sales_plan([{"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=COUNTIF(B:B,B{row})"}])
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": template_for_sheet(plan, "Sales")}
    ok, msg = _check_solvability(sheet_dict, _sales_sheet())
    assert not ok
    assert msg.startswith("Structural:") and "B:B" in msg


def test_planner_replans_once_on_whole_column(monkeypatch, tmp_path):
    from langchain_core.messages import AIMessage

    import utils.tracing as tracing
    from modules.exercise_generator.agents import exercise_planner as ep
    from modules.exercise_generator.schemas import ExercisePlan, JudgeQualityResult

    monkeypatch.setattr(tracing, "TRACES_DIR", tmp_path)
    plan = _sales_plan([{"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=COUNTIF(B:B,B{row})"}])
    plans = [ExercisePlan(exercise_type="fill_formulas", scenario="s", row_count=4, **plan)]
    plan["steps"][0]["formula"] = "=COUNTIF($B$2:$B$5,B{row})"
    plans.append(ExercisePlan(exercise_type="fill_formulas", scenario="s", row_count=4, **plan))
    contexts = []

    class FakeModel:
        def with_structured_output(self, schema, include_raw=False):
            return self if schema is ExercisePlan else _Judge()

        def invoke(self, messages):
            if not plans:  # opening message
                return AIMessage(content="Welcome.")
            contexts.append(str(messages))
            return {"raw": AIMessage(content=""), "parsed": plans.pop(0)}

    class _Judge:
        def invoke(self, messages):
            return {"raw": AIMessage(content=""), "parsed": JudgeQualityResult(passed=True, reason="ok")}

    monkeypatch.setattr(ep, "generate_with_tracing", lambda *a, **k: {"cells": dict(_sales_sheet()["cells"])})
    out = ep.start_exercise_with_llm(FakeModel(), "COUNTIF")
    assert len(contexts) == 2 and "B:B" in contexts[1]
    assert out["exercise_plan"]["steps"][0]["formula"] == "=COUNTIF($B$2:$B$5,B{row})"
    assert out["quality_summary"]["quality_passed"]


# B-P904-4: INDEX over a range gave #VALUE! in the gate; an aggregate result (SUM) crashed it.
def test_solvability_gate_index_match():
    ok, msg = _gate([{"goal": "g", "sheet": "Orders", "target": "Pos",
                      "formula": "=INDEX($G$2:$G$4,MATCH(B{row},$F$2:$F$4,0))"}])
    assert ok, msg


def test_solvability_gate_index_position():
    ok, msg = _gate([{"goal": "g", "sheet": "Orders", "target": "Pos", "formula": "=INDEX($H$2:$H$4,2)"}])
    assert ok, msg


def test_solvability_gate_sum_over_range():
    from modules.exercise_generator.agents.exercise_planner import _check_solvability

    plan = _sales_plan([{"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=SUM($B$2:$B$5)"}])
    sheet_dict = {**plan["sheets"][0], "expected_formula_template": template_for_sheet(plan, "Sales")}
    ok, msg = _check_solvability(sheet_dict, _sales_sheet())
    assert ok, msg


# B-P904-3: a step that looks up another sheet only resolves once that sheet is in the list.
def test_step_check_needs_the_lookup_sheet():
    requests = {"name": "Requests", "cells": {"A1": "Req", "B1": "Code", "C1": "Item",
                                              "A2": "R1", "B2": "P1", "A3": "R2", "B3": "P2"}}
    catalog = {"name": "Item Catalog", "cells": {"A1": "Code", "B1": "Item", "A2": "P1", "B2": "Paper",
                                                 "A3": "P2", "B3": "Pens", "A4": "P3", "B4": "Ink"}}
    plan = {
        "sheets": [
            {"name": "Requests", "columns": ["Req", "Code", "Item"], "prefilled": ["Req", "Code"],
             "student_fills": ["Item"]},
            {"name": "Item Catalog", "columns": ["Code", "Item"], "prefilled": ["Code", "Item"], "student_fills": []},
        ],
        "steps": [{"goal": "g", "sheet": "Requests", "target": "Item",
                   "formula": "=VLOOKUP(B{row},'Item Catalog'!$A$2:$B$4,2,FALSE)"}],
    }
    assert any("#N/A" in p for p in check_sheet_steps(plan, [requests], "Requests"))
    assert check_sheet_steps(plan, [requests, catalog], "Requests") == []


# Chained range (p101, ef20e1c4 L9): the formulas lib reads C2:C2:C9 as a box, Univer gives #VALUE!.
L9_CHAINED = "=SUMIFS($E$2:$E$9,$B$2:$B$9,F{row},$C$2:$C$2:$C$9,G{row},$D$2:$D$9,H{row})"


def test_malformed_refs():
    from modules.exercise_generator.expected import malformed_refs

    assert malformed_refs(L9_CHAINED) == ["chained range $C$2:$C$2:$C$9"]
    assert malformed_refs("=COUNTIF(C:C:C,G2)") == ["chained range C:C:C"]
    assert malformed_refs("=SUM(B2:B9") == ["unbalanced parentheses"]
    for f in ("=SUMIFS($E$2:$E$9,$B$2:$B$9,F{row})", '=COUNTIF(A2:A9,"1:2:3")', "=SUM(E:E)",
              "=VLOOKUP(B{row},'Item Catalog'!$A$2:$B$4,2,FALSE)", "=INDEX($G$2:$G$4,MATCH(B{row},$F$2:$F$4,0))"):
        assert malformed_refs(f) == [], f


def test_check_sheet_steps_flags_chained_range():
    bad = {"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=SUM($B$2:$B$2:$B$5)"}
    problems = check_sheet_steps(_sales_plan([bad]), [_sales_sheet()], "Sales")
    assert problems == ["step 1: chained range $B$2:$B$2:$B$5; use a single range like C2:C9, never C2:C2:C9"]
    ok = {**bad, "formula": "=SUM($B$2:$B$5)"}
    assert check_sheet_steps(_sales_plan([ok]), [_sales_sheet()], "Sales") == []


def test_planner_replans_once_on_chained_range(monkeypatch, tmp_path):
    from langchain_core.messages import AIMessage

    import utils.tracing as tracing
    from modules.exercise_generator.agents import exercise_planner as ep
    from modules.exercise_generator.schemas import ExercisePlan, JudgeQualityResult

    monkeypatch.setattr(tracing, "TRACES_DIR", tmp_path)
    plan = _sales_plan([{"goal": "g", "sheet": "Sales", "target": "Total", "formula": "=COUNTIF($B$2:$B$2:$B$5,B{row})"}])
    plans = [ExercisePlan(exercise_type="fill_formulas", scenario="s", row_count=4, **plan)]
    plan["steps"][0]["formula"] = "=COUNTIF($B$2:$B$5,B{row})"
    plans.append(ExercisePlan(exercise_type="fill_formulas", scenario="s", row_count=4, **plan))
    contexts = []

    class FakeModel:
        def with_structured_output(self, schema, include_raw=False):
            return self if schema is ExercisePlan else _Judge()

        def invoke(self, messages):
            if not plans:  # opening message
                return AIMessage(content="Welcome.")
            contexts.append(str(messages))
            return {"raw": AIMessage(content=""), "parsed": plans.pop(0)}

    class _Judge:
        def invoke(self, messages):
            return {"raw": AIMessage(content=""), "parsed": JudgeQualityResult(passed=True, reason="ok")}

    monkeypatch.setattr(ep, "generate_with_tracing", lambda *a, **k: {"cells": dict(_sales_sheet()["cells"])})
    out = ep.start_exercise_with_llm(FakeModel(), "COUNTIF")
    assert len(contexts) == 2 and "never C2:C2:C9" in contexts[1] and "$B$2:$B$2:$B$5" in contexts[1]
    assert out["exercise_plan"]["steps"][0]["formula"] == "=COUNTIF($B$2:$B$5,B{row})"
    assert out["quality_summary"]["quality_passed"]
