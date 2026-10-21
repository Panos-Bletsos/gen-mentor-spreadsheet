"""Exercise reviewer and the chat review_done rule, offline (fake models, no network).

Run with: .venv/bin/python -m pytest --noconftest tests/test_exercise_reviewer.py -q
"""

import json
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from omegaconf import OmegaConf  # noqa: E402

import utils.tracing as tracing  # noqa: E402
from config.llm_steps import llm_settings_for  # noqa: E402
from modules.ai_chatbot_tutor import AITutorChatbot  # noqa: E402
from modules.exercise_reviewer import ExerciseReviewer, make_review_script_with_llm  # noqa: E402
from modules.exercise_reviewer.prompts.exercise_reviewer import exercise_reviewer_task_prompt  # noqa: E402
from modules.exercise_reviewer.schemas import ReviewScript  # noqa: E402

SUMIFS = '=SUMIFS(D2:D31,B2:B31,"North")'
PLAN = {
    "scenario": "Sales log.",
    "sheets": [{"name": "Sales", "columns": ["Date", "Region", "Product", "Amount"]}],
    "steps": [
        {"goal": "Total North sales", "sheet": "Sales", "cells": ["F2"], "formula": SUMIFS,
         "explanation": "SUMIFS adds Amount where Region is North."},
        {"goal": "Biggest sale", "sheet": "Sales", "cells": ["F4"], "formula": "=MAX(D2:D31)"},
    ],
}
ATTEMPT = [
    {"step": 0, "sheet": "Sales", "status": "wrong_function",
     "cells": {"F2": {"formula": '=SUMIF(B2:B31,"North")', "value": 0, "status": "wrong_function"}},
     "correct": {"F2": SUMIFS}},
    {"step": 1, "sheet": "Sales", "status": "empty",
     "cells": {"F4": {"formula": None, "value": None, "status": "empty"}},
     "correct": {"F4": "=MAX(D2:D31)"}},
]
PREVIEW = {"Sales": [["Date", "Region", "Product", "Amount"], ["2026-01-02", "North", "Pens", 120]]}
SCRIPT = {"slides": [
    {"step": 0, "kind": "answer", "actions": [
        {"type": "select", "range": "F2"},
        {"type": "type_formula", "cell": "F2", "text": SUMIFS},
        {"type": "commit", "cell": "F2"},
        {"type": "arrow", "from": "B2:B31", "to": "D2:D31", "color": "blue"}]},
    {"step": 1, "kind": "answer", "actions": [
        {"type": "type_formula", "cell": "F4", "text": "=MAX(D2:D31)"}, {"type": "commit", "cell": "F4"}]},
]}


class FakeStructured:
    """with_structured_output(schema).invoke(messages) -> a ReviewScript; records the messages."""

    def __init__(self):
        self.seen = []
        self.include_raw = False

    def with_structured_output(self, schema, include_raw=False):
        assert schema is ReviewScript
        self.include_raw = include_raw
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        parsed = ReviewScript.model_validate(SCRIPT)
        return {"raw": AIMessage(content=""), "parsed": parsed} if self.include_raw else parsed


def test_from_alias_round_trip():
    s = ReviewScript.model_validate({"slides": [{"step": 0, "kind": "answer",
        "actions": [{"type": "arrow", "from": "B2:B31", "to": "D2:D31", "color": "blue"}]}]})
    assert s.model_dump(by_alias=True, exclude_none=True)["slides"][0]["actions"][0] == \
        {"type": "arrow", "from": "B2:B31", "to": "D2:D31", "color": "blue"}


def test_make_review_script_uses_structured_output_and_passes_attempt():
    fake = FakeStructured()
    out = make_review_script_with_llm(fake, PLAN, ATTEMPT, PREVIEW)
    assert out == SCRIPT
    task = fake.seen[0][-1].content
    assert json.dumps(ATTEMPT, ensure_ascii=False) in task
    assert SUMIFS in task
    assert '"Sales"' in task  # the preview reached the prompt


def test_make_review_script_with_trace(monkeypatch, tmp_path):
    monkeypatch.setattr(tracing, "TRACES_DIR", tmp_path)
    fake = FakeStructured()
    with tracing.TraceSession("review_script", exercise_id="ex1") as trace:
        out = make_review_script_with_llm(fake, PLAN, ATTEMPT, PREVIEW, trace_session=trace)
    assert out["slides"][0]["actions"][3]["from"] == "B2:B31"


def test_prompt_formats_without_key_errors():
    msgs = ExerciseReviewer(FakeStructured())._build_messages(
        {"exercise_plan": json.dumps(PLAN), "attempt": json.dumps(ATTEMPT), "sheet_preview": json.dumps(PREVIEW)},
        task_prompt=exercise_reviewer_task_prompt)
    text = msgs[-1].content
    assert '{"slides": [{"step":' in text  # doubled braces came out single
    assert "{{" not in text


def test_exercise_review_override_in_main_yaml():
    cfg = OmegaConf.load(os.path.join(BACKEND_DIR, "config", "main.yaml"))
    assert llm_settings_for(cfg, "exercise_review")["reasoning_effort"] == "low"
    assert llm_settings_for(cfg, "exercise_review")["model_name"] == "gpt-5.5-2026-04-23"


class RecordingFake(FakeListChatModel):
    seen: list = []

    def invoke(self, input, *args, **kwargs):  # noqa: A002
        RecordingFake.seen.append(input)
        return super().invoke(input, *args, **kwargs)


def _chat(ctx_extra, reply="ok"):
    RecordingFake.seen = []
    ctx = {"plan": {"steps": []}, "sheet_snapshot": {}, "current_step": {"goal": "Total"},
           "forbidden_formula": "=SUM(B2:B9)", **ctx_extra}
    out = AITutorChatbot(RecordingFake(responses=[reply])).chat(
        {"messages": [{"role": "user", "content": "formula?"}], "mode": "exercise", "exercise_context": ctx})
    return out["response"], RecordingFake.seen[0][-1].content


def test_chat_prompt_review_done_swaps_rule():
    reply, prompt = _chat({"review_done": True}, reply="It was =SUM(B2:B9).")
    assert "you may discuss its formulas" in prompt
    assert "NEVER reveal" not in prompt
    assert reply == "It was =SUM(B2:B9)."  # guard off after the review

    _, prompt = _chat({})
    assert "NEVER reveal): =SUM(B2:B9)" in prompt
    assert "shows every step on the sheet" in prompt
    assert "after it" not in prompt


def test_schema_accepts_concept_kind():
    s = ReviewScript.model_validate({"slides": [{"step": 0, "kind": "concept",
        "actions": [{"type": "select", "range": "F2"}, {"type": "caption", "text": "SUMIFS adds up."}]}]})
    assert s.slides[0].kind == "concept"


def test_prompt_teaches_and_waits_for_next():
    assert "CONCEPT slide" in exercise_reviewer_task_prompt
    assert "clicks Next" in exercise_reviewer_task_prompt
    example = exercise_reviewer_task_prompt.split("WORKED EXAMPLE")[1]
    assert "pause" not in example
    assert "kind concept" in example


def test_prompt_example_types_before_box():
    # Same order as the fallback in frontend/utils/review_script.py: type the piece, then box its range.
    example = exercise_reviewer_task_prompt.split("WORKED EXAMPLE")[1]
    assert example.index('type_formula F2 "=SUMIFS(D2:D31,"') < example.index("box D2:D31 amber")
