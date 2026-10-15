import copy
import json
import streamlit as st
import streamlit.components.v1 as components
from assets.js.univer_sheets import get_univer_sheets_html
from streamlit_js_eval import streamlit_js_eval
from utils.sheet_data_parser import build_univer_multi_sheet_workbook, extract_cell_values, rebuild_sheets_from_snapshot, a1_to_rowcol
from utils.request_api import start_exercise, chat_with_tutor_exercise
from utils.state import EXERCISE_RESET, STEP_STATE_RESET, initialize_session_state, mark_lesson_done, save_persistent_state
from utils.step_check import check_cells, check_changes, check_message, current_step, step_correct
from utils.tutor_help import (
    answer_text, can_answer, can_hint, exercise_start_args, finish_fallback, finish_instruction, finish_reply_ok,
    hint_text, step_formula, step_highlight,
)
from utils.event_log import edits_to_events, log_event, step_map
from utils.format import md_text

initialize_session_state()

st.markdown(
    "<style>" + open("./assets/css/main.css").read() + "</style>",
    unsafe_allow_html=True,
)


def _capture_sheet_snapshot(nonce):
    """Reach into the Univer iframe and grab the current workbook snapshot + active cell.

    The nonce determines the streamlit_js_eval component key — a new nonce forces the
    browser to re-run the JS and return a fresh value. The return value on the *same*
    render where the nonce first appears is always None (one-render lag); the actual
    snapshot arrives on the next render.

    As a side-effect, stores the active cell position in st.session_state["_last_selection"]
    so the tutor can use it as an advisory targeting signal.

    Returns:
        (snapshot_dict, is_live) where is_live=True means the value came from the
        iframe and reflects the student's current edits. is_live=False means we fell
        back to the session-state initial data.
    """
    js_code = """
    (function() {
        var iframes = window.parent.document.querySelectorAll('iframe');
        for (var i = 0; i < iframes.length; i++) {
            try {
                var win = iframes[i].contentWindow;
                if (win && typeof win.getWorkbookSnapshot === 'function') {
                    var snapshot = win.getWorkbookSnapshot();
                    var selection = null;
                    if (typeof win.getActiveCellPosition === 'function') {
                        selection = win.getActiveCellPosition();
                    }
                    // Drain the cell-edit queue (univer.js); drain id lets Python write each batch once.
                    var edits = (typeof win.takeEdits === 'function') ? win.takeEdits() : [];
                    if (snapshot) return JSON.stringify({snapshot: snapshot, selection: selection,
                                                         edits: edits, drain: Date.now() + '-' + Math.random()});
                }
            } catch(e) {}
        }
        return null;
    })()
    """
    try:
        raw = streamlit_js_eval(
            js_expressions=js_code,
            key=f"sheet_snapshot_{nonce}",
        )
        if raw and isinstance(raw, str):
            parsed = json.loads(raw)
            # Support both the new {snapshot, selection} envelope and the legacy plain snapshot
            if isinstance(parsed, dict) and "snapshot" in parsed:
                snapshot = parsed.get("snapshot")
                selection = parsed.get("selection")
                # Same component value comes back on every rerun; write each drained batch once.
                drain = parsed.get("drain")
                if drain and st.session_state.get("_edits_drain_id") != drain:
                    st.session_state["_edits_drain_id"] = drain
                    for e in edits_to_events(parsed.get("edits") or []):
                        log_event("cell_edit", **e)
            else:
                snapshot = parsed
                selection = None
            if snapshot:
                cell_values = extract_cell_values(snapshot)
                if cell_values:
                    if selection:
                        st.session_state["_last_selection"] = selection
                    return {"cell_values": cell_values, "raw_snapshot": snapshot}, True
    except Exception:
        pass

    # Fallback: reconstruct from session state spreadsheet data (reflects initial state
    # only — no student edits — but is better than nothing if the iframe is unavailable)
    result = st.session_state.get("exercise_plan", {})
    spreadsheet_data = result.get("spreadsheet_data", {})
    sheets = spreadsheet_data.get("sheets", [])
    if sheets:
        fallback = {}
        for sheet in sheets:
            name = sheet.get("name", "Sheet1")
            cells: dict = sheet.get("cells", {})
            if not cells:
                fallback[name] = []
                continue
            # Find grid dimensions
            max_row, max_col = 0, 0
            parsed = {}
            for a1, val in cells.items():
                try:
                    r, c = a1_to_rowcol(a1)
                    parsed[(r, c)] = val
                    max_row = max(max_row, r)
                    max_col = max(max_col, c)
                except Exception:
                    continue
            grid = []
            for r in range(max_row + 1):
                grid.append([parsed.get((r, c)) for c in range(max_col + 1)])
            fallback[name] = grid
        return {"cell_values": fallback, "source": "session_state"}, False
    return {}, False


