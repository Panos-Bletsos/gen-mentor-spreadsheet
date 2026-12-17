"""Tests for findings/rate_intervals.py: the Wilson interval, the line parsers and the add-up check.

Sample text is made up; it copies the format of the lines the findings scripts print.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "findings"))
import rate_intervals as ri  # noqa: E402


# ---------------------------------------------------------------- wilson

@pytest.mark.parametrize("k, n, low, high", [
    (81, 263, 0.2553, 0.3662),
    (15, 148, 0.0624, 0.1605),
    (0, 20, 0.0, 0.1611),
    (1, 29, 0.0061, 0.1718),
])
def test_wilson_published_values(k, n, low, high):
    lo, hi = ri.wilson(k, n)
    assert lo == pytest.approx(low, abs=5e-5)
    assert hi == pytest.approx(high, abs=5e-5)


@pytest.mark.parametrize("n", [1, 5, 20, 101])
def test_wilson_edges(n):
    lo0, hi0 = ri.wilson(0, n)
    assert lo0 == 0.0
    assert 0.0 <= hi0 <= 1.0
    lon, hin = ri.wilson(n, n)
    assert hin == 1.0
    assert 0.0 <= lon <= 1.0


def test_wilson_inside_unit_range():
    for n in range(1, 40):
        for k in range(n + 1):
            lo, hi = ri.wilson(k, n)
            assert 0.0 <= lo <= k / n <= hi <= 1.0


def test_wilson_empty():
    assert ri.wilson(0, 0) is None


def test_wilson_wider_at_higher_confidence():
    lo95, hi95 = ri.wilson(30, 60)
    lo99, hi99 = ri.wilson(30, 60, conf=0.99)
    assert lo99 < lo95 and hi99 > hi95


# ---------------------------------------------------------------- step outcomes

STEPS_TEXT = (
    "WARNING: log has review_requested before the last step (made-up)\n"
    "Steps: 12, started 11, outcomes {'no_hint_solved': 7, 'hint_alone': 3, 'open_at_review': 2}\n"
    "more text\n"
)


def test_parse_steps_solved_and_no_hint():
    assert ri.parse_steps_solved(STEPS_TEXT) == (10, 12)
    assert ri.parse_steps_no_hint(STEPS_TEXT) == (7, 12)


def test_parse_steps_missing_key():
    text = "Steps: 4, started 4, outcomes {'no_hint_solved': 4}\n"
    assert ri.parse_steps_solved(text) == (4, 4)
    assert ri.parse_steps_no_hint(text) == (4, 4)
    text = "Steps: 3, started 3, outcomes {'hint_alone': 2, 'open': 1}\n"
    assert ri.parse_steps_solved(text) == (2, 3)
    assert ri.parse_steps_no_hint(text) == (0, 3)


def test_outcomes_unknown_key_raises():
    text = "Steps: 3, started 3, outcomes {'no_hint_solved': 2, 'something_new': 1}\n"
    with pytest.raises(ValueError, match="something_new"):
        ri.parse_steps_solved(text)


def test_outcomes_not_adding_up_raises():
    text = "Steps: 5, started 5, outcomes {'no_hint_solved': 2, 'hint_alone': 2}\n"
    with pytest.raises(ValueError, match="add up"):
        ri.parse_steps_solved(text)


def test_check_outcomes_direct():
    ri.check_outcomes(3, {"no_hint_solved": 1, "answer_requested": 1, "open": 1})
    with pytest.raises(ValueError):
        ri.check_outcomes(3, {"no_hint_solved": 1, "bogus": 2})
    with pytest.raises(ValueError):
        ri.check_outcomes(4, {"no_hint_solved": 1})


# ---------------------------------------------------------------- other lines

def test_parse_replies():
    text = ("  step solved within 60 s of the reply: 3 of 9 (33%)\n"
            "  step solved within 180 s of the reply: 6 of 9 (67%)\n")
    assert ri.parse_replies(text) == (6, 9)


def test_parse_messages():
    text = "  messages that contain a cell reference or a formula: 2 of 15 (13%)\n"
    assert ri.parse_messages(text) == (2, 15)


def test_parse_failed_again():
    text = ("Failed checks, any trigger (whole log): 11\n"
            "  started by the app (trigger auto), not followed: 3\n\n"
            "Pooled, of 8 failed checks started with Check my work:\n- asked for help: 3 (38%)\n"
            "  - chat: 2 (25%)\n  - hint: 1 (12%)\n- again: 4 (50%)\n- left: 1 (12%)\n- none: 0\n")
    assert ri.parse_failed_again(text) == (4, 8)


def test_parse_failed_again_rejects_old_label():
    text = "Pooled, of 8 failed checks:\n- alone: 5 (62%)\n- chat: 2 (25%)\n"
    with pytest.raises(ValueError):
        ri.parse_failed_again(text)


def test_parse_next_clicks():
    text = ("participant reviews | slides (median) | watch s median [min-max] | Next clicks | within 2 s of ready\n"
            "  p1   2 |  6.0 |    50 [40-60] |  10 | 4 of 10 (40%)\n"
            "  ALL    2 |  6.0 |    50 [40-60] |  10 | 4 of 10 (40%)\n")
    assert ri.parse_next_clicks(text) == (4, 10)


HELP_TEXT = """## 2. Mistake rates by type

