#!/usr/bin/env python3
"""Tests for viewer.py. Run: python3 scripts/analysis/test_viewer.py (also runs under pytest)."""
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze  # noqa: E402
import viewer  # noqa: E402

HTTP_TEXT = """stray line one
stray line two
2001-01-01 10:00:00 | >>> POST /start-exercise
{
  "topic": "L1: SUM"
}
2001-01-01 10:00:30 | <<< POST /start-exercise [200] (30.2s)
{
  "exercise_id": "ex1"
}
2001-01-01 10:01:00 | >>> GET /docs
2001-01-01 10:01:00 | <<< GET /docs [200] (0.0s)
<html>not json</html>
2001-01-01 10:02:00 | >>> POST /chat-with-tutor
{"mode": "exercise", "n": 1}
2001-01-01 10:02:01 | >>> POST /chat-with-tutor
{"n": 2}
2001-01-01 10:02:04 | <<< POST /chat-with-tutor [200] (3.0s)
{"response": "second"}
2001-01-01 10:02:09 | <<< POST /chat-with-tutor [200] (9.0s)
{"response": "first"}
2001-01-01 10:03:00 | >>> POST /review-script
{"x": 1}
2001-01-01 10:03:10 | !!! POST /review-script failed (10.0s): boom
2001-01-01 10:04:00 | >>> POST /generate-document-quizzes
{"learning_session": "{'id': 'L2', 'title': 'COUNT'}"}
"""


def write(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def test_parse_http():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "http.log"
        write(p, HTTP_TEXT)
        warns = []
        calls = viewer.parse_http(p, warns)
    assert len(calls) == 6, [c["path"] for c in calls]
    se, docs, c1, c2, rv, qz = calls
    assert se["status"] == 200 and se["dur"] == 30.2 and se["req"] == {"topic": "L1: SUM"} and se["resp"] == {"exercise_id": "ex1"}
    assert se["t_ms"] == viewer.utc_ms("2001-01-01 10:00:00")
    assert docs["resp"] == "<html>not json</html>" and docs["method"] == "GET", docs
    # concurrent chats: each response goes to the request whose start fits its duration
    assert c1["req"]["n"] == 1 and c1["resp"] == {"response": "first"}, c1
    assert c2["req"]["n"] == 2 and c2["resp"] == {"response": "second"}, c2
    assert rv["status"] == "error" and rv["resp"] == "boom" and rv["dur"] == 10.0, rv
    assert qz["status"] is None and qz["resp"] is None, qz
    assert any("2 lines before the first" in w for w in warns), warns
    assert [c["id"] for c in calls] == ["h001", "h002", "h003", "h004", "h005", "h006"]


def rec(**kw):
    return json.dumps(kw)


def trace_lines():
    return "\n".join([
        rec(event="lifecycle", exercise_id="ex1", timestamp="2001-01-01T10:00:00+00:00", kind="exercise_started"),
        rec(event="trace_start", trace_id="g1", trace_type="exercise_generation", started_at="2001-01-01T10:00:00+00:00",
            metadata={"topic": "L2: COUNT"}, exercise_id="ex1"),
        rec(event="span", trace_id="g1", agent_name="ExercisePlanner", step_label="step_1_plan", duration_seconds=10.0,
            token_usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150, "reasoning_tokens": 20},
            success=True, error=None, input_messages=[{"role": "system", "content": "sys"}], thinking="think",
            raw_response="{}", parsed_output={"sheets": [{"name": "Log"}]}),
        rec(event="span", trace_id="g1", agent_name="QualityJudge", step_label="step_3_judge_Log_attempt_1",
            duration_seconds=4.0, token_usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            success=True, error=None, input_messages=[], thinking=None, raw_response="", parsed_output=None),
        rec(event="span", trace_id="g1", agent_name="QualityJudge", step_label="step_3_judge_Log_attempt_2",
            duration_seconds=3.0, token_usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            success=True, error=None, input_messages=[], thinking=None, raw_response="", parsed_output=None),
        rec(event="span", trace_id="g1", agent_name="OpeningMessageGenerator", step_label="step_4_opening_msg",
            duration_seconds=1.0, token_usage=None, success=True, error=None, input_messages=[], thinking=None,
            raw_response="hi", parsed_output="hi"),
        rec(event="trace_end", trace_id="g1", trace_type="exercise_generation", completed_at="2001-01-01T10:00:20+00:00",
            total_duration_seconds=20.0, total_tokens={"input_tokens": 120, "output_tokens": 60, "total_tokens": 180},
            success=True, error=None, exercise_id="ex1",
            quality={"quality_passed": True, "sheets": [{"name": "Log", "attempts": [
                {"attempt": 1, "passed": False, "reason": "blank cells", "fix_instruction": "fill"},
                {"attempt": 2, "passed": True, "reason": "ok"}]}]}),
        rec(event="user_message", exercise_id="ex1", timestamp="2001-01-01T10:01:00+00:00", content="help", mode="exercise"),
        rec(event="sheet_snapshot", exercise_id="ex1", timestamp="2001-01-01T10:01:00+00:00",
            cell_values={"sheet1": [["A", "B"], [1, None]]}),
        rec(event="trace_start", trace_id="c1", trace_type="exercise_chat", started_at="2001-01-01T10:01:00.500000+00:00",
            metadata={}, exercise_id="ex1"),
        rec(event="span", trace_id="c1", agent_name="AITutorChatbot", step_label="chat_exercise", duration_seconds=2.0,
            token_usage={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}, success=True, error=None,
            input_messages=[], thinking=None, raw_response="r", parsed_output="r"),
        # no trace_end for c1 -> not finished
        rec(event="span", trace_id="zz", agent_name="ExerciseReviewer", step_label="review_script", duration_seconds=5.0,
            token_usage=None, success=False, error="bad", input_messages=[], thinking=None, raw_response="",
            parsed_output=None),
        rec(event="trace_start", trace_id="f1", trace_type="exercise_generation", started_at="2001-01-01T10:05:00+00:00",
            metadata={"topic": "L3: IF"}, exercise_id="ex2"),
        rec(event="trace_end", trace_id="f1", trace_type="exercise_generation", completed_at="2001-01-01T10:05:30+00:00",
            total_duration_seconds=30.0, total_tokens=None, success=False, error="openpyxl missing", exercise_id="ex2"),
    ]) + "\n"


