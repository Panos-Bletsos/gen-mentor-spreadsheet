"""AppTest: Show answer / Finish start the tutor's review on the sheet.

The player (univer.js) is faked through streamlit_js_eval: snapshot keys return the live sheet plus the
queued review events, review_wait_ keys return "ended" once live["ended"] is set.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND))

from streamlit.testing.v1 import AppTest  # noqa: E402

import config  # noqa: E402
import streamlit_js_eval as sje  # noqa: E402
import utils.event_log as event_log  # noqa: E402
import utils.request_api as request_api  # noqa: E402
import utils.review_page as review_page  # noqa: E402
import utils.state as state  # noqa: E402
from tests.test_exercise_check import LESSON, PLAN, RIGHT, SHEET, WRONG  # noqa: E402


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    store, events = tmp_path / "data_store.json", tmp_path / "events.jsonl"
    monkeypatch.setattr(state, "_get_data_store_path", lambda: store)
    monkeypatch.setattr(event_log, "LOG_PATH", events)
    monkeypatch.setattr(config, "participant_id", 1)
    monkeypatch.setattr(config, "review_force_fallback", False)
    monkeypatch.chdir(FRONTEND)
    assert state._get_data_store_path() == store and event_log.LOG_PATH == events
    return store, events


def _fake(live):
    """One-render lag per new key; a key keeps its first value, as a real component does.

    live: {"cd": cellData, "rev": queued review events (taken once), "ended": bool, "snap": bool,
    "keys": every key seen}.
    """
    seen, cache = set(), {}

    def fake(**kw):
        key = kw["key"]
        live.setdefault("keys", []).append(key)
        if key not in seen:
            seen.add(key)
            return None
        if key.startswith("sheet_snapshot_"):
            if not live.get("snap", True):
                return None
            if key not in cache:
                rev, live["rev"] = live.get("rev") or [], []
                snap = {"sheets": {"s1": {"name": SHEET, "cellData": json.loads(json.dumps(live["cd"]))}}}
                cache[key] = json.dumps({"snapshot": snap, "selection": None, "edits": [],
                                         "review_events": rev, "drain": "d-" + key})
            return cache[key]
        if key.startswith("review_wait_"):
            return "ended" if live.get("ended") else None
        return None
    return fake


def _stub_request(monkeypatch, script=None, err="error", calls=None):
    def fake(*a, **kw):
        if calls is not None:
            calls.append((a, kw))
        return (script, None) if script is not None else (None, err)
    monkeypatch.setattr(request_api, "request_review_script", fake)


def _no_request(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("no review request expected")
    monkeypatch.setattr(request_api, "request_review_script", boom)


def _events(events):
    return [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []


def _types(ev):
    return [e["type"] for e in ev]


def _one(ev, kind):
    found = [e for e in ev if e["type"] == kind]
    assert len(found) == 1, (kind, _types(ev))
    return found[0]


def _btn(at, label):
    """"Show hint" matches the hint row's "Show hint for step N"."""
    return next((b for b in at.button if b.label == label or (label == "Show hint" and b.label.startswith("Show hint"))), None)


def _run(at, n=6):
    for _ in range(n):
        at.run()
        assert not at.exception, at.exception


def _app():
    return AppTest.from_file(str(FRONTEND / "pages" / "exercise.py"), default_timeout=30)


def _start(monkeypatch, live):
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live))
    at = _app()
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "exercising"
    at.session_state["exercise_plan"] = json.loads(json.dumps(PLAN))
    at.session_state["exercise_id"] = "ex-new"
    at.session_state["exercise_origin_session_id"] = "L1"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}
    _run(at, 2)
    return at


def _click(at, label, n=6):
    _btn(at, label).click().run()
    assert not at.exception, at.exception
    _run(at, n)


def _playing(monkeypatch, live, label="Show answer"):
    at = _start(monkeypatch, live)
    _click(at, label)
    assert at.session_state["review"]["state"] == "playing"
    return at


