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