def test_load_traces():
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "traces_2001-01-01.jsonl", Path(d) / "traces_2001-01-02.jsonl"
        lines = trace_lines().splitlines()
        write(a, "\n".join(lines[:9]) + "\n")   # a trace can continue in the next day's file
        write(b, "\n".join(lines[9:]) + "\n")
        warns = []
        tr = viewer.load_traces([b, a], warns)
    by = {t["id"]: t for t in tr}
    assert set(by) == {"g1", "c1", "zz", "f1"}, list(by)
    g = by["g1"]
    assert [s["t0"] for s in g["spans"]] == [0, 10.0, 14.0, 17.0], g["spans"]
    assert g["other_s"] == 2.0 and g["dur"] == 20.0 and g["success"] is True, g
    assert g["tok"] == {"in": 120, "out": 60, "reas": 20, "total": 180}, g["tok"]
    assert g["lesson_topic"] == "L2", g
    j1, j2 = g["spans"][1], g["spans"][2]
    assert j1["failed_attempt"] is True and j1["judge_reason"] == "blank cells", j1
    assert j2["failed_attempt"] is False, j2
    assert g["judge"] == [{"sheet": "Log", "attempt": 1, "passed": False, "reason": "blank cells"},
                          {"sheet": "Log", "attempt": 2, "passed": True, "reason": "ok"}], g["judge"]
    assert g["spans"][3]["model"] == "gpt-5.4-mini-2026-03-17 (from config)", g["spans"][3]
    assert g["spans"][0]["model"] == "gpt-5.5-2026-04-23 (from config)"
    c = by["c1"]
    assert c["user_message"] == "help" and c["snapshot"] == {"sheets": {"sheet1": [["A", "B"], [1, None]]}}, c
    assert c["success"] is None and c["dur"] == 2.0, c   # not finished
    z = by["zz"]
    assert z["type"] == "orphan" and z["spans"][0]["error"] == "bad", z
    f = by["f1"]
    assert f["success"] is False and f["error"] == "openpyxl missing" and f["tok"] is None, f
    assert any("zz" in w for w in warns), warns


