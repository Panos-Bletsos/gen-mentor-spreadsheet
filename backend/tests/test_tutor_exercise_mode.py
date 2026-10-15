"""Exercise-mode tutor with a fake chat model (no real LLM).

Run with: .venv/bin/python -m pytest --noconftest tests/test_tutor_exercise_mode.py -q
"""

import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402

from modules.ai_chatbot_tutor import AITutorChatbot  # noqa: E402
from modules.ai_chatbot_tutor.formula_guard import BLOCKED_MSG  # noqa: E402


class RecordingFake(FakeListChatModel):
    seen: list = []

    def invoke(self, input, *args, **kwargs):  # noqa: A002
        RecordingFake.seen.append(input)
        return super().invoke(input, *args, **kwargs)


def _payload(formula="=SUM(B2:B9)"):
    return {
        "messages": [{"role": "user", "content": "what's the formula?"}],
        "mode": "exercise",
        "exercise_context": {
            "plan": {"steps": [{"goal": "Total sales", "formula": formula}]},
            "sheet_snapshot": {},
            "current_step": {"goal": "Total sales", "cells": ["B10"]},
            "forbidden_formula": formula,
        },
    }


def test_leaking_reply_is_blocked():
    agent = AITutorChatbot(FakeListChatModel(responses=["Just type =SUM(B2:B9) in B10."]))
    out = agent.chat(_payload())
    assert out == {"response": BLOCKED_MSG, "tool_calls": []}


def test_clean_reply_passes():
    agent = AITutorChatbot(FakeListChatModel(responses=["SUM adds up a range of cells."]))
    out = agent.chat(_payload())
    assert out == {"response": "SUM adds up a range of cells.", "tool_calls": []}


def test_prompt_has_forbidden_formula_and_no_ladder():
    RecordingFake.seen = []
    agent = AITutorChatbot(RecordingFake(responses=["ok"]))
    agent.chat(_payload())
    text = "\n".join(str(m.content) for m in RecordingFake.seen[-1])
    assert "=SUM(B2:B9)" in text
    assert "NEVER reveal" in text
    assert "Rung" not in text
    assert "DemoAction" not in text


def test_finish_reply_with_current_step_formula_is_blocked():
    # Mid-exercise Finish uses the same exercise-mode path, so the guard covers the current step.
    payload = _payload()
    payload["messages"] = [{
        "role": "user",
        "content": "[SYSTEM] The student has finished the exercise. Please summarize their performance.\n\n"
                   "Step status:\nStep 1 (Total sales): not done yet.",
    }]
    agent = AITutorChatbot(FakeListChatModel(responses=["Good work! For step 1 type =SUM(B2:B9)."]))
    out = agent.chat(payload)
    assert out == {"response": BLOCKED_MSG, "tool_calls": []}


class FakeSearch:
    def __init__(self):
        self.calls = []

    def invoke(self, query):
        self.calls.append(("invoke", query))
        return []

    def retrieve(self, query, k=5):
        self.calls.append(("retrieve", query))
        return []


def test_finish_skips_web_search():
    search = FakeSearch()
    agent = AITutorChatbot(FakeListChatModel(responses=["Well done."]), search_rag_manager=search)
    agent.chat(dict(_payload(), lifecycle="exercise_completed"))
    assert search.calls == []


def test_normal_exercise_chat_still_searches():
    search = FakeSearch()
    agent = AITutorChatbot(FakeListChatModel(responses=["SUM adds numbers."]), search_rag_manager=search)
    agent.chat(_payload())
    assert search.calls == [("invoke", "what's the formula?")]


def _general(ctx=None):
    return {"messages": [{"role": "user", "content": "give me examples"}], "exercise_context": ctx}


def test_general_mode_lesson_prefixes_search_and_prompt():
    RecordingFake.seen = []
    search = FakeSearch()
    agent = AITutorChatbot(RecordingFake(responses=["ok"]), search_rag_manager=search)
    agent.chat(_general({"topic": "INDEX + MATCH", "scope_note": "Two-way lookup."}))
    assert search.calls == [("invoke", "INDEX + MATCH: give me examples")]
    text = "\n".join(str(getattr(m, "content", m)) for m in RecordingFake.seen[-1])
    assert "Current lesson: INDEX + MATCH. Scope: Two-way lookup." in text


def test_general_mode_without_lesson_unchanged():
    search = FakeSearch()
    agent = AITutorChatbot(FakeListChatModel(responses=["ok"]), search_rag_manager=search)
    agent.chat(_general())
    assert search.calls == [("invoke", "give me examples")]
