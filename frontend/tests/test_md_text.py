"""B-P901b-1: `$` must show as text, not LaTeX math. Values stay raw."""
import os
import sys

from streamlit.testing.v1 import AppTest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRONTEND)

from utils.format import md_text  # noqa: E402


def test_dollars_escaped():
    assert md_text("($A$1) and ($A1, A$1)") == r"(\$A\$1) and (\$A1, A\$1)"


def test_inline_code_unchanged():
    assert md_text("type `=$B$1*A2` now") == "type `=$B$1*A2` now"


def test_fenced_block_unchanged():
    s = "see:\n```\n=$B$1*A2\n```\nthen $A$1"
    assert md_text(s) == "see:\n```\n=$B$1*A2\n```\nthen \\$A\\$1"


def test_already_escaped_not_doubled():
    assert md_text(r"cost \$5") == r"cost \$5"


def test_empty_and_none():
    assert md_text("") == ""
    assert md_text(None) == ""


def _app(frontend):
    import sys
    sys.path.insert(0, frontend)
    import streamlit as st
    from utils.format import md_text
    st.radio("q", ["$B$1", "B1"], format_func=md_text, key="r", index=None)


def test_radio_keeps_raw_value():
    at = AppTest.from_function(_app, args=(FRONTEND,)).run()
    at.radio(key="r").set_value("$B$1").run()
    assert at.session_state["r"] == "$B$1"


# B-P902b-3: leading markdown in one-line text must show as text.
def test_leading_markdown_escaped():
    assert md_text(">100") == r"\>100"
    assert md_text(">=5") == r"\>=5"
    assert md_text("# x") == r"\# x"
    assert md_text("- x") == r"\- x"
    assert md_text("1. x") == r"1\. x"


def test_leading_markdown_kept():
    assert md_text("> quote\ntext") == "> quote\ntext"
    assert md_text("-5") == "-5"
    assert md_text("#1") == "#1"


def _app_gt(frontend):
    import sys
    sys.path.insert(0, frontend)
    import streamlit as st
    from utils.format import md_text
    st.radio("q", [">100", "100"], format_func=md_text, key="r", index=None)


def test_radio_keeps_raw_gt_value():
    at = AppTest.from_function(_app_gt, args=(FRONTEND,)).run()
    at.radio(key="r").set_value(">100").run()
    assert at.session_state["r"] == ">100"


# Plan 13 live check: a bare marker option rendered as a blank (empty heading / list item).
def test_bare_markers_escaped():
    assert md_text("#") == r"\#"
    assert md_text("-") == r"\-"
    assert md_text("*") == r"\*"
    assert md_text("+") == r"\+"
    assert md_text("1.") == r"1\."


def test_bare_marker_lookalikes_kept():
    assert md_text("#5") == "#5"
    assert md_text("-3") == "-3"
    assert md_text("C#") == "C#"
