import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.curriculum import (  # noqa: E402
    condition_for,
    curriculum_goal,
    group_for,
    is_unlocked,
    load_curriculum,
)

TOPICS = [
    "SUM, AVERAGE, MAX, MIN",
    "COUNT, COUNTA, COUNTBLANK",
    "LEFT, RIGHT, MID",
    "CONCAT, TEXTJOIN",
    "IF()",
    "Relative, absolute and mixed references",
    "SUMIF, COUNTIF, AVERAGEIF",
    "VLOOKUP",
    "SUMIFS, COUNTIFS",
    "INDEX + MATCH",
]


def test_real_curriculum():
    cur = load_curriculum()
    assert [l["id"] for l in cur] == [f"L{n}" for n in range(1, 11)]
    assert [l["topic"] for l in cur] == TOPICS
    assert all(l["scope_note"].strip() for l in cur)


def test_bad_curriculum_raises(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"id": f"L{n}", "topic": "x", "scope_note": "y"} for n in range(1, 10)]))
    with pytest.raises(Exception):
        load_curriculum(bad)


def test_group_for():
    assert [group_for(i) for i in (1, 3, 9)] == ["A", "A", "A"]
    assert [group_for(i) for i in (2, 10)] == ["B", "B"]


def test_condition_for():
    assert condition_for(1, "A") == "Doing"
    assert condition_for(2, "A") == "Text"
    assert condition_for(1, "B") == "Text"
    for g in "AB":
        conds = [condition_for(n, g) for n in range(1, 11)]
        assert conds.count("Doing") == 5 and conds.count("Text") == 5
    assert all(condition_for(n, "A") != condition_for(n, "B") for n in range(1, 11))
    assert condition_for(5, "A") == condition_for(9, "A") == "Doing"
    assert condition_for(2, "A") == condition_for(8, "A") == "Text"


def test_is_unlocked():
    assert is_unlocked(1, {}) is True
    assert is_unlocked(2, {}) is False
    assert is_unlocked(2, {"L1": True}) is True
    assert is_unlocked(3, {"L1": True}) is False


def test_curriculum_goal():
    cur = load_curriculum()
    goal = curriculum_goal(cur)
    path = goal["learning_path"]
    assert len(path) == 10
    assert path[1]["abstract"] == cur[1]["scope_note"]
    assert path[1]["title"] == cur[1]["topic"]
    assert path[1]["associated_skills"] == ["COUNT", "COUNTA", "COUNTBLANK"]
    profile = goal["learner_profile"]
    assert "additional_notes" in profile["behavioral_patterns"]
    assert "cognitive_status" in profile