def e(t, typ, **kw):
    return {"type": typ, "t_ms": t, "ts": f"t{t}", **kw}


def test_norm_events():
    evs = [e(0, "page_opened"), e(10, "lesson_started", lesson="L1"), e(20, "cell_edit", lesson="L1"),
           e(25, "answer_requested", lesson="L1", step=0), e(26, "review_requested", lesson="L1", trigger="show_answer"),
           e(27, "review_requested", lesson="L1", trigger="finish"), e(30, "step_checked", lesson="L1", **{"try": 2}),
           e(40, "test_confirmed"), e(50, "test_item_result", lesson="L2"), e(60, "lesson_done", lesson="L1"),
           e(70, "weird_type", lesson="L1"), e(15, "chat_message", lesson=None)]
    out = viewer.norm_events(sorted(evs, key=lambda x: x["t_ms"]))
    by = {x["type"] + str(x.get("trigger", "")): x for x in out}
    assert by["page_opened"]["grp"] == "Pre"
    assert by["lesson_started"]["grp"] == "L1" and by["lesson_started"]["kind"] == "mile"
    assert by["chat_message"]["grp"] == "L1" and by["chat_message"]["kind"] == "chat"   # no lesson: current lesson
    assert by["answer_requested"]["kind"] == "hint" and by["answer_requested"]["show_answer"] is True
    assert by["review_requestedshow_answer"]["kind"] == "hint" and by["review_requestedshow_answer"]["show_answer"]
    assert by["review_requestedfinish"]["kind"] == "review"
    assert by["step_checked"]["practice"] is True and by["cell_edit"]["practice"] is False
    assert by["test_item_result"]["grp"] == "Final" and by["test_item_result"]["kind"] == "check"
    assert by["lesson_done"]["grp"] == "Final"   # after the test was confirmed
    assert by["weird_type"]["kind"] == "mile"
    assert [x["i"] for x in out] == list(range(len(out)))