def _slides(*idx):
    return [{"type": "slide_viewed", "t_ms": 10**13 + i, "lesson": "L1", "exercise": "ex-new",
             "slide": i, "step": i, "kind": "answer", "replay": False} for i in idx]


def _completed():
    return {"type": "review_completed", "t_ms": 10**13 + 99, "lesson": "L1", "exercise": "ex-new", "replay": False}


GOOD_SCRIPT = {"slides": [
    {"step": i, "kind": "answer", "actions": [
        {"type": "select", "range": c},
        {"type": "caption", "text": "Here is the fix."},
        {"type": "type_formula", "cell": c, "text": f},
        {"type": "commit", "cell": c}]}
    for i, (c, f) in enumerate([("E2", "=SUM(C2:C7)"), ("E3", "=AVERAGE(C2:C7)"),
                                ("E4", "=MAX(C2:C7)"), ("E5", "=MIN(C2:C7)")])
]}


def test_show_answer_starts_review_with_fallback(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch, err="error")
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    ev = _events(events)
    rr = _one(ev, "review_requested")
    assert rr["trigger"] == "show_answer" and rr["try"] == 1
    snap = _one(ev, "attempt_snapshot")
    assert [s["status"] for s in snap["steps"]] == ["wrong_value"] * 3 + ["wrong_range"]
    assert _one(ev, "lesson_done")["via"] == "review"
    ready = _one(ev, "review_ready")
    assert ready["source"] == "fallback" and ready["fallback_reason"] == "error"
    kinds = [x["kind"] for x in ready["script"]["slides"]]
    assert kinds.count("answer") == 4 and "concept" in kinds and ready["n_slides"] == len(kinds)
    assert ready["wait_ms"] >= 0
    assert "answer_requested" not in _types(ev) and "finish_requested" not in _types(ev)
    t = _types(ev)
    assert t.index("review_requested") < t.index("attempt_snapshot") < t.index("review_ready")
    assert at.session_state["exercise_finished"] is True
    assert at.session_state["review"]["payload"]["slides"]
    for label in ("Check my work", "Show hint", "Show answer", "Finish Exercise"):
        assert _btn(at, label).disabled, label
    assert at.chat_input[0].disabled
    assert any(c.value == "Buttons are paused while the tutor explains." for c in at.caption)
    assert any(k.startswith("review_start_ex-new_1_0") for k in live["keys"])
    assert any(k.startswith("review_wait_ex-new_1_0") for k in live["keys"])
    # The step pills, arrows and fold buttons are paused with the rest.
    for key in ("pill_0", "pill_1", "step_next", "fold_step_btn", "fold_scenario_btn"):
        assert next(b for b in at.button if b.key == key).disabled, key


def test_edit_just_before_click_checked_with_trigger_review(sandbox, monkeypatch):
    """step_checked logs changes only; a change seen in the locked snapshot gets trigger "review"."""
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _start(monkeypatch, live)
    live["cd"] = {k: v for k, v in WRONG.items() if k != "1"}   # E2 cleared, then Show answer at once
    _click(at, "Show answer")
    ev = _events(events)
    rev = [e for e in ev if e["type"] == "step_checked" and e["trigger"] == "review"]
    assert [(e["step"], e["status"]) for e in rev] == [(0, "empty")]
    t = _types(ev)
    assert t.index("review_requested") < ev.index(rev[0]) < t.index("attempt_snapshot")
    assert [s["status"] for s in _one(ev, "attempt_snapshot")["steps"]] == ["empty", "wrong_value", "wrong_value", "wrong_range"]


def test_show_answer_needs_no_hint(sandbox, monkeypatch):
    at = _start(monkeypatch, {"cd": WRONG})
    b = _btn(at, "Show answer")
    assert not b.disabled and b.help == "Ends the exercise. The tutor explains every step on the sheet."
    assert _btn(at, "Finish Exercise").help == b.help


