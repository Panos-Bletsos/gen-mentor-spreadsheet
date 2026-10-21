"""Whole exercise chain with stub LLMs (no network). B-P904-3 sheet order, B-P904-5 opening fallback.

Run with: .venv/bin/python -m pytest --noconftest tests/test_exercise_chain_offline.py -q
"""

import os
import sys

import pytest
from langchain_core.messages import AIMessage

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

import utils.tracing as tracing  # noqa: E402
from modules.exercise_generator.agents import exercise_planner as ep  # noqa: E402
from modules.exercise_generator.schemas import ExercisePlan, JudgeQualityResult  # noqa: E402

# Requests (student) is listed before the Item Catalog it looks up.
PLAN = ExercisePlan(
    exercise_type="fill_formulas", scenario="Office supply requests.", row_count=2,
    sheets=[
        {"name": "Requests", "columns": ["Req", "Code", "Item"], "prefilled": ["Req", "Code"],
         "student_fills": ["Item"], "constants": []},
        {"name": "Item Catalog", "columns": ["Code", "Item"], "prefilled": ["Code", "Item"],
         "student_fills": [], "constants": []},
    ],
    steps=[{"goal": "Look up the item", "sheet": "Requests", "target": "Item",
            "formula": "=VLOOKUP(B{row},'Item Catalog'!$A$2:$B$4,2,FALSE)"}],
)
CELLS = {
    "Requests": {"A1": "Req", "B1": "Code", "C1": "Item", "A2": "R1", "B2": "P1", "A3": "R2", "B3": "P2"},
    "Item Catalog": {"A1": "Code", "B1": "Item", "A2": "P1", "B2": "Paper", "A3": "P2", "B3": "Pens",
                     "A4": "P3", "B4": "Ink"},
}


# L9: Tickets (reference, listed first) is read by a quoted SUMIFS criterion on Summary (B-P907-2).
PLAN_L9 = ExercisePlan(
    exercise_type="fill_formulas", scenario="Help desk tickets.", row_count=2,
    sheets=[
        {"name": "Tickets", "columns": ["Dept", "Status", "Hours"], "prefilled": ["Dept", "Status", "Hours"],
         "student_fills": [], "constants": []},
        {"name": "Summary", "columns": ["Dept", "Resolved Hours"], "prefilled": ["Dept"],
         "student_fills": ["Resolved Hours"], "constants": []},
    ],
    steps=[{"goal": "Sum resolved hours", "sheet": "Summary", "target": "Resolved Hours",
            "formula": '=SUMIFS(Tickets!$C$2:$C$4,Tickets!$A$2:$A$4,A{row},Tickets!$B$2:$B$4,"Resolved")'}],
)
SUMMARY_CELLS = {"A1": "Dept", "B1": "Resolved Hours", "A2": "IT", "A3": "HR"}


def _tickets(status):
    return {"A1": "Dept", "B1": "Status", "C1": "Hours", "A2": "IT", "B2": status, "C2": 5,
            "A3": "HR", "B3": "Open", "C3": 3, "A4": "IT", "B4": "Open", "C4": 2}


class FakeModel:
    def __init__(self, opening, plan=PLAN):
        self.opening, self.plan, self.planned = opening, plan, False

    def with_structured_output(self, schema, include_raw=False):
        return self if schema is ExercisePlan else _Judge()

    def invoke(self, messages):
        if not self.planned:  # first call is the planner
            self.planned = True
            return {"raw": AIMessage(content=""), "parsed": self.plan}
        return self.opening()


class _Judge:
    def invoke(self, messages):
        return {"raw": AIMessage(content=""), "parsed": JudgeQualityResult(passed=True, reason="ok")}