def _run_step_check(raw_snapshot, result, plan, trigger="auto"):
    """Mark every expected cell and move current_step_index to the first open step.

    The single spot where a step goes from not solved to solved. Plan 12: each change in a
    step's result is kept in check_history and logged as step_checked (solved steps skipped).
    A Doing lesson is marked done only in the Finish branch.
    """
    steps = plan.get("steps", [])
    new = check_cells(raw_snapshot, result.get("expected_values", {}), steps)
    st.session_state["cell_results"] = new
    history = st.session_state.setdefault("check_history", [])
    for ch in check_changes(steps, new, history, skip=set(st.session_state.get("solved_steps", []))):
        history.append({**ch, "trigger": trigger})
        log_event("step_checked", **ch, trigger=trigger)
    # Sticky: once solved, a step stays solved, so a half-loaded snapshot cannot un-tick it
    # and step_solved is logged at most once per step (B-P902b-2). An answered step that the
    # student then fills in correctly still gets its one line.
    solved = st.session_state.setdefault("solved_steps", [])
    for i, step in enumerate(steps):
        if i not in solved and step_correct(step, new):
            solved.append(i)
            log_event("step_solved", step=i, hinted=i in st.session_state["hinted_steps"])
    done = solved + st.session_state["answered_steps"]
    st.session_state["current_step_index"] = current_step(steps, new, done)
    save_persistent_state()  # a reload must not log step_solved again


def _render_step_list(plan):
    """Done steps ticked, the current step in bold, later steps greyed out."""
    steps = plan.get("steps", [])
    if not steps:
        return
    solved = st.session_state.get("solved_steps", [])
    answered = st.session_state.get("answered_steps", [])
    cur = st.session_state.get("current_step_index", 0)
    lines = []
    for i, step in enumerate(steps):
        goal = md_text(step.get("goal", ""))
        if i in answered:  # kept even if solved later, so the history stays visible
            lines.append(f"✓ {i + 1}. {goal} (answer shown)")
        elif i in solved:
            lines.append(f"✓ {i + 1}. {goal}")
        elif i == cur:
            lines.append(f"→ **{i + 1}. {goal}**")
        else:
            lines.append(f":gray[{i + 1}. {goal}]")
    st.markdown("  \n".join(lines))


def _render_step_help(plan, pending, nonce):
    """Current step + "Get a hint" / "Show answer" (D-08, D-09). Static text, no LLM call."""
    steps = plan.get("steps", [])
    i = st.session_state.get("current_step_index", 0)
    if i >= len(steps) or st.session_state.get("exercise_finished"):  # closed after Finish (plan 12)
        return
    step = steps[i]
    hinted = st.session_state["hinted_steps"]
    answered = st.session_state["answered_steps"]
    st.markdown(f"**Step {i + 1} of {len(steps)}:** {md_text(step.get('goal', ''))}")
    hint_col, answer_col = st.columns(2)
    if hint_col.button("Get a hint", key=f"hint_{i}", disabled=not can_hint(hinted, i) or pending is not None):
        st.session_state["_check_feedback"] = None
        st.session_state["_pending_tutor_action"] = {"type": "hint", "step": i}
        st.session_state["_snapshot_nonce"] = nonce + 1
        st.session_state["_snapshot_wait_count"] = 0
        st.rerun()
    if answer_col.button("Show answer", key=f"answer_{i}", disabled=not can_answer(hinted, answered, i) or pending is not None):
        st.session_state["_check_feedback"] = None
        log_event("answer_requested", step=i)
        answered.append(i)
        st.session_state["exercise_messages"].append({"role": "assistant", "content": answer_text(step, i)})
        st.session_state["current_step_index"] = current_step(steps, st.session_state.get("cell_results", {}),
                                                              answered + st.session_state.get("solved_steps", []))
        st.session_state["_snapshot_nonce"] = nonce + 1  # flushes edits made before the click (task 5)
        save_persistent_state()
        st.rerun()


