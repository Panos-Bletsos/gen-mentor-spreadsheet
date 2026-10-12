"""BaseAgent.invoke retries on bad JSON output (fake chat model, no real LLM).

Run with: .venv/bin/python -m pytest --noconftest tests/test_base_agent_retry.py -q
"""

import json
import os
import sys

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402

from base.base_agent import BaseAgent  # noqa: E402

BAD = '{"a": 1 "b": 2}'
GOOD = '{"a": 1, "b": 2}'


class CountingFake(FakeListChatModel):
    calls: int = 0

    def invoke(self, input, *args, **kwargs):  # noqa: A002
        CountingFake.calls += 1
        return super().invoke(input, *args, **kwargs)


class DummyAgent(BaseAgent):
    pass


def _agent(responses, **kwargs):
    CountingFake.calls = 0
    return DummyAgent(CountingFake(responses=responses), **kwargs)


def test_bad_then_good_json_returns_good_dict():
    agent = _agent([BAD, GOOD])
    out = agent.invoke({}, task_prompt="give json")
    assert out == {"a": 1, "b": 2}
    assert CountingFake.calls == 2


def test_three_bad_json_raises():
    agent = _agent([BAD, BAD, BAD, GOOD])
    with pytest.raises(json.JSONDecodeError):
        agent.invoke({}, task_prompt="give json")
    assert CountingFake.calls == 3


def test_no_json_mode_calls_once():
    agent = _agent([BAD, GOOD], jsonalize_output=False)
    out = agent.invoke({}, task_prompt="give text")
    assert CountingFake.calls == 1
    assert out == BAD
