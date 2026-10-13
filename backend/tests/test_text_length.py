"""Plan 13: Text lesson length (about 600 words). Offline, no LLM."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modules.personalized_resource_delivery.agents import search_enhanced_knowledge_drafter as drafter_agent  # noqa: E402
from modules.personalized_resource_delivery.prompts import goal_oriented_knowledge_explorer as explorer  # noqa: E402
from modules.personalized_resource_delivery.prompts import learning_document_integrator as integrator  # noqa: E402
from modules.personalized_resource_delivery.prompts import search_enhanced_knowledge_drafter as drafter  # noqa: E402

FMT = dict(learner_profile="p", learning_session="s", knowledge_point="k", external_resources="")


def words(n):
    return {"title": "T", "content": " ".join(["w"] * n)}


def test_count_words_skips_markdown():
    assert drafter_agent.count_words("**Sum** | --- | `=SUM(A1:A5)` adds\n# T") == 4


def test_explorer_prompt_caps_points():
    assert explorer.MAX_KNOWLEDGE_POINTS == 4
    p = explorer.goal_oriented_knowledge_explorer_system_prompt
    assert "never more than 4" in p
    assert "every function in the session's `abstract`" in p


def test_drafter_prompt_has_word_limit():
    sp = drafter.search_enhanced_knowledge_drafter_system_prompt
    tp = drafter.search_enhanced_knowledge_drafter_task_prompt
    assert "at most 110 words" in sp and "at most one table" in sp
    assert "rich, detailed" not in sp
    assert "at most 110 words" in tp
    tp.format(**FMT)
    (tp + drafter.draft_too_long_note).format(**FMT, n_words=180, max_words=110)


def test_drafter_prompt_drops_empty_resources():
    sp = drafter.search_enhanced_knowledge_drafter_system_prompt
    assert "If it is empty, leave this section out" in sp
    assert "It MUST conclude with" not in sp


def test_integrator_prompt_limits_overview_and_summary():
    assert integrator.integrated_document_generator_system_prompt.count("at most 40 words") == 2


def test_short_draft_not_rewritten():
    first = words(130)

    def redo(n):
        raise AssertionError("redo must not be called")
    assert drafter_agent.shorten_if_long(first, redo) is first


def test_long_draft_rewritten_once():
    calls = []

    def redo(n):
        calls.append(n)
        return words(105)
    out = drafter_agent.shorten_if_long(words(180), redo)
    assert calls == [180]
    assert drafter_agent.count_words(out["content"]) == 105


def test_rewrite_longer_or_failing_keeps_first():
    first = words(180)
    assert drafter_agent.shorten_if_long(first, lambda n: words(200)) is first

    def boom(n):
        raise RuntimeError("LLM down")
    assert drafter_agent.shorten_if_long(first, boom) is first