def test_finish_starts_same_review_and_makes_no_chat_call(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch, err="timeout")

    def no_chat(*a, **kw):
        raise AssertionError("Finish must not call the chat")
    monkeypatch.setattr(request_api, "chat_with_tutor_exercise", no_chat)
    at = _playing(monkeypatch, {"cd": WRONG}, label="Finish Exercise")
    ev = _events(events)
    assert _one(ev, "review_requested")["trigger"] == "finish"
    assert _one(ev, "review_ready")["fallback_reason"] == "timeout"
    assert "finish_requested" not in _types(ev) and "chat_message" not in _types(ev)
    assert at.session_state["lessons_done"]["L1"] is True


def test_valid_llm_script_is_used(sandbox, monkeypatch):
    _, events = sandbox
    calls = []
    _stub_request(monkeypatch, script=GOOD_SCRIPT, calls=calls)
    at = _playing(monkeypatch, {"cd": WRONG})
    ready = _one(_events(events), "review_ready")
    assert ready["source"] == "llm" and ready["fallback_reason"] is None and ready["n_slides"] == 4
    assert at.session_state["review"]["source"] == "llm"
    (plan, attempt, preview, ex_id), kw = calls[0]
    assert plan["steps"] and plan["expected_values"] and ex_id == "ex-new"
    assert len(attempt) == 4 and preview == {SHEET: {"A1": "Date", "C1": "Attendees", "C2": 24}}


def test_invalid_llm_script_falls_back(sandbox, monkeypatch):
    _, events = sandbox
    bad = {"slides": GOOD_SCRIPT["slides"][:2]}
    _stub_request(monkeypatch, script=bad)
    _playing(monkeypatch, {"cd": WRONG})
    ready = _one(_events(events), "review_ready")
    assert ready["source"] == "fallback" and ready["fallback_reason"].startswith("invalid: ")


def test_forced_fallback_skips_request(sandbox, monkeypatch):
    _, events = sandbox
    monkeypatch.setattr(config, "review_force_fallback", True)
    _no_request(monkeypatch)
    _playing(monkeypatch, {"cd": WRONG})
    ready = _one(_events(events), "review_ready")
    assert ready["source"] == "fallback" and ready["fallback_reason"] == "forced"


def test_solved_step_counts_as_correct(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    _playing(monkeypatch, {"cd": dict(WRONG, **{"1": RIGHT["1"]})})
    ev = _events(events)
    assert [s["status"] for s in _one(ev, "attempt_snapshot")["steps"]][0] == "correct"
    assert _one(ev, "review_ready")["script"]["slides"][0]["kind"] == "good"


def test_no_step_solved_after_review_requested(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    live["cd"] = RIGHT
    for _ in range(3):
        at.session_state["_snapshot_nonce"] += 1   # fresh live values with the tutor's formulas
        _run(at, 2)
    t = _types(_events(events))
    assert "step_solved" not in t[t.index("review_requested"):]


def test_review_end_logs_completed_and_unlocks_panel(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    live["rev"] = _slides(0, 1, 2, 3) + [_completed()]
    live["ended"] = True
    _run(at, 6)
    ev = _events(events)
    done = _one(ev, "review_completed")
    assert done["watch_ms"] >= 0 and done["t_ms"] == 10**13 + 99
    assert [e["slide"] for e in ev if e["type"] == "slide_viewed"] == [0, 1, 2, 3]
    assert at.session_state["review"]["state"] == "done"
    assert at.session_state["review"]["last_slide"] == 3
    assert not at.chat_input[0].disabled
    for label in ("Check my work", "Show hint", "Show answer", "Finish Exercise"):
        assert _btn(at, label).disabled, label


def test_reload_mid_review_jumps_to_end(sandbox, monkeypatch):
    store, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    _playing(monkeypatch, live)
    live2 = {"cd": RIGHT, "rev": _slides(0, 1)}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live2))
    at2 = _app()                                   # a fresh session on the same store
    _run(at2, 6)
    ev = _events(events)
    ab = _one(ev, "review_abandoned")
    assert ab["reason"] == "reload" and ab["last_slide"] == 1
    t = _types(ev)
    assert t.index("slide_viewed") < t.index("review_abandoned")
    assert at2.session_state["review"]["state"] == "done"
    assert any(k.startswith("review_jump_ex-new_1") for k in live2["keys"])
    assert not any(k.startswith("review_start_") for k in live2["keys"])
    assert json.loads(store.read_text())["review"]["state"] == "done"


def test_reload_after_review_ended_logs_no_abandon(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    _playing(monkeypatch, {"cd": WRONG})
    live2 = {"cd": RIGHT, "rev": _slides(0, 1, 2, 3) + [_completed()]}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live2))
    at2 = _app()
    _run(at2, 6)
    ev = _events(events)
    assert "review_abandoned" not in _types(ev)
    _one(ev, "review_completed")
    assert at2.session_state["review"]["state"] == "done"