def _execute_pending_action(pending, plan, result):
    """Run the queued tutor action using the freshest available sheet snapshot.

    Called once a fresh snapshot has arrived (or after the fallback timeout).
    The caller wraps this in a spinner and calls st.rerun() afterward.
    """
    action_type = pending.get("type")
    fresh_snapshot = st.session_state.get("_last_sheet_snapshot", {})
    steps = plan.get("steps", [])
    cur = st.session_state.get("current_step_index", 0)
    step = steps[cur] if cur < len(steps) else None
    exercise_context = {
        "plan": plan,
        "sheet_snapshot": fresh_snapshot,
        "selection": st.session_state.get("_last_selection"),
        "current_step": {"goal": step.get("goal"), "cells": step.get("cells")} if step else None,
        "forbidden_formula": step_formula(step) if step else "",
    }
    learner_profile = st.session_state.get("learner_profile", "")

    exercise_id = st.session_state.get("exercise_id")

    if action_type == "check":
        # Shown on the next render: a toast fired right before st.rerun() gets lost.
        # cell_results was updated by _run_step_check earlier in this render.
        all_done, text = check_message(steps, st.session_state.get("cell_results", {}),
                                      st.session_state["answered_steps"] + st.session_state.get("solved_steps", []))
        st.session_state["_toast"] = text
        st.session_state["_check_feedback"] = ("success" if all_done else "warning", text)

    elif action_type == "hint":
        i = pending["step"]
        hint_step = steps[i]
        # Keep the student's edits: rebuild the durable sheets from the live snapshot
        # before the iframe reloads with the highlight.
        raw_snapshot = fresh_snapshot.get("raw_snapshot") if isinstance(fresh_snapshot, dict) else None
        if raw_snapshot:
            rebuilt = rebuild_sheets_from_snapshot(raw_snapshot)
            if rebuilt:
                st.session_state["exercise_plan"]["spreadsheet_data"] = {"sheets": rebuilt}
        st.session_state["exercise_messages"].append({"role": "assistant", "content": hint_text(hint_step, i)})
        highlight = step_highlight(hint_step)
        st.session_state["active_highlights"] = highlight
        st.session_state["_sheet_data_version"] = st.session_state.get("_sheet_data_version", 0) + 1
        if i not in st.session_state["hinted_steps"]:
            st.session_state["hinted_steps"].append(i)
        log_event("hint_requested", step=i, ranges=[{"sheet": g["sheet"], "ranges": g["ranges"]} for g in highlight])
        save_persistent_state()

    elif action_type == "chat":
        reply = chat_with_tutor_exercise(
            st.session_state["exercise_messages"],
            learner_profile,
            mode="exercise",
            exercise_context=exercise_context,
            exercise_id=exercise_id,
        )
        text = (reply.get("response") or "") if reply else "I'm having trouble connecting. Please try again."
        st.session_state["exercise_messages"].append({"role": "assistant", "content": text})
        log_event("chat_message", where="exercise", role="assistant", text=text)

    elif action_type == "finish":
        # Build a transient instruction message — sent to the backend but never
        # persisted into exercise_messages (so no "[SYSTEM]" bubble in the chat).
        # Step status keeps the tutor from crediting answered or open steps (B-P907-1).
        # Plan 12: hints and the mistake history go only into this message, never into chat.
        solved = st.session_state.get("solved_steps", [])
        answered = st.session_state.get("answered_steps", [])
        hinted = st.session_state.get("hinted_steps", [])
        history = st.session_state.get("check_history", [])
        finish_msg = {"role": "user", "content": finish_instruction(steps, solved, answered, hinted, history)}
        transient_msgs = st.session_state["exercise_messages"] + [finish_msg]

        reply = chat_with_tutor_exercise(
            transient_msgs,
            learner_profile,
            mode="exercise",
            exercise_context=exercise_context,
            exercise_id=exercise_id,
            lifecycle="exercise_completed",
        )
        # Plan 12: a blocked, empty or missing reply, or one with an open step's formula, is
        # replaced by a plain status summary. Every path ends the lesson and closes the exercise.
        feedback = (reply or {}).get("response") or ""
        fallback = not finish_reply_ok(feedback, steps, solved, answered)
        if fallback:
            feedback = finish_fallback(steps, solved, answered, hinted, history)
        st.session_state["exercise_messages"].append({"role": "assistant", "content": feedback})
        log_event("chat_message", where="exercise_finish", role="assistant", text=feedback, fallback=fallback)
        lesson = st.session_state.get("current_lesson")
        if lesson:
            mark_lesson_done(lesson["id"])  # the only place a Doing lesson becomes done; logs once
        st.session_state["exercise_finished"] = True
        save_persistent_state()


