"""Unit tests for the chat formula guard (no LLM).

Run with: .venv/bin/python -m pytest --noconftest tests/test_formula_guard.py -q
"""

import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from modules.ai_chatbot_tutor.formula_guard import BLOCKED_MSG, guard_reply, leaks_formula  # noqa: E402


def test_exact_formula_leaks():
    assert leaks_formula("Type =SUM(B2:B9) in B10.", "=SUM(B2:B9)")


def test_dollar_space_case_variants_leak():
    assert leaks_formula("try = sum( $B$2 : $B$9 )", "=SUM(B2:B9)")
    assert leaks_formula("use sum(b2:b9)", "=SUM(B2:B9)")


def test_same_formula_other_row_leaks():
    assert leaks_formula("=SUM(B3:B10)", "=SUM(B2:B9)")
    assert leaks_formula("put =B5*C5 in D5", "=B2*C2")


def test_no_leak_concept_talk():
    f = "=SUM(B2:B9)"
    assert not leaks_formula("Use the SUM function", f)
    assert not leaks_formula("SUM adds up a range", f)


def test_no_leak_other_column_or_range():
    f = "=SUM(B2:B9)"
    assert not leaks_formula("=SUM(C2:C9)", f)
    assert not leaks_formula("=SUM(A1:A5)", f)


def test_no_leak_different_literal():
    assert not leaks_formula('=COUNTIF(B2:B31,">3")', '=COUNTIF(B2:B31,">100")')


def test_length_floor_and_empty():
    assert not leaks_formula("Look at B2", "=B2")
    assert not leaks_formula("anything =SUM(B2:B9)", "")
    assert not leaks_formula("anything", None)


def test_guard_reply():
    f = "=SUM(B2:B9)"
    assert guard_reply("Type =SUM(B2:B9)", f) == BLOCKED_MSG
    assert guard_reply("SUM adds numbers.", f) == "SUM adds numbers."
