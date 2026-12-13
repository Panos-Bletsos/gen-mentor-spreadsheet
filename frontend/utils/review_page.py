"""Streamlit side of the tutor's review on the sheet (Show answer / Finish -> review).

The player lives in assets/univer/univer.js. It is driven only through streamlit_js_eval calls
(never by changing the iframe HTML):
  lockForReview()          -> Promise, from the snapshot JS while a review is preparing or playing
  takeReviewEvents()       -> list, drained with every snapshot
  startReview(payload)     -> true once started (polled, like showHintMarks)
  reviewEvents()           -> Promise resolving "ended" after Next on the last slide
  jumpToReviewEnd(payload) -> true once done (polled), after a reload mid-review
  startReview and jumpToReviewEnd also remove a hint box still on the sheet.

st.session_state["review"] (persisted):
  {"state": "preparing" | "playing" | "done", "trigger", "t_click" (ms; reset by Replay review),
   "attempt", "payload", "source", "last_slide", "replays"}
"_review_mounts" is session-only: its absence means a fresh browser session (a reload).
"""
from __future__ import annotations

import copy
import json
import time

import streamlit as st
import streamlit_js_eval as sje

import config
import utils.request_api as request_api
from utils.event_log import log_event, review_events_to_log
from utils.review_script import build_attempt, fallback_script, player_payload, validate_script
from utils.sheet_data_parser import a1_to_rowcol, build_univer_multi_sheet_workbook
from utils.state import EXERCISE_RESET, mark_lesson_done, save_persistent_state

PREPARING_TEXT = "The tutor is preparing your review..."
PAUSED_TEXT = "Buttons are paused while the tutor explains."

# Polls because after a browser reload Univer loads after this component (showHintMarks is called the same way).
_CALL_JS = """(function () { var arg = __ARG__, n = 0; var t = setInterval(function () {
  var fs = window.parent.document.querySelectorAll('iframe');
  for (var i = 0; i < fs.length; i++) { try { var w = fs[i].contentWindow;
    if (w && typeof w.__FN__ === 'function' && w.__FN__(arg)) { clearInterval(t); return; } } catch (e) {} }
  if (++n > 120) clearInterval(t); }, 500); return null; })()"""

# Resolves with reviewEvents()'s value ("ended"); streamlit_js_eval waits for a returned Promise.
_WAIT_JS = """new Promise(function (resolve) { var t = setInterval(function () {
  var fs = window.parent.document.querySelectorAll('iframe');
  for (var i = 0; i < fs.length; i++) { try { var w = fs[i].contentWindow;
    if (w && typeof w.reviewEvents === 'function') { clearInterval(t); w.reviewEvents().then(resolve); return; } } catch (e) {} }
  }, 500); })"""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _call_js(fn: str, arg) -> str:
    return _CALL_JS.replace("__FN__", fn).replace("__ARG__", json.dumps(arg))


def review_state() -> str | None:
    rv = st.session_state.get("review")
    return rv.get("state") if rv else None


def _bump_nonce() -> None:
    st.session_state["_snapshot_nonce"] = st.session_state.get("_snapshot_nonce", 0) + 1
    st.session_state["_snapshot_wait_count"] = 0


def start_review(trigger: str, nonce: int) -> None:
    """Show answer, Finish (and later the leave prompt's Yes): end the exercise and start the review."""
    ss = st.session_state
    if ss.get("exercise_try") is None:
        ss["exercise_try"] = 1
    ss["review"] = {"state": "preparing", "trigger": trigger, "t_click": _now_ms(), "attempt": None,
                    "payload": None, "source": None, "last_slide": None, "replays": 0}
    log_event("review_requested", trigger=trigger)
    lesson = ss.get("current_lesson")
    if lesson:
        mark_lesson_done(lesson["id"], via="review")
    ss["_check_feedback"] = None
    ss["active_highlights"] = None  # a reload must not draw the old hint box over the review
    ss["_pending_tutor_action"] = {"type": "review"}
    ss["_snapshot_nonce"] = nonce + 1  # the new snapshot locks the sheet and commits an open edit
    ss["_snapshot_wait_count"] = 0
    save_persistent_state()
    st.rerun()


def _workbook_info(result: dict) -> tuple[dict, str]:
    """(sheet_sizes in workbook order, first sheet name)."""
    sheets = (result.get("spreadsheet_data") or {}).get("sheets") or []
    wb = build_univer_multi_sheet_workbook(sheets, workbook_name="Exercise") if sheets else {}
    sizes = {}
    for sid in wb.get("sheetOrder") or []:
        s = wb["sheets"][sid]
        sizes[s["name"]] = (s["rowCount"], s["columnCount"])
    return sizes, next(iter(sizes), "")


def _sheet_preview(result: dict) -> dict:
    """Per sheet: the header row and the first 5 data rows, as {A1: value}."""
    out = {}
    for sheet in (result.get("spreadsheet_data") or {}).get("sheets") or []:
        cells = {}
        for a1, v in (sheet.get("cells") or {}).items():
            try:
                if a1_to_rowcol(a1)[0] <= 5:
                    cells[a1] = v
            except Exception:
                continue
        out[sheet.get("name", "")] = cells
    return out