def test_joins():
    t0 = viewer.utc_ms("2001-01-01 10:00:00")
    events = viewer.norm_events([
        e(t0 - 5000, "lesson_started", lesson="L1"),
        e(t0 + 31000, "exercise_ready", lesson="L1", exercise="ex1", steps=[]),
        e(t0 + 60000, "chat_message", lesson="L1", exercise="ex1", where="exercise", role="user", text="q"),
        e(t0 + 70000, "chat_message", lesson="L1", exercise="ex1", where="exercise", role="assistant", text="a"),
        e(t0 + 100000, "lesson_started", lesson="L2"),
        e(t0 + 200000, "chat_message", lesson="L2", where="floating", role="user", text="fq"),
        e(t0 + 210000, "chat_message", lesson="L2", where="floating", role="assistant", text="fa"),
        e(t0 + 300000, "lesson_started", lesson="L3"),
    ])
    traces = [
        {"id": "g1", "source": "trace", "type": "exercise_generation", "exercise_id": "ex1", "started_ms": t0 + 500,
         "dur": 30.0, "lesson_topic": "L1", "spans": [], "http": None},
        {"id": "c1", "source": "trace", "type": "exercise_chat", "exercise_id": "ex1", "started_ms": t0 + 60300,
         "dur": 9.0, "lesson_topic": None, "spans": [], "http": None},
    ]
    calls = [
        {"id": "h001", "t_ms": t0, "method": "POST", "path": "/start-exercise", "req": {}, "resp": {"exercise_id": "ex1"},
         "status": 200, "dur": 30.5},
        {"id": "h002", "t_ms": t0 + 60000, "method": "POST", "path": "/chat-with-tutor", "req": {"mode": "exercise"},
         "resp": {"response": "a"}, "status": 200, "dur": 9.0},
        {"id": "h003", "t_ms": t0 + 200000, "method": "POST", "path": "/chat-with-tutor", "req": {"messages": "x"},
         "resp": {"response": "fa"}, "status": 200, "dur": 8.0},
        {"id": "h004", "t_ms": t0 + 150000, "method": "POST", "path": "/integrate-learning-document",
         "req": {"learning_session": "{'id': 'L7', 'title': 'x'}"}, "resp": {"x": 1}, "status": 200, "dur": 4.0},
        {"id": "h005", "t_ms": t0 + 400000, "method": "POST", "path": "/review-script", "req": {}, "resp": None,
         "status": None, "dur": None},
        {"id": "h006", "t_ms": t0 + 401000, "method": "GET", "path": "/docs", "req": None, "resp": "x", "status": 200,
         "dur": 0.0},
    ]
    warns = []
    all_tr, http = viewer.join("p1", events, traces, calls, warns)
    by = {t["id"]: t for t in all_tr}
    assert by["g1"]["http"] == {"id": "h001", "status": 200, "dur": 30.5} and by["g1"]["lesson"] == "L1"
    assert by["c1"]["http"]["id"] == "h002" and by["c1"]["lesson"] == "L1"   # lesson from exercise_ready
    hb = {h["id"]: h for h in http}
    assert hb["h001"]["linked_trace"] == "g1" and "req" not in hb["h001"], hb["h001"]
    # unlinked POSTs become http traces; GET stays in http only
    assert set(by) == {"g1", "c1", "p1-h003", "p1-h004", "p1-h005"}, list(by)
    assert by["p1-h004"]["lesson"] == "L7"          # from learning_session
    assert by["p1-h003"]["lesson"] == "L2"          # time fallback
    assert by["p1-h005"]["lesson"] == "L3" and by["p1-h005"]["success"] is None
    assert by["p1-h003"]["source"] == "http" and by["p1-h003"]["tok"] is None
    assert by["p1-h003"]["spans"][0]["agent"] == "http.log"
    assert hb["h006"]["kind"] == "other" and hb["h006"]["linked_trace"] is None
    ev = {(x["type"], x.get("role"), x.get("where")): x for x in events}
    assert ev[("exercise_ready", None, None)]["trace"] == "g1"
    assert ev[("chat_message", "user", "exercise")]["trace"] == "c1"
    assert ev[("chat_message", "assistant", "exercise")]["trace"] == "c1"
    assert ev[("chat_message", "user", "floating")]["trace"] == "p1-h003"
    assert ev[("chat_message", "assistant", "floating")]["trace"] == "p1-h003"


def make_folder(root, name, events, traces_text=None, http_text=None):
    f = Path(root) / name
    write(f / "frontend" / "events.jsonl", "\n".join(json.dumps(x) for x in events) + "\n")
    if traces_text is not None:
        write(f / "backend" / "traces" / "traces_2001-01-01.jsonl", traces_text)
    if http_text is not None:
        write(f / "backend" / "http.log", http_text)
    return str(f)


def made_up_log(pid=3):
    base = {"participant_id": pid, "group": "A"}
    steps = [{"index": 0, "sheet": "S", "cells": ["A1"], "goal": "g", "formula": "=1", "hint": "h"},
             {"index": 1, "sheet": "S", "cells": ["B1"], "goal": "g2", "formula": "=2", "hint": "h2"}]
    x = lambda t, typ, **kw: {"type": typ, "ts": f"t{t}", "t_ms": t, **base, **kw}
    return [
        x(0, "lesson_started", lesson="L1", condition="Doing"),
        x(10, "exercise_ready", lesson="L1", condition="Doing", exercise="ex1", n_steps=2, steps=steps),
        x(20, "hint_requested", lesson="L1", condition="Doing", exercise="ex1", step=0),
        x(30, "step_solved", lesson="L1", condition="Doing", exercise="ex1", step=0),
        x(40, "step_checked", lesson="L1", condition="Doing", exercise="ex1", step=1, status="wrong_value", cells={"B1": "wrong_value"}),
        x(50, "step_solved", lesson="L1", condition="Doing", exercise="ex1", step=1),
        x(60, "lesson_done", lesson="L1", condition="Doing"),
        x(70, "lesson_started", lesson="L2", condition="Text"),
        x(80, "document_ready", lesson="L2", condition="Text", words=300),
        x(90, "quiz_answered", lesson="L2", condition="Text", correct=True, answer="a"),
        x(95, "quiz_answered", lesson="L2", condition="Text", correct=False, answer="b"),
        x(100, "lesson_done", lesson="L2", condition="Text"),
        x(200, "test_started"),
        x(300, "test_item_result", lesson="L2", condition="Text", item="i1", item_order=1, lesson_done=True, right=True, attempted=True),
        x(301, "test_item_result", lesson="L1", condition="Doing", item="i2", item_order=2, lesson_done=True, right=False, attempted=True),
        x(302, "test_submitted"),
    ]