def test_reload_while_preparing_plays_fallback(sandbox, monkeypatch):
    store, events = sandbox
    live = {"cd": WRONG}
    at = _start(monkeypatch, live)
    # The browser reloads while the request runs: keep the store as it was during the request.
    import utils.review_page as review_page
    during = []

    def slow(*a, **kw):
        during.append(store.read_text())
        return None, "error"
    monkeypatch.setattr(request_api, "request_review_script", slow)
    _click(at, "Show answer")
    store.write_text(during[0])
    saved = json.loads(store.read_text())
    assert saved["review"]["state"] == "preparing" and saved["review"]["attempt"]
    assert saved["exercise_finished"] is True
    events.write_text("".join(l + "\n" for l in events.read_text().splitlines()
                              if json.loads(l)["type"] != "review_ready"))
    _no_request(monkeypatch)
    live2 = {"cd": WRONG}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live2))
    at2 = _app()
    _run(at2, 6)
    ev = _events(events)
    ready = _one(ev, "review_ready")
    assert ready["source"] == "fallback" and ready["fallback_reason"] == "reload"
    assert len([e for e in ev if e["type"] == "attempt_snapshot"]) == 1
    assert at2.session_state["review"]["state"] == "playing"
    assert any(k.startswith("review_start_") for k in live2["keys"])
    assert review_page.review_state  # module stays importable