def _save_attempt(plan: dict, result: dict) -> list:
    """Build and log the locked attempt and close the exercise, before any tutor write."""
    ss = st.session_state
    _, first = _workbook_info(result)
    raw = (ss.get("_last_sheet_snapshot") or {}).get("raw_snapshot") or {}
    attempt = build_attempt(plan.get("steps", []), raw, result.get("expected_values") or {},
                            ss.get("solved_steps") or [], first)
    ss["review"]["attempt"] = attempt
    log_event("attempt_snapshot", steps=attempt)
    ss["exercise_finished"] = True  # _run_step_check skips closed exercises: tutor writes never count
    save_persistent_state()
    return attempt


def prepare_review(plan: dict, result: dict, reload: bool = False) -> None:
    """Pending action "review": attempt, script (LLM or plain), payload; state -> playing.

    reload=True (a browser reload while preparing): no LLM call, the plain script, reason "reload".
    """
    ss = st.session_state
    rv = ss.get("review")
    if not rv or rv.get("state") != "preparing":
        return
    attempt = rv.get("attempt") or _save_attempt(plan, result)
    steps = plan.get("steps", [])
    sizes, first = _workbook_info(result)
    script, reason = None, None
    if reload:
        reason = "reload"
    elif config.review_force_fallback:
        reason = "forced"
    else:
        script, reason = request_api.request_review_script(
            dict(plan, expected_values=result.get("expected_values") or {}), attempt,
            _sheet_preview(result), ss.get("exercise_id"))
        if script is not None:
            errors = validate_script(script, attempt, sizes)
            if errors:
                script, reason = None, f"invalid: {errors[0]}"
    source = "llm" if script is not None else "fallback"
    if script is None:
        script = fallback_script(steps, attempt)
    payload = player_payload(script, attempt, sizes, first)
    # Stored before any other st.* call: a rerun requested during the request cannot lose it.
    rv.update(state="playing", payload=payload, source=source)
    ss["_pending_tutor_action"] = None
    ss["_snapshot_wait_count"] = 0
    log_event("review_ready", wait_ms=_now_ms() - rv["t_click"], source=source, fallback_reason=reason,
              n_slides=len(payload["slides"]), script=script)
    save_persistent_state()


def handle_review_drain(review_events: list) -> None:
    """Log the player's queued events (once per drain) and keep the last slide seen."""
    rv = st.session_state.get("review")
    for kind, fields in review_events_to_log(review_events):
        if rv:
            if kind == "slide_viewed":
                rv["last_slide"] = fields.get("slide")
            elif kind == "review_completed":
                fields["watch_ms"] = fields["t_ms"] - rv["t_click"]
                if rv.get("state") == "playing":
                    rv["state"] = "done"  # ended just before a reload: nothing to jump over
        log_event(kind, **fields)
    if review_events:
        save_persistent_state()


def _suffix() -> str:
    ss = st.session_state
    return f"{ss.get('exercise_id')}_{ss.get('exercise_try') or 1}"


def mount_review_js() -> None:
    """Every run, after the iframe: mount the player calls and react to the end of the review."""
    ss = st.session_state
    mounts = ss.setdefault("_review_mounts", [])
    rv = ss.get("review")
    wait_key = None
    playing = rv is not None and rv.get("state") == "playing" \
        and (ss.get("_pending_tutor_action") or {}).get("type") != "review_reload"
    if playing:
        sfx = f"{_suffix()}_{rv.get('replays', 0)}"
        start_key, wait_key = f"review_start_{sfx}", f"review_wait_{sfx}"
        if not any(k == start_key for k, _ in mounts):
            mounts.append((start_key, _call_js("startReview", rv["payload"])))
            mounts.append((wait_key, _WAIT_JS))
    ended = False
    # Every pair on every run: a component never unmounts before its JS has run.
    for key, js in mounts:
        value = sje.streamlit_js_eval(js_expressions=js, key=key)
        if key == wait_key and value == "ended":
            ended = True
    if ended:
        rv["state"] = "done"
        _bump_nonce()  # the next snapshot is unlocked and drains review_completed
        save_persistent_state()
        st.rerun()


def check_review_reload(nonce: int) -> None:
    """Every run, before the layout. A fresh session with a review under way is a browser reload."""
    ss = st.session_state
    fresh = "_review_mounts" not in ss
    ss.setdefault("_review_mounts", [])
    state = review_state()
    if not fresh or state not in ("preparing", "playing"):
        return
    if state == "playing":
        ss["_pending_tutor_action"] = {"type": "review_reload"}  # waits for a live snapshot (drains slides)
    else:
        ss["_pending_tutor_action"] = {"type": "review", "reload": True}
    ss["_snapshot_wait_count"] = 0


def jump_after_reload() -> None:
    """Pending action "review_reload": the review counts as seen; skip to its end."""
    ss = st.session_state
    rv = ss.get("review")
    if rv and rv.get("state") == "playing":
        log_event("review_abandoned", last_slide=rv.get("last_slide"), reason="reload")
        ss["_review_mounts"].append((f"review_jump_{_suffix()}", _call_js("jumpToReviewEnd", rv["payload"])))
        rv["state"] = "done"
        _bump_nonce()
    save_persistent_state()