| pooled | failed checks | wrong_function | wrong_value |
|---|---|---|---|
| all | 3 | 0 | 3 |

## 3. Help-seeking style

| who | steps started | steps with help | median s to first help | helped steps with 0 failed checks before help | other |
|---|---|---|---|---|---|
| p1 | 5 | 3 of 5 (60%) | 20 (n=3) | 2 of 3 (67%) | x |
| p2 | 4 | 2 of 4 (50%) | 30 (n=2) | 1 of 2 (50%) | x |
| pooled | 9 | 5 of 9 (56%) | 25 (n=5) | 3 of 5 (60%) | x |
"""


def test_parse_help_before_mistake_uses_anchor_not_first_pooled():
    assert ri.parse_help_before_mistake(HELP_TEXT) == (3, 5)


def test_parse_help_before_mistake_column_found_by_name():
    moved = HELP_TEXT.replace(
        "| who | steps started | steps with help | median s to first help | helped steps with 0 failed checks before help | other |",
        "| who | steps started | helped steps with 0 failed checks before help | steps with help | median s to first help | other |",
    ).replace("| pooled | 9 | 5 of 9 (56%) | 25 (n=5) | 3 of 5 (60%) | x |",
              "| pooled | 9 | 3 of 5 (60%) | 5 of 9 (56%) | 25 (n=5) | x |")
    assert ri.parse_help_before_mistake(moved) == (3, 5)


def test_parse_help_before_mistake_no_pooled_row_raises():
    text = HELP_TEXT.rsplit("| pooled |", 1)[0]
    with pytest.raises(ValueError):
        ri.parse_help_before_mistake(text)


@pytest.mark.parametrize("parser", [
    ri.parse_steps_solved, ri.parse_steps_no_hint, ri.parse_replies, ri.parse_failed_again,
    ri.parse_help_before_mistake, ri.parse_messages, ri.parse_next_clicks,
])
def test_parsers_raise_when_line_missing(parser):
    with pytest.raises(ValueError):
        parser("nothing useful here\n")


# ---------------------------------------------------------------- add-up check and formatting

def test_add_up_ok():
    assert ri.add_up_problem((5, 9), [(2, 4), (3, 5)]) is None


def test_add_up_mismatch():
    msg = ri.add_up_problem((5, 9), [(2, 4), (2, 5)])
    assert msg is not None and "4 of 9" in msg and "5 of 9" in msg


def test_people_above_half():
    assert ri.people_above_half([(3, 4), (2, 4), (0, 0), (5, 6)]) == "2 of 4"


def test_format_row():
    row = ri.format_row("steps solved", "a step", (3, 4), [(1, 2), (2, 2)], show_above_half=True)
    assert row.startswith("| steps solved | a step | 3 of 4 (75.0%) | ")
    assert "1/2, 2/2" in row
    assert row.endswith("| 1 of 2 |")
    row = ri.format_row("messages", "a message", (0, 4), [(0, 2), (0, 2)], show_above_half=False)
    assert "0.0% to " in row and row.endswith("| - |")


def test_parse_next_clicks_person():
    text = ("  p1   2 |  6.0 |    50 [40-60] |  10 | 4 of 10 (40%)\n"
            "  p12   1 |  5.0 |    30 [30-30] |  6 | 0 of 6 (0%)\n"
            "  ALL    3 |  6.0 |    45 [30-60] |  16 | 4 of 16 (25%)\n")
    assert ri.parse_next_clicks_person(text, "p1") == (4, 10)
    assert ri.parse_next_clicks_person(text, "1") == (4, 10)
    assert ri.parse_next_clicks_person(text, "p12") == (0, 6)
    with pytest.raises(ValueError):
        ri.parse_next_clicks_person(text, "p9")
