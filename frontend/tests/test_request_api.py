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