def test_review_starts_without_fresh_snapshot(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _start(monkeypatch, live)
    live["snap"] = False                          # the iframe never answers after the click
    _click(at, "Show answer", n=8)
    ev = _events(events)
    _one(ev, "review_ready")
    assert at.session_state["review"]["state"] == "playing"
    assert len(_one(ev, "attempt_snapshot")["steps"]) == 4


def test_leave_during_review_logs_abandoned(sandbox, monkeypatch):
    store, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    live["rev"] = _slides(0, 1, 2)
    next(b for b in at.button if b.key == "back_to_lessons").click().run()
    for _ in range(4):
        at.run()                                  # switch_page cannot resolve under AppTest
    ev = _events(events)
    ab = _one(ev, "review_abandoned")
    assert ab["reason"] == "leave" and ab["last_slide"] == 2
    assert "leave_prompt_shown" not in _types(ev)
    assert _types(ev).count("lesson_done") == 1
    assert at.session_state["_pending_tutor_action"] is None


def test_tutor_writes_not_logged_as_cell_edit(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    live["rev"] = _slides(0, 1, 2, 3) + [_completed()]
    live["ended"] = True
    _run(at, 6)
    t = _types(_events(events))
    assert "cell_edit" not in t[t.index("review_ready"):t.index("review_completed")]


def test_iframe_html_never_changes_during_review(sandbox, monkeypatch):
    import streamlit.components.v1 as components
    htmls = []
    monkeypatch.setattr(components, "html", lambda html, **kw: htmls.append(html))
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _playing(monkeypatch, live)
    live["rev"] = _slides(0, 1, 2, 3) + [_completed()]
    live["ended"] = True
    _run(at, 6)
    assert at.session_state["review"]["state"] == "done"
    assert htmls and len(set(htmls)) == 1


# --- After the review ---

def _done(monkeypatch, live):
    at = _playing(monkeypatch, live)
    live["rev"] = _slides(0, 1, 2, 3) + [_completed()]
    live["ended"] = True
    _run(at, 6)
    assert at.session_state["review"]["state"] == "done"
    return at


def test_chat_after_review_has_no_guard(sandbox, monkeypatch):
    _stub_request(monkeypatch)
    calls = []

    def chat(*a, **kw):
        calls.append(kw)
        return {"response": "Sure.", "tool_calls": []}
    monkeypatch.setattr(request_api, "chat_with_tutor_exercise", chat)
    at = _done(monkeypatch, {"cd": RIGHT})
    at.chat_input[0].set_value("Why SUM?").run()
    _run(at, 4)
    ctx = calls[0]["exercise_context"]
    assert ctx["forbidden_formula"] == "" and ctx["review_done"] is True and ctx["current_step"] is None


def test_chat_before_review_keeps_guard(sandbox, monkeypatch):
    calls = []
    monkeypatch.setattr(request_api, "chat_with_tutor_exercise",
                        lambda *a, **kw: calls.append(kw) or {"response": "Hm.", "tool_calls": []})
    at = _start(monkeypatch, {"cd": WRONG})
    at.chat_input[0].set_value("Help").run()
    _run(at, 4)
    ctx = calls[0]["exercise_context"]
    assert ctx["forbidden_formula"] and "review_done" not in ctx


def test_after_review_buttons_hidden_for_study(sandbox, monkeypatch):
    """Study default: no "Try a new exercise" / "Replay review" after the review; "← Lessons" stays."""
    _stub_request(monkeypatch)
    at = _done(monkeypatch, {"cd": RIGHT})
    assert at.session_state["review"]["state"] == "done"
    assert _btn(at, "Try a new exercise") is None and _btn(at, "Replay review") is None
    assert not _btn(at, "← Lessons").disabled
    assert any(c.value == "Exercise finished. Use ← Lessons to go on." for c in at.caption)


def test_after_review_buttons_only_when_done(sandbox, monkeypatch):
    monkeypatch.setattr(review_page, "SHOW_AFTER_REVIEW_BUTTONS", True)
    _stub_request(monkeypatch)
    live = {"cd": WRONG}
    at = _start(monkeypatch, live)
    assert _btn(at, "Try a new exercise") is None and _btn(at, "Replay review") is None
    _click(at, "Show answer")
    assert _btn(at, "Try a new exercise") is None and _btn(at, "Replay review") is None
    live["rev"] = _slides(0, 1, 2, 3) + [_completed()]
    live["ended"] = True
    _run(at, 6)
    assert not _btn(at, "Try a new exercise").disabled and not _btn(at, "Replay review").disabled


def test_try_new_exercise_numbers_tries(sandbox, monkeypatch):
    monkeypatch.setattr(review_page, "SHOW_AFTER_REVIEW_BUTTONS", True)
    _, events = sandbox
    _stub_request(monkeypatch)
    new = dict(json.loads(json.dumps(PLAN)), exercise_id="ex-2", tutor_message="hi",
               quality_summary={"quality_passed": True})
    monkeypatch.setattr(request_api, "start_exercise", lambda **kw: json.loads(json.dumps(new)))
    at = _done(monkeypatch, {"cd": RIGHT})
    at.session_state["active_highlights"] = [{"sheet": SHEET, "ranges": ["E2"]}]
    _click(at, "Try a new exercise")
    ev = _events(events)
    req = _one(ev, "new_exercise_requested")
    assert req["reason"] == "retry" and req["try"] == 1 and req["old_exercise"] == "ex-new"
    assert _one(ev, "exercise_ready")["try"] == 2
    assert at.session_state["exercise_id"] == "ex-2" and at.session_state["exercise_try"] == 2
    assert at.session_state["review"] is None and at.session_state["exercise_finished"] is False
    assert at.session_state["active_highlights"] is None
    assert at.session_state["lessons_done"]["L1"] is True
    assert _types(ev).count("lesson_done") == 1
    assert not _btn(at, "Show answer").disabled and not at.chat_input[0].disabled
    # The old exercise's player calls are not mounted again on the new sheet.
    assert not any(k.startswith("review_") and "ex-new" in k for k in at.session_state["_review_mounts"])
    # The second try's review uses try 2 in its keys and logs, and no second lesson_done.
    live = {"cd": WRONG}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live))
    _click(at, "Show answer")
    assert any(k.startswith("review_start_ex-2_2_0") for k in live["keys"])
    ev = _events(events)
    assert [e["try"] for e in ev if e["type"] == "review_requested"] == [1, 2]
    assert _types(ev).count("lesson_done") == 1