def get_exercise_phase():
    phase = st.session_state.get("exercise_phase")
    if phase:
        return phase
    return "loading"


def render_toolbar():
    # One exercise per lesson (D-07); going back keeps it so the lesson can be resumed.
    if st.button("Back to lessons", key="back_to_lessons"):
        save_persistent_state()
        st.switch_page("pages/learning_path.py")


# ---------------------------------------------------------------------------
# Phase: Loading
# ---------------------------------------------------------------------------

def render_loading():
    st.header("Generating your exercise...")
    with st.spinner("The AI is creating a personalized exercise for you. This may take 20-40 seconds..."):
        lesson = st.session_state["current_lesson"]
        topic, extra_context = exercise_start_args(lesson)
        st.session_state["exercise_topic"] = topic
        result = start_exercise(
            topic=topic,
            learner_profile=st.session_state.get("learner_profile", ""),
            brainstorming_history=[],
            extra_context=extra_context,
            skill_gaps=[],
        )

    if result and "exercise_plan" in result:
        st.session_state["exercise_plan"] = result
        st.session_state["exercise_id"] = result.get("exercise_id")
        st.session_state.update(copy.deepcopy(STEP_STATE_RESET))  # new exercise: no old hints/ticks
        st.session_state["_sheet_data_version"] = 0
        st.session_state["exercise_messages"].append({
            "role": "assistant",
            "content": result["tutor_message"],
        })
        st.session_state["exercise_phase"] = "exercising"
        # "Get a new exercise" replaced a broken one: logged only once the new one has arrived.
        old_ex = st.session_state.get("exercise_regenerated_from")
        if old_ex:
            log_event("exercise_regenerated", old_exercise=old_ex, new_exercise=result.get("exercise_id"))
            st.session_state["exercise_regenerated_from"] = None
        # Step map, once per generated exercise (RQ2 context, RQ3 steps started).
        steps = step_map(result)
        log_event("exercise_ready", n_steps=len(steps), steps=steps,
                  quality_passed=(result.get("quality_summary") or {}).get("quality_passed"))
        save_persistent_state()
        st.rerun()
    else:
        st.error("Could not generate exercise. Please try again.")
        st.button("Try again")  # the click's rerun is the retry (phase stays "loading"); no st.rerun(), or it generates twice
        # The toolbar's "Back to lessons" leaves the phase at "loading", so reopening retries.


# ---------------------------------------------------------------------------
# Phase: Exercising
# ---------------------------------------------------------------------------

