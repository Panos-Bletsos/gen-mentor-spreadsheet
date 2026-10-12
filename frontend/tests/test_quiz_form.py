"""Plan 13: a typed short answer must reach the server with the first "Submit quiz" click."""
import os
import sys

import pytest
from streamlit.testing.v1 import AppTest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRONTEND)

from utils import event_log, state  # noqa: E402


@pytest.fixture(autouse=True)
def _tmp_user_data(tmp_path, monkeypatch):
    store, events = tmp_path / "data_store.json", tmp_path / "events.jsonl"
    monkeypatch.setattr(state, "_get_data_store_path", lambda: store)
    monkeypatch.setattr(event_log, "LOG_PATH", events)
    assert state._get_data_store_path() == store and event_log.LOG_PATH == events


def _app(frontend, disabled):
    import sys
    sys.path.insert(0, frontend)
    import streamlit as st
    from components.quiz_form import render_short_answers_and_submit
    quiz = {"short_answer_questions": [{"question": "Fn?", "expected_answer": "SUM"}]}
    if render_short_answers_and_submit(quiz, 0, disabled=disabled):
        st.session_state["seen"] = st.session_state.get("short_0")


def test_typed_short_answer_is_sent_with_first_submit_click():
    at = AppTest.from_function(_app, args=(FRONTEND, False)).run()
    at.text_input(key="short_0").input("sum")  # typed, no Enter, no blur
    assert "seen" not in at.session_state
    at.button[0].click().run()  # one click
    assert at.session_state["seen"] == "sum"
    assert at.text_input(key="short_0").form_id == "quiz_submit_form"


def test_submit_disabled():
    at = AppTest.from_function(_app, args=(FRONTEND, True)).run()
    assert at.button[0].disabled