def test_kpis_match_analyze():
    with tempfile.TemporaryDirectory() as d:
        f = make_folder(d, "p3", made_up_log())
        data = viewer.build([f])
        events = analyze.load(f)
    p = data["participants"][0]
    rows = analyze.per_steps(events, {})
    lessons = analyze.per_lessons(events, rows, "A", {})
    want = analyze.per_participant(events, rows, lessons)
    fin = analyze.final_scores(events, analyze.final_items(events, "A"))
    k = p["kpi"]
    assert (k["hint_alone_n"], k["hinted_n"]) == (want["hint_alone"], want["hinted_steps"]) == (1, 1), k
    assert k["minutes_doing"] == want["minutes_doing_total"] and k["minutes_text"] == want["minutes_text_total"], k
    assert (k["quiz_right"], k["quiz_n"]) == (want["quiz_right"], 2), k
    assert k["final_score"] == fin["final_score_0_4"] == 1 and k["final_items"] == 2, k
    assert k["llm_tokens"] == 0 and k["n_traces"] == 0, k
    l1 = next(l for l in p["lessons"] if l["id"] == "L1")
    assert l1["condition"] == "Doing" and l1["mistakes"] == 1, l1
    assert [s["outcome"] for s in l1["exercises"][0]["steps"]] == ["hint_alone", "no_hint_solved"], l1
    assert l1["exercises"][0]["steps"][0]["goal"] == "g" and l1["exercises"][0]["steps"][0]["formula"] == "=1"
    assert p["files"]["traces"] == 0 and p["files"]["http"] is False
    assert any("p3" in w and "http.log" in w for w in data["meta"]["warnings"]), data["meta"]["warnings"]
    html = viewer.render(data)
    assert "/*__DATA__*/" not in html and "fonts.googleapis" not in html


def test_folder_without_events_and_cut():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "p9"
        write(f / "backend" / "traces" / "traces_2001-01-01.jsonl", trace_lines())
        write(f / "backend" / "http.log", HTTP_TEXT)
        data = viewer.build([str(f)], max_chars=10)
    p = data["participants"][0]
    assert p["kpi"] is None and p["files"]["events"] is False and len(p["traces"]) > 0, p["files"]
    assert any("no events" in w for w in data["meta"]["warnings"]), data["meta"]["warnings"]
    big = [s for t in p["traces"] for s in t["spans"] for m in s["input"] if "[cut" in m["content"]]
    assert big or all(len(m["content"]) <= 10 for t in p["traces"] for s in t["spans"] for m in s["input"])
    assert viewer.cut("x" * 30, 10) == "x" * 10 + "\n[cut 20 chars]"


