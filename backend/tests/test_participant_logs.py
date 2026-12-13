"""Per-participant http.log and traces, opt-in through PARTICIPANT_LOGS_DIR. No network calls.

Run with: .venv/bin/python -m pytest --noconftest tests/test_participant_logs.py -q
"""

import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from utils import tracing  # noqa: E402
from utils.http_logging import install_request_logging  # noqa: E402
from utils.participant_logs import parse_participant  # noqa: E402
from utils.tracing import log_lifecycle, log_user_message  # noqa: E402


def _app():
    app = FastAPI()
    install_request_logging(app)

    @app.post("/x/{tag}")
    def x(tag: str):                      # sync, like the real endpoints (threadpool)
        log_lifecycle(f"ex-{tag}", "exercise_started")
        time.sleep(0.05)
        log_user_message(f"ex-{tag}", f"msg-{tag}", "general")
        return {"tag": tag}

    return app


@pytest.fixture
def shared(tmp_path, monkeypatch):
    """Shared http logger -> list of messages; shared TRACES_DIR -> tmp."""
    monkeypatch.setattr(tracing, "TRACES_DIR", tmp_path / "shared_traces")
    records = []
    h = logging.Handler()
    h.emit = lambda r: records.append(r.getMessage())
    lg = logging.getLogger("http")
    lg.handlers = [h]
    lg.propagate = False
    lg.setLevel(logging.DEBUG)
    return records, tmp_path / "shared_traces"


def test_parse_participant():
    assert parse_participant("921") == 921
    for v in (None, "", "0", "abc", "../9", "12345", "9 21", "-3"):
        assert parse_participant(v) is None


def test_no_env_no_header_keeps_shared_logs(shared, monkeypatch):
    monkeypatch.delenv("PARTICIPANT_LOGS_DIR", raising=False)
    TestClient(_app()).post("/x/a", json={})
    records, tdir = shared
    assert any(">>> POST /x/a" in m for m in records)
    assert "ex-a" in "".join(p.read_text() for p in tdir.glob("*.jsonl"))


def test_header_without_env_keeps_shared_logs(shared, monkeypatch, tmp_path):
    monkeypatch.delenv("PARTICIPANT_LOGS_DIR", raising=False)
    TestClient(_app()).post("/x/b", json={}, headers={"X-Participant-Id": "921"})
    records, tdir = shared
    assert any(">>> POST /x/b" in m for m in records)
    assert "ex-b" in "".join(p.read_text() for p in tdir.glob("*.jsonl"))
    assert not (tmp_path / "p921").exists()


def test_env_and_header_split(shared, monkeypatch, tmp_path):
    root = tmp_path / "tl"
    monkeypatch.setenv("PARTICIPANT_LOGS_DIR", str(root))
    TestClient(_app()).post("/x/c", json={}, headers={"X-Participant-Id": "921"})
    http = (root / "p921" / "backend" / "http.log").read_text()
    assert ">>> POST /x/c" in http and "<<< POST /x/c [200]" in http
    assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| ", http)
    traces = "".join(p.read_text() for p in (root / "p921" / "backend" / "traces").glob("traces_*.jsonl"))
    assert "ex-c" in traces and "msg-c" in traces
    records, tdir = shared
    assert not any("/x/c" in m for m in records) and not list(tdir.glob("*.jsonl"))


def test_env_without_header_keeps_shared_logs(shared, monkeypatch, tmp_path):
    monkeypatch.setenv("PARTICIPANT_LOGS_DIR", str(tmp_path / "tl"))
    TestClient(_app()).post("/x/d", json={}, headers={"X-Participant-Id": "abc"})
    records, _ = shared
    assert any("/x/d" in m for m in records) and not (tmp_path / "tl").exists()


def test_parallel_requests_do_not_mix(shared, monkeypatch, tmp_path):
    root = tmp_path / "tl"
    monkeypatch.setenv("PARTICIPANT_LOGS_DIR", str(root))
    c = TestClient(_app())
    jobs = [(pid, f"{pid}-{i}") for i in range(8) for pid in (921, 922, 923)]
    with ThreadPoolExecutor(12) as ex:
        list(ex.map(lambda j: c.post(f"/x/{j[1]}", json={}, headers={"X-Participant-Id": str(j[0])}), jobs))
    for pid in (921, 922, 923):
        d = root / f"p{pid}" / "backend"
        text = (d / "http.log").read_text() + "".join(p.read_text() for p in (d / "traces").glob("*.jsonl"))
        tags = set(re.findall(r"(?:/x/|ex-|msg-)(\d{3})-\d", text))
        assert tags == {str(pid)}
        assert text.count(f">>> POST /x/{pid}-") == 8