def _run(monkeypatch, tmp_path, opening, plan=PLAN, cells_for=None):
    monkeypatch.setattr(tracing, "TRACES_DIR", tmp_path)
    calls = []
    cells_for = cells_for or (lambda name, constraints: CELLS[name])

    def fake_generate(llm, user_request, **kw):
        name = next(sp.name for sp in plan.sheets if f"Sheet: {sp.name} " in user_request)
        calls.append(name)
        return {"cells": dict(cells_for(name, kw.get("constraints") or ""))}

    monkeypatch.setattr(ep, "generate_with_tracing", fake_generate)
    return ep.start_exercise_with_llm(FakeModel(opening, plan), "VLOOKUP"), calls


def test_reference_sheet_generated_first(monkeypatch, tmp_path):
    out, calls = _run(monkeypatch, tmp_path, lambda: AIMessage(content="Hi"))
    assert calls == ["Item Catalog", "Requests"]
    assert out["quality_summary"]["quality_passed"] is True
    assert [s["name"] for s in out["spreadsheet_data"]["sheets"]] == ["Requests", "Item Catalog"]
    assert out["expected_values"]["Requests"]["C2"] == "Paper"


def test_opening_message_failure_uses_plain_opener(monkeypatch, tmp_path):
    def boom():
        raise RuntimeError("429")

    out, _ = _run(monkeypatch, tmp_path, boom)
    assert "Office supply requests." not in out["tutor_message"]   # the scenario lives in the panel only
    assert out["tutor_message"] == "Start with step 1 shown above. Ask me if you get stuck."


def test_reference_request_gets_cross_sheet_formulas():
    req = ep._build_data_request(PLAN_L9, PLAN_L9.sheets[0].model_dump(), [], "")["user_request"]
    assert "Resolved" in req
    req = ep._build_data_request(PLAN, PLAN.sheets[1].model_dump(), [], "")["user_request"]
    assert "VLOOKUP(B{row},'Item Catalog'!" in req


def test_missing_criterion_regenerates_reference(monkeypatch, tmp_path):
    def cells_for(name, constraints):
        if name == "Summary":
            return SUMMARY_CELLS
        return _tickets("Resolved" if "STEP CHECK FAILURE" in constraints else "Closed")

    out, calls = _run(monkeypatch, tmp_path, lambda: AIMessage(content="Hi"), PLAN_L9, cells_for)
    assert calls == ["Tickets", "Summary", "Tickets"]
    assert out["quality_summary"]["quality_passed"] is True
    assert any(v not in (0, "", None) for v in out["expected_values"]["Summary"].values())
    tickets = next(r for r in out["quality_summary"]["sheets"] if r["name"] == "Tickets")
    assert [a.get("regenerated_for") for a in tickets["attempts"]] == ["Summary"]


def test_reference_never_fixed_ships_flagged(monkeypatch, tmp_path):
    def cells_for(name, constraints):
        return SUMMARY_CELLS if name == "Summary" else _tickets("Closed")

    out, calls = _run(monkeypatch, tmp_path, lambda: AIMessage(content="Hi"), PLAN_L9, cells_for)
    assert calls == ["Tickets", "Summary"] * 3 + ["Tickets"]
    assert out["quality_summary"]["quality_passed"] is False
    assert out["quality_summary"]["sheets_failed"] == ["Summary"]


from modules.exercise_generator.prompts.exercise_planner import (  # noqa: E402
    exercise_planner_system_prompt, exercise_planner_task_prompt)


def test_planner_scenario_rule_is_generic_and_task_prompt_formats():
    sp = exercise_planner_system_prompt
    assert "everyday business or workplace setting" in sp
    assert "not where they work" in sp
    directive4 = next(line for line in sp.splitlines()
                      if line.startswith("4.  **Ground the Scenario**"))
    for word in ("Excel", "MO-21", "certification"):
        assert word not in directive4
    text = exercise_planner_task_prompt.format(
        topic="L1: SUM", learner_profile="{}", skill_targets="(none provided)", context="(none)")
    assert "{row}" in text and "{{" not in text
    assert "learner's domain" not in text