def test_build_has_replay_data():
    """Synthetic participant: the replay data is built into the page data."""
    t0 = viewer.utc_ms("2001-01-01 10:00:00")
    base = {"participant_id": 5, "group": "A", "lesson": "L1", "condition": "Doing"}
    steps = [{"index": 0, "sheet": "S", "cells": ["B2"], "goal": "Double", "formula": "=A2*2", "hint": "Multiply."}]
    x = lambda t, typ, **kw: {"type": typ, "ts": f"t{t}", "t_ms": t, **base, **kw}
    evs = [x(t0 - 5000, "lesson_started"),
           x(t0 + 31000, "exercise_ready", exercise="ex1", n_steps=1, steps=steps),
           x(t0 + 40000, "cell_edit", exercise="ex1", sheet="S", cell="B2", content="=A2*2", is_formula=True),
           x(t0 + 60200, "chat_message", exercise="ex1", where="exercise", role="user", text="ok?", shown_step=0)]
    resp = {"exercise_id": "ex1", "spreadsheet_data": {"sheets": [{"name": "S", "cells": {"A1": "n", "A2": 4}}]},
            "exercise_plan": {"scenario": "made up", "steps": [{"sheet": "S", "cells": ["B2"], "goal": "Double",
                                                                "formula": "=A2*2", "hint": "Multiply."}]},
            "tutor_message": "Hi."}
    raw = {"sheetOrder": ["s1"], "sheets": {"s1": {"name": "S", "cellData": {"0": {"0": {"v": "n"}},
                                                                            "1": {"0": {"v": 4}, "1": {"f": "=A2*2", "v": 8}}}}}}
    chat = {"mode": "exercise", "exercise_id": "ex1",
            "exercise_context": {"sheet_snapshot": {"raw_snapshot": raw}, "selection": {"sheetName": "S", "cellRef": "B2"}}}
    http = ("2001-01-01 10:00:00 | >>> POST /start-exercise\n{}\n"
            f"2001-01-01 10:00:30 | <<< POST /start-exercise [200] (30.0s)\n{json.dumps(resp)}\n"
            f"2001-01-01 10:01:00 | >>> POST /chat-with-tutor\n{json.dumps(chat)}\n"
            '2001-01-01 10:01:02 | <<< POST /chat-with-tutor [200] (2.0s)\n{"response": "yes"}\n')
    with tempfile.TemporaryDirectory() as d:
        f = make_folder(d, "p5", evs, http_text=http)
        data = viewer.build([f])
    p = data["participants"][0]
    lr = p["replay"]["lessons"]["L1"]
    assert lr["frames"] and p["replay"]["bytes"] > 0, p["replay"]
    assert lr["exercises"]["ex1"]["start_logged"] is True and lr["chat"][0]["text"] == "Hi."
    last = lr["frames"][-1]
    assert last["sel"] == {"sheet": "S", "cell": "B2", "approx": False}, last
    assert "/*__DATA__*/" not in viewer.render(data)


def synthetic_data(text="ok"):
    with tempfile.TemporaryDirectory() as d:
        evs = made_up_log(pid=7)
        evs.insert(3, {"type": "chat_message", "ts": "t25", "t_ms": 25, "participant_id": 7, "group": "A", "lesson": "L1",
                       "condition": "Doing", "exercise": "ex1", "where": "exercise", "role": "user", "text": text,
                       "shown_step": 0})
        return viewer.build([make_folder(d, "p7", evs)])


def test_render_inlines_replay_assets():
    html = viewer.render(synthetic_data())
    assert "/*__REPLAY_" not in html and "window.RV" in html and "Content-Security-Policy" in html
    assert 'id="d3"' in html


def test_build_has_test_titles():
    data = synthetic_data()
    assert set(data["test_items"]["l2_count_emails"]) == {"title", "task"}, data["test_items"]
    assert 'id="d4"' in viewer.render(data)


def test_render_escapes_and_no_urls():
    bad = '<img src=https://example.invalid/x.png> & "q" [a](https://example.invalid) ![i](https://example.invalid/i.png)'
    data = synthetic_data(bad)
    assert data["participants"][0]["replay"]["lessons"]["L1"]["chat"], "chat line should be in the replay data"
    html = viewer.render(data)
    assert "<img src=https" not in html and "\\u003cimg src=https" in html   # only as escaped JSON text
    # outside the data blob, no markup may point at a URL (inside it, log text is plain JSON string data)
    markup = re.sub(r'<script id="viewer-data" type="application/json">.*?</script>', "", html, flags=re.S)
    assert re.findall(r'(?:src|href)\s*=\s*["\']?https?:', markup) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("OK")