def render_exercising():
    result = st.session_state.get("exercise_plan", {})
    plan = result.get("exercise_plan", {})
    spreadsheet_data = result.get("spreadsheet_data", {})

    # --- Snapshot capture ---
    # Must be called on EVERY render so the streamlit_js_eval component stays mounted.
    # When the nonce is new, the browser re-runs the JS; the value arrives one render
    # later. Until then (is_live=False) we keep the last known good snapshot.
    if st.session_state.get("_toast"):
        st.toast(st.session_state.pop("_toast"))

    # Plan 12: closed after Finish. The snapshot is still captured (edits typed after Finish
    # still reach the log), but nothing is checked or counted.
    closed = bool(st.session_state.get("exercise_finished"))
    steps = plan.get("steps", [])

    nonce = st.session_state.get("_snapshot_nonce", 0)
    snapshot, is_live = _capture_sheet_snapshot(nonce)

    if is_live:
        # Fresh live value from the iframe — store it and mark the nonce as satisfied.
        st.session_state["_last_sheet_snapshot"] = snapshot
        st.session_state["_last_snapshot_nonce"] = nonce
        st.session_state["_snapshot_wait_count"] = 0
        if not closed:
            trigger = "button" if (st.session_state.get("_pending_tutor_action") or {}).get("type") == "check" else "auto"
            _run_step_check(snapshot.get("raw_snapshot", {}), result, plan, trigger=trigger)
    elif snapshot and not st.session_state.get("_last_sheet_snapshot"):
        # Fallback only used when we have no prior snapshot at all.
        st.session_state["_last_sheet_snapshot"] = snapshot
    all_done = st.session_state.get("current_step_index", 0) >= len(steps) > 0

    # --- Layout ---
    left_col, right_col = st.columns([1.5, 1], gap="large")

    with left_col:
        scenario = plan.get("scenario") or "Exercise"
        title = scenario if len(scenario) <= 80 else scenario[:81].rsplit(" ", 1)[0][:80].rstrip(" ,;:.-") + "…"
        st.header(md_text(title))

        sheets = spreadsheet_data.get("sheets", [])
        if sheets:
            workbook = build_univer_multi_sheet_workbook(sheets, workbook_name="Exercise")
            workbook_json = json.dumps(workbook)
            # Re-apply tutor highlights on every render (they live in Python state,
            # not in the workbook, so they're injected fresh each iframe mount)
            active_highlights = st.session_state.get("active_highlights")
            highlights_json = json.dumps(active_highlights) if active_highlights else None
            univer_html = get_univer_sheets_html(
                height="100%", workbook_data=workbook_json, highlights_json=highlights_json
            )
            # Add a nonce to force iframe reload when sheet_data_version changes
            sheet_version = st.session_state.get("_sheet_data_version", 0)
            univer_html += f"<!-- sheet_v{sheet_version} -->"
            # Stamp each cell edit with its lesson and exercise, so edits drained later keep them.
            # Ids go in before univer.js runs: the saved sheet is looked up at load (Q-09).
            # The key changes on every hint, the only time the Python copy of the sheet is rewritten.
            lesson_id = (st.session_state.get("current_lesson") or {}).get("id")
            ex_id = st.session_state.get("exercise_id")
            sheet_key = f"{ex_id}:{len(st.session_state.get('hinted_steps') or [])}" if ex_id else None
            univer_html = univer_html.replace(
                "<body>",
                f"<body><script>window.__LESSON_ID__ = {json.dumps(lesson_id)};"
                f"window.__EXERCISE_ID__ = {json.dumps(ex_id)};"
                f"window.__SHEET_KEY__ = {json.dumps(sheet_key)};</script>", 1)
            components.html(univer_html, height=600, scrolling=False)
        else:
            st.warning("No spreadsheet data available.")

    with right_col:
        st.subheader("AI Tutor")
        _render_step_list(plan)
        fb = st.session_state.get("_check_feedback")
        if fb:
            (st.success if fb[0] == "success" else st.warning)(fb[1])

        chat_container = st.container(height=500)
        with chat_container:
            for msg in st.session_state["exercise_messages"]:
                st.chat_message(msg["role"]).write(md_text(msg["content"]))

        pending = st.session_state.get("_pending_tutor_action")
        _render_step_help(plan, pending, nonce)

        if pending is not None:
            # A user action is queued. Check whether a fresh snapshot for the current
            # nonce has arrived (is_live + nonce matches). If so, run the action now.
            # If not, wait — streamlit_js_eval will trigger another rerun when the
            # browser responds. After 3 waits with no live value, fall back to the last
            # known snapshot to avoid an infinite wait if the iframe is unavailable.
            fresh_nonce_ready = (
                st.session_state.get("_last_snapshot_nonce") == nonce and is_live
            )
            wait_count = st.session_state.get("_snapshot_wait_count", 0)

            if fresh_nonce_ready or wait_count >= 3:
                with st.spinner("Thinking..."):
                    _execute_pending_action(pending, plan, result)
                st.session_state["_pending_tutor_action"] = None
                st.session_state["_snapshot_wait_count"] = 0
                st.rerun()
            else:
                st.session_state["_snapshot_wait_count"] = wait_count + 1
                st.info("Capturing spreadsheet state...")
        else:
            if prompt := st.chat_input("Ask about this exercise...", disabled=closed):
                st.session_state["_check_feedback"] = None
                st.session_state["exercise_messages"].append({"role": "user", "content": prompt})
                log_event("chat_message", where="exercise", role="user", text=prompt)
                # Queue the action and bump the nonce so a fresh snapshot is captured
                # before the tutor call goes out.
                st.session_state["_pending_tutor_action"] = {"type": "chat", "prompt": prompt}
                st.session_state["_snapshot_nonce"] = nonce + 1
                st.session_state["_snapshot_wait_count"] = 0
                st.rerun()

        # Finish Exercise (plan 12): clickable at any time, also with open steps. It runs once,
        # gives the feedback, ends the lesson and closes the exercise.
        st.divider()
        if closed:
            st.caption("Exercise finished. Use Back to lessons to go on.")
        elif all_done:
            st.caption("All steps done. Click Finish Exercise to end the lesson.")
        check_col, finish_col = st.columns(2)
        if check_col.button("Check my work", disabled=(pending is not None) or closed):
            st.session_state["_pending_tutor_action"] = {"type": "check"}
            st.session_state["_snapshot_nonce"] = nonce + 1
            st.session_state["_snapshot_wait_count"] = 0
            st.rerun()
        if finish_col.button("Finish Exercise", type="primary", disabled=(pending is not None) or closed,
                             help="Ends this lesson. Steps not done stay open."):
            log_event("finish_requested")  # start of the Finish reply wait (left out of lesson time)
            st.session_state["_check_feedback"] = None
            st.session_state["_pending_tutor_action"] = {"type": "finish"}
            st.session_state["_snapshot_nonce"] = nonce + 1
            st.session_state["_snapshot_wait_count"] = 0
            st.rerun()

        # Plan 05: an exercise that failed the quality check can be replaced, until the lesson is done.
        # `is False`: None (mock data, old stores) shows no button. Plan 12: also hidden once every
        # step is done (a new exercise would throw that work away) and after Finish.
        lesson_id = (st.session_state.get("current_lesson") or {}).get("id")
        if (result.get("quality_summary") or {}).get("quality_passed") is False \
                and not (st.session_state.get("lessons_done") or {}).get(lesson_id) \
                and not all_done and not closed:
            st.caption("If this exercise looks wrong, you can get a new one.")
            if st.button("Get a new exercise", disabled=(pending is not None)):
                old_ex = st.session_state.get("exercise_id")
                # Plan 07 (Q-C): logged at the click, before the reset (exercise = the old id), so the
                # wait for the new exercise can be left out of lesson time; also when generation then fails.
                log_event("new_exercise_requested", old_exercise=old_ex)
                st.session_state.update(copy.deepcopy(EXERCISE_RESET))
                st.session_state["_snapshot_nonce"] = nonce + 1  # fresh js_eval key, never an old one
                st.session_state["exercise_regenerated_from"] = old_ex
                st.session_state["exercise_phase"] = "loading"
                save_persistent_state()
                st.rerun()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def render_exercise():
    lesson = st.session_state.get("current_lesson")
    if not lesson or lesson.get("condition") != "Doing":
        st.switch_page("pages/learning_path.py")
    save_persistent_state()
    render_toolbar()
    phase = get_exercise_phase()
    if phase == "loading":
        render_loading()
    elif phase == "exercising":
        render_exercising()


render_exercise()
