"""F2: a failed backend call shows a plain message, never the error text or local paths."""
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND))

import utils.request_api as request_api  # noqa: E402


def _recorder(monkeypatch):
    shown = []
    monkeypatch.setattr(request_api, "st", SimpleNamespace(write=lambda *a, **k: shown.append(" ".join(map(str, a)))))
    return shown


def test_connection_error_hides_details(monkeypatch, capsys):
    shown = _recorder(monkeypatch)

    def boom(*a, **k):
        raise httpx.ConnectError("boom /Users/x/y.py")

    monkeypatch.setattr(request_api.httpx, "post", boom)
    result = request_api.make_post_request("start-exercise", {})

    assert result == {}
    assert shown
    assert not any("boom" in s or "/Users" in s for s in shown)
    assert "boom" in capsys.readouterr().out


def test_bad_status_hides_details(monkeypatch, capsys):
    shown = _recorder(monkeypatch)
    monkeypatch.setattr(request_api.httpx, "post", lambda *a, **k: SimpleNamespace(status_code=403))
    result = request_api.make_post_request("start-exercise", {})

    assert result is None
    assert shown and not any("403" in s for s in shown)
    assert "403" in capsys.readouterr().out


def test_chat_with_tutor_sends_lesson(monkeypatch):
    sent = {}

    def fake_post(name, data, *a, **k):
        sent.clear()
        sent.update(data)
        return {"response": "ok"}

    monkeypatch.setattr(request_api, "make_post_request", fake_post)
    monkeypatch.setattr(request_api, "parse_llm_settings", lambda llm_type=None: (None, None))
    lesson = {"id": "L10", "topic": "INDEX + MATCH", "scope_note": "s"}
    assert request_api.chat_with_tutor([], {}, lesson=lesson) == "ok"
    assert sent["exercise_context"] == {"topic": "INDEX + MATCH", "scope_note": "s"}

    request_api.chat_with_tutor([], {})
    assert "exercise_context" not in sent


def _review(monkeypatch, post):
    shown = _recorder(monkeypatch)
    monkeypatch.setattr(request_api, "parse_llm_settings", lambda llm_type=None: (None, None))
    monkeypatch.setattr(request_api.httpx, "post", post)
    out = request_api.request_review_script({"steps": []}, [], {}, "ex1", timeout=5)
    assert not shown  # never shows "Could not reach the server" here
    return out


def test_request_review_script_timeout_and_error(monkeypatch):
    def timeout(*a, **k):
        raise httpx.ReadTimeout("slow")

    def boom(*a, **k):
        raise httpx.ConnectError("down")

    assert _review(monkeypatch, timeout) == (None, "timeout")
    assert _review(monkeypatch, boom) == (None, "error")
    assert _review(monkeypatch, lambda *a, **k: SimpleNamespace(status_code=500)) == (None, "error")
    bad = SimpleNamespace(status_code=200, json=lambda: {"nope": 1})
    assert _review(monkeypatch, lambda *a, **k: bad) == (None, "error")

    sent = {}
    script = {"slides": [{"step": 0, "kind": "answer", "actions": []}]}

    def ok(url, json=None, timeout=None):
        sent.update(url=url, json=json, timeout=timeout)
        return SimpleNamespace(status_code=200, json=lambda: {"script": script})

    assert _review(monkeypatch, ok) == (script, None)
    assert sent["url"].endswith("review-script") and sent["timeout"] == 5
    assert sent["json"]["exercise_id"] == "ex1" and sent["json"]["attempt"] == []
