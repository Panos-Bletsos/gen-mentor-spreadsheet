"""F5: Text lesson pages must not offer a Regenerate button (it would give Text participants extra content)."""
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "pages" / "knowledge_document.py"


def test_no_regenerate_button():
    assert "Regenerate" not in PAGE.read_text()


# ---- plan 07: document_ready (lesson time for Text starts when the reading text is ready) ----
import json  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402

FRONTEND = PAGE.parents[1]
sys.path.insert(0, str(FRONTEND))

from streamlit.testing.v1 import AppTest  # noqa: E402

import config  # noqa: E402
import utils.event_log as event_log  # noqa: E402
import utils.state as state  # noqa: E402

TEXT_LESSON = {"id": "L2", "number": 2, "topic": "COUNT", "scope_note": "x", "condition": "Text",
               "band": "Foundational"}
QUIZZES = {"single_choice_questions": [], "multiple_choice_questions": [], "true_false_questions": [],
           "short_answer_questions": []}


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    store, events = tmp_path / "data_store.json", tmp_path / "events.jsonl"
    monkeypatch.setattr(state, "_get_data_store_path", lambda: store)
    monkeypatch.setattr(event_log, "LOG_PATH", events)
    monkeypatch.setattr(config, "participant_id", 2)
    monkeypatch.chdir(FRONTEND)
    assert state._get_data_store_path() == store and event_log.LOG_PATH == events
    return store, events


@pytest.fixture
def stages(monkeypatch):
    """Fake the four LLM stages; calls[name] counts each. quiz_result[0] is what stage 4 returns."""
    import components.chatbot as chatbot
    import utils.format as fmt
    import utils.request_api as api
    calls = {"kp": 0, "drafts": 0, "doc": 0, "quizzes": 0}
    quiz_result = [QUIZZES]

    def stage(name, value):
        def f(*a, **kw):
            calls[name] += 1
            return value() if callable(value) else value
        return f
    monkeypatch.setattr(api, "explore_knowledge_points", stage("kp", [{"name": "COUNT", "type": "basic"}]))
    monkeypatch.setattr(api, "draft_knowledge_points", stage("drafts", [{"title": "COUNT", "content": "x"}]))
    monkeypatch.setattr(api, "integrate_learning_document", stage("doc", {"title": "T"}))
    monkeypatch.setattr(api, "generate_document_quizzes", stage("quizzes", lambda: quiz_result[0]))
    monkeypatch.setattr(fmt, "prepare_markdown_document", lambda *a, **kw: "# T\n\n## A\ntext\n\n## B\nmore")
    monkeypatch.setattr(chatbot, "render_chatbot", lambda *a, **kw: None)
    return calls, quiz_result


def _text_app():
    return AppTest.from_file(str(PAGE), default_timeout=30)


def _seed_text(at):
    at.session_state["current_lesson"] = dict(TEXT_LESSON)
    at.session_state["goals"] = [{
        "learner_profile": {}, "learning_path": [
            {"id": "L1", "title": "One", "abstract": "a", "associated_skills": ["s"], "if_learned": True},
            {"id": "L2", "title": "Two", "abstract": "b", "associated_skills": ["s"], "if_learned": False}],
    }]
    at.session_state["selected_goal_id"] = 0
    at.session_state["selected_session_id"] = 1
    at.session_state["document_caches"] = {}
    at.session_state["session_learning_times"] = {}
    at.session_state["if_updating_learner_profile"] = False


def _ready_lines(events):
    lines = [json.loads(l) for l in events.read_text().splitlines()] if events.exists() else []
    return [e for e in lines if e["type"] == "document_ready"]


def test_document_ready_logged_once(sandbox, stages):
    store, events = sandbox
    calls, _ = stages
    at = _text_app(); _seed_text(at)
    at.run()
    assert not at.exception
    at.run()
    assert not at.exception
    # A reload: a fresh session that gets its state only from the saved store (as main.py does).
    at2 = _text_app()
    for k, v in json.loads(store.read_text()).items():
        at2.session_state[k] = v
    at2.run()
    assert not at2.exception
    ready = _ready_lines(events)
    assert len(ready) == 1, ready
    r = ready[0]
    assert r["lesson"] == "L2" and r["condition"] == "Text" and r["exercise"] is None and r["step"] is None
    assert calls == {"kp": 1, "drafts": 1, "doc": 1, "quizzes": 1}, calls


def test_no_document_ready_when_a_stage_fails(sandbox, stages):
    _, events = sandbox
    calls, quiz_result = stages
    quiz_result[0] = None
    at = _text_app(); _seed_text(at)
    at.run()
    assert not at.exception
    assert _ready_lines(events) == []
    quiz_result[0] = QUIZZES
    at.run()
    assert not at.exception
    assert len(_ready_lines(events)) == 1
    assert calls["kp"] == 1 and calls["quizzes"] == 2, calls


def test_document_ready_has_length_fields(sandbox, stages):
    """Plan 13: document_ready carries the text length (fake document "# T\\n\\n## A\\ntext\\n\\n## B\\nmore")."""
    _, events = sandbox
    at = _text_app(); _seed_text(at)
    at.run()
    assert not at.exception
    ready = _ready_lines(events)
    assert len(ready) == 1, ready
    r = ready[0]
    assert (r["words"], r["n_points"], r["n_tables"], r["word_budget"]) == (5, 0, 0, 600), r