def test_replay_review_mounts_new_keys(sandbox, monkeypatch):
    monkeypatch.setattr(review_page, "SHOW_AFTER_REVIEW_BUTTONS", True)
    _, events = sandbox
    _stub_request(monkeypatch)
    live = {"cd": RIGHT}
    at = _done(monkeypatch, live)
    live["ended"] = False
    _click(at, "Replay review")
    ev = _events(events)
    _one(ev, "review_replay_requested")
    rv = at.session_state["review"]
    assert rv["state"] == "playing" and rv["replays"] == 1 and rv["payload"]["replay"] is True
    assert any(k.startswith("review_start_ex-new_1_1") for k in live["keys"])
    for label in ("Check my work", "Show answer", "Finish Exercise"):
        assert _btn(at, label).disabled, label
    assert _btn(at, "Show hint") is None          # every step is solved: no hint row
    assert _btn(at, "Try a new exercise") is None and at.chat_input[0].disabled
    live["rev"] = [_completed()]
    live["ended"] = True
    _run(at, 6)
    assert at.session_state["review"]["state"] == "done"
    assert _types(_events(events)).count("review_completed") == 2


def test_open_new_lesson_after_review_mounts_no_old_player_calls(sandbox, monkeypatch):
    """Bug: the old review replayed on the next lesson's sheet. _open_lesson applies EXERCISE_RESET,
    which must drop the old _review_mounts."""
    _stub_request(monkeypatch)
    new = dict(json.loads(json.dumps(PLAN)), exercise_id="ex-L2", tutor_message="hi",
               quality_summary={"quality_passed": True})
    monkeypatch.setattr(request_api, "start_exercise", lambda **kw: json.loads(json.dumps(new)))
    at = _done(monkeypatch, {"cd": RIGHT})
    assert any(k.startswith("review_start_") for k, _ in at.session_state["_review_mounts"])
    # What learning_path._open_lesson does for a new Doing lesson (switch_page cannot run here).
    for k, v in copy.deepcopy(state.EXERCISE_RESET).items():
        at.session_state[k] = v
    at.session_state["current_lesson"] = dict(LESSON, id="L2", number=2)
    at.session_state["exercise_origin_session_id"] = "L2"
    at.session_state["exercise_phase"] = "loading"
    live = {"cd": WRONG}
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake(live))
    _run(at, 6)
    assert at.session_state["exercise_id"] == "ex-L2"
    assert at.session_state["_review_mounts"] == []
    assert not any(k.startswith("review_") for k in live["keys"]), live["keys"]
    # The reset copies the list: the module constant is never filled by a run.
    assert state.EXERCISE_RESET["_review_mounts"] == []


# --- Leave prompt on "← Lessons" ---

def _back(at, n=4):
    """Click "← Lessons". switch_page cannot resolve under AppTest: that is the only error allowed."""
    next(b for b in at.button if b.key == "back_to_lessons").click().run()
    for _ in range(n):
        assert all("Could not find page" in str(e.stack_trace) for e in at.exception), at.exception
        at.run()