def request_leave(nonce: int) -> None:
    """"← Lessons" while the review prepares or plays, or No in the leave prompt: drain the queue
    first, then leave."""
    st.session_state["_pending_tutor_action"] = {"type": "leave"}
    st.session_state["_snapshot_nonce"] = nonce + 1
    st.session_state["_snapshot_wait_count"] = 0
    st.rerun()


def leave_page(plan: dict, result: dict) -> None:
    """Pending action "leave". The lesson is already done (at the click); nothing marks it again."""
    ss = st.session_state
    rv = ss.get("review")
    if rv and rv.get("state") == "preparing" and not rv.get("attempt"):
        _save_attempt(plan, result)  # left before the attempt was saved: keep it in the log
    if rv and rv.get("state") == "playing":
        log_event("review_abandoned", last_slide=rv.get("last_slide"), reason="leave")
    ss["_pending_tutor_action"] = None
    save_persistent_state()
    st.switch_page("pages/learning_path.py")


LEAVE_TEXT = "Do you want the tutor to explain this exercise before you leave?"


def leave_prompt_needed(phase: str) -> bool:
    """"← Lessons" asks first only while the first try is open and its review has not started.

    Not in "loading" (leaving there never marks the lesson done), not after a review, not on retries.
    """
    ss = st.session_state
    return phase == "exercising" and ss.get("review") is None and ss.get("exercise_try") is None


def answer_leave_prompt(answer: str, nonce: int) -> None:
    """The leave dialog's Yes / No. Yes starts the review; No marks the lesson done and leaves."""
    log_event("leave_prompt_answered", answer=answer)
    if answer == "yes":
        start_review("leave_prompt", nonce)
        return
    lesson = st.session_state.get("current_lesson")
    if lesson:
        mark_lesson_done(lesson["id"], via="leave")
    request_leave(nonce)  # drains queued edits first, then switches page


@st.dialog("Before you leave")
def leave_dialog() -> None:
    st.write(LEAVE_TEXT)
    cols = st.columns(2)
    if cols[0].button("Yes", key="leave_yes", type="primary"):
        answer_leave_prompt("yes", st.session_state.get("_snapshot_nonce", 0))
    if cols[1].button("No", key="leave_no"):
        answer_leave_prompt("no", st.session_state.get("_snapshot_nonce", 0))


def render_review_note() -> None:
    state = review_state()
    if state == "preparing":
        st.caption(PREPARING_TEXT)
    if state in ("preparing", "playing"):
        st.caption(PAUSED_TEXT)


AFTER_REVIEW_KEY = "after_review"


def try_new_exercise() -> None:
    """"Try a new exercise": a new exercise for the same lesson, the next try. The lesson stays done."""
    ss = st.session_state
    rv = ss.get("review")
    if rv and rv.get("state") == "playing":
        log_event("review_abandoned", last_slide=rv.get("last_slide"), reason="new_exercise")
    old_ex = ss.get("exercise_id")
    log_event("new_exercise_requested", old_exercise=old_ex, reason="retry")
    new_try = (ss.get("exercise_try") or 1) + 1
    nonce = ss.get("_snapshot_nonce", 0)
    ss.update(copy.deepcopy(EXERCISE_RESET))
    ss["exercise_try"] = new_try
    ss["_snapshot_nonce"] = nonce + 1  # fresh js_eval key, never an old one
    ss["exercise_regenerated_from"] = old_ex
    ss["exercise_phase"] = "loading"
    save_persistent_state()
    st.rerun()


def replay_review() -> None:
    """"Replay review": play the same script again from the student's attempt (this overwrites
    edits made to step cells after the review)."""
    ss = st.session_state
    rv = ss["review"]
    rv["replays"] = rv.get("replays", 0) + 1
    log_event("review_replay_requested")
    rv.update(state="playing", payload=dict(rv["payload"], replay=True),
              t_click=_now_ms())  # watch_ms of the replay counts from this click
    _bump_nonce()  # the next snapshot locks the sheet again and commits an open edit
    save_persistent_state()
    st.rerun()


SHOW_AFTER_REVIEW_BUTTONS = False


def render_after_review() -> None:
    """In tutor_panel once the review is done: "Try a new exercise" and "Replay review".

    Hidden for the study (SHOW_AFTER_REVIEW_BUTTONS = False): one exercise and one review per Doing
    lesson. try_new_exercise() and replay_review() are kept. "← Lessons" and the chat stay on.
    """
    if not SHOW_AFTER_REVIEW_BUTTONS or review_state() != "done":
        return
    off = st.session_state.get("_pending_tutor_action") is not None
    with st.container(key=AFTER_REVIEW_KEY):
        cols = st.columns(2)
        if cols[0].button("Try a new exercise", key="try_new_exercise", type="primary", disabled=off):
            try_new_exercise()
        if cols[1].button("Replay review", key="replay_review", disabled=off):
            replay_review()
