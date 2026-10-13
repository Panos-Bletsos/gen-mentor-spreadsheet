"""Plan 13: Text lesson length, counted on the page and logged in document_ready."""
import os
import sys

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRONTEND)

import utils.format as fmt  # noqa: E402


def test_count_words_same_cases_as_backend():
    assert fmt.count_words("**Sum** | --- | `=SUM(A1:A5)` adds\n# T") == 4
    assert fmt.count_words("") == 0
    assert fmt.count_words(None) == 0


def test_document_stats():
    doc = ("# Title\n\nOverview here.\n\n## Foundational Concepts\n\n### One\n\nSome text.\n\n"
           "| A | B |\n|---|---|\n| 1 | 2 |\n\n### Two\n\nMore text.\n\n## Summary\n\nDone.")
    s = fmt.document_stats(doc)
    assert s["n_points"] == 2 and s["n_tables"] == 1 and s["word_budget"] == 600, s
    assert s["words"] == fmt.count_words(doc), s


def test_text_word_budget_is_600():
    assert fmt.TEXT_WORD_BUDGET == 600