def _fake_dialog(monkeypatch, answer):
    """AppTest 1.40 has no dialog support: the dialog's button calls the handler directly."""
    import streamlit as st
    import utils.review_page as review_page
    monkeypatch.setattr(review_page, "leave_dialog", lambda: review_page.answer_leave_prompt(
        answer, st.session_state.get("_snapshot_nonce", 0)))


def test_leave_prompt_no_marks_lesson_done(sandbox, monkeypatch):
    _, events = sandbox
    _no_request(monkeypatch)
    _fake_dialog(monkeypatch, "no")
    at = _start(monkeypatch, {"cd": WRONG})
    _back(at)
    ev = _events(events)
    assert _types(ev).count("leave_prompt_shown") == 1
    assert _one(ev, "leave_prompt_answered")["answer"] == "no"
    assert _one(ev, "lesson_done")["via"] == "leave"
    assert at.session_state["lessons_done"]["L1"] is True
    assert "review_requested" not in _types(ev) and "review" not in at.session_state
    assert at.session_state["_pending_tutor_action"] is None   # the leave action ran (switch_page)


def test_leave_prompt_yes_starts_review(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    _fake_dialog(monkeypatch, "yes")
    at = _start(monkeypatch, {"cd": WRONG})
    _back(at)
    ev = _events(events)
    assert _one(ev, "leave_prompt_answered")["answer"] == "yes"
    assert _one(ev, "review_requested")["trigger"] == "leave_prompt"
    assert _one(ev, "lesson_done")["via"] == "review"
    assert at.session_state["review"]["state"] == "playing"


def test_no_prompt_after_review_or_while_loading(sandbox, monkeypatch):
    _, events = sandbox
    _stub_request(monkeypatch)
    # After the review (done): leave at once, no prompt, still one lesson_done.
    at = _done(monkeypatch, {"cd": RIGHT})
    _back(at)
    ev = _events(events)
    assert "leave_prompt_shown" not in _types(ev) and _types(ev).count("lesson_done") == 1
    # Loading phase: no prompt and no lesson_done.
    events.unlink(missing_ok=True)
    monkeypatch.setattr(sje, "streamlit_js_eval", _fake({"cd": WRONG}))
    monkeypatch.setattr(request_api, "start_exercise", lambda **kw: None)
    at = _app()
    at.session_state["current_lesson"] = dict(LESSON)
    at.session_state["exercise_phase"] = "loading"
    at.session_state["exercise_messages"] = []
    at.session_state["lessons_done"] = {}
    _run(at, 1)
    _back(at, 1)
    ev = _events(events)
    assert "leave_prompt_shown" not in _types(ev) and "lesson_done" not in _types(ev)
    assert at.session_state["lessons_done"] == {}
    # A retry (exercise_try set, no review yet): no prompt.
    events.unlink(missing_ok=True)
    at = _start(monkeypatch, {"cd": WRONG})
    at.session_state["exercise_try"] = 2
    at.session_state["lessons_done"] = {"L1": True}
    _back(at)
    ev = _events(events)
    assert "leave_prompt_shown" not in _types(ev) and "lesson_done" not in _types(ev)


def test_real_leave_dialog_opens_and_stays(sandbox, monkeypatch):
    """The real st.dialog: the click logs leave_prompt_shown and the student stays (no answer yet)."""
    _, events = sandbox
    _no_request(monkeypatch)
    at = _start(monkeypatch, {"cd": WRONG})
    next(b for b in at.button if b.key == "back_to_lessons").click().run()
    assert not at.exception, at.exception
    _run(at, 2)
    ev = _events(events)
    assert _types(ev).count("leave_prompt_shown") == 1
    assert "leave_prompt_answered" not in _types(ev) and "lesson_done" not in _types(ev)
    assert at.session_state["exercise_phase"] == "exercising"
