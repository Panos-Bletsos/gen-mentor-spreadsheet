import copy
import html
import json
import re
import streamlit as st
import streamlit.components.v1 as components
from assets.js.univer_sheets import get_univer_sheets_html
from streamlit_js_eval import streamlit_js_eval
from utils.sheet_data_parser import build_univer_multi_sheet_workbook, extract_cell_values, a1_to_rowcol, frame_height, FRAME_VIEWPORT_GAP
from utils.request_api import start_exercise, chat_with_tutor_exercise
from utils.state import EXERCISE_RESET, STEP_STATE_RESET, initialize_session_state, save_persistent_state
from utils.step_check import check_cells, check_changes, check_message, current_step, step_correct
from utils.tutor_help import can_hint, data_last_rows, exercise_start_args, hint_marks, hint_text, step_formula, step_highlight
from utils.event_log import edits_to_events, log_event, step_map
from utils import review_page
from utils.review_page import review_state
from utils.format import md_text
from utils.panel import hint_row, pill_state, shown_after_check, step_result
from utils import final_test

initialize_session_state()

# Lock guard: once the final test is confirmed, lessons are closed for good.
if final_test.is_locked(st.session_state.get("final_test")):
    st.switch_page("pages/final_test.py")
    st.stop()

st.markdown(
    "<style>" + open("./assets/css/main.css").read() + "</style>",
    unsafe_allow_html=True,
)
# Exercise-only styles. Rendered on every run so the elements before the iframe never change.
st.markdown(
    "<style>"
    '[data-testid="stLogo"],[data-testid="stSidebarCollapsedControl"]{display:none}'
    'div[data-testid="stMainBlockContainer"]{padding:.5rem 1.25rem 1rem!important}'
    ".st-key-ex_frame{border:1px solid #d1d1d6;border-radius:8px;overflow:clip;gap:0}"
    ".st-key-ex_topbar{background:#f5f5f7;border-bottom:1px solid #d1d1d6;padding:2px 12px}"
    ".st-key-ex_topbar p{font-size:13px;margin:0;color:#6e6e73}.st-key-ex_topbar strong{color:#1d1d1f;margin-right:4px}"
    '.st-key-ex_topbar [data-testid="stMarkdownContainer"]{margin-bottom:0!important}'
    # Hidden helpers (snapshot / hint js_eval, style-only markdown) take no space in the layout.
    '.st-key-ex_frame [data-testid="stElementContainer"]:has(> iframe[data-testid="stCustomComponentV1"])'
    "{position:absolute!important;width:1px!important;height:0!important;overflow:hidden}"
    '[data-testid="stMainBlockContainer"] [data-testid="stElementContainer"]:has(> .stMarkdown style){display:none}'
    '.st-key-ex_frame iframe[data-testid="stIFrame"]{display:block}'
    ".st-key-ex_topbar button{padding:.1rem .6rem;min-height:0;font-size:13px}"
    # --- Right panel (one step at a time): scenario, step strip + card, chat, pinned bottom. ---
    '[data-testid="stColumn"]:has(.st-key-tutor_panel){position:sticky;top:.5rem;align-self:flex-start}'
    ".st-key-tutor_panel{background:#fff;border-left:1px solid #e4e6ea;padding:8px 10px 8px 12px;color:#1d1d1f;"
    "font-size:13px;gap:8px;box-sizing:border-box;overflow:hidden;display:flex;flex-direction:column;flex-wrap:nowrap;"
    "flex:0 0 auto!important}"
    ".st-key-tutor_panel>*{flex:0 0 auto}"
    # Nothing in the panel shrinks except the chat (its wrappers get flex:1 1 auto below).
    '.st-key-tutor_panel [data-testid="stVerticalBlock"]>*{flex-shrink:0}'
    '.st-key-tutor_panel [data-testid="stMarkdownContainer"]{margin-bottom:0!important}'
    ".st-key-tutor_panel p,.st-key-tutor_panel li{font-size:13px}"
    # Streamlit gives each element a fixed px width from the column; fit them inside the panel padding.
    '.st-key-tutor_panel [data-testid="stElementContainer"],.st-key-tutor_panel [data-testid="stElementContainer"]>*,'
    '.st-key-tutor_panel [data-testid="stChatInput"]>*,'
    '.st-key-tutor_panel [data-testid="stMarkdownContainer"]{width:100% !important}'
    '.st-key-tutor_panel [data-testid="stMarkdownContainer"] p{margin-bottom:0}'
    ".st-key-tutor_panel button{padding:.15rem .6rem;min-height:0;font-size:13px;border-radius:6px;white-space:nowrap}"
    '.st-key-tutor_chat [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"]{gap:2px}'
    # Rows of buttons: columns only as wide as their content.
    '.st-key-tutor_panel [data-testid="stHorizontalBlock"]{gap:6px;flex-wrap:nowrap;align-items:center}'
    '.st-key-tutor_panel [data-testid="stColumn"]{flex:0 0 auto!important;width:auto!important;min-width:0}'
    '.st-key-tutor_panel [data-testid="stColumn"] [data-testid="stElementContainer"]{width:auto!important}'
    '.st-key-tutor_panel [data-testid="stColumn"]:first-child{flex:1 1 auto!important;min-width:0}'
    # Link-style buttons (Hide / Show / Go to step).
    ".st-key-fold_scenario_btn button,.st-key-fold_step_btn button,.st-key-unfold_step_btn button,.st-key-go_step button"
    "{border:0;background:transparent;color:#0060c0;font-weight:600;padding:0 4px;font-size:12px}"
    # 1. Scenario card
    ".st-key-ex_scenario_card{background:#f5f6f8;border:1px solid #e4e6ea;border-radius:8px;padding:4px 10px 6px;gap:2px}"
    ".panel-h{font-size:11px;font-weight:700;letter-spacing:.04em;color:#3d4250;text-transform:uppercase}"
    '.st-key-ex_scenario_card [data-testid="stCaptionContainer"]{color:#3d4250;font-size:12.5px;max-height:22vh;overflow-y:auto}'
    '.st-key-ex_scenario_card [data-testid="stCaptionContainer"] p{font-size:12.5px}'
    # 2. Step strip, 3. step card, folded bar
    ".st-key-step_strip{border:1px solid #e3e5e8;border-radius:8px;background:#f7f8fa;padding:4px 8px}"
    ".strip-label{font-weight:700;white-space:nowrap}"
    '.st-key-step_strip [class*="st-key-pill_"] button{min-width:30px;height:24px;padding:0 6px;border-radius:12px;'
    "font-size:12px;font-weight:600;background:#fff;border:1px solid #c4c9d0;color:#5b6170}"
    ".st-key-step_prev button,.st-key-step_next button{width:28px;padding:0;background:#fff;border:1px solid #d0d4da}"
    ".st-key-step_card{border:1px solid #0071e3;border-radius:10px;background:#fff;overflow:hidden;gap:0}"
    ".sc-head{padding:8px 12px;background:#f5f9ff;border-bottom:1px solid #d6e6fa}"
    ".sc-cell{font-size:12px;color:#3d4250;margin-bottom:4px}.sc-cell b{font-family:Menlo,Consolas,monospace}"
    ".sc-goal{font-size:15px;font-weight:600;line-height:1.4;color:#1d1d1f}"
    ".sc-res{padding:6px 12px;border-bottom:1px solid #e3e5e8;font-weight:600}"
    ".sc-res.bad{color:#b42318}.sc-res.ok{color:#1a7f37}.sc-res span{color:#5b6170;font-weight:400;font-size:12px}"
    ".st-key-hint_row{background:#fffaf0;padding:4px 12px;gap:2px}"
    ".st-key-hint_row,.st-key-hint_row p{color:#4a3200}"
    '.st-key-hint_row [class*="st-key-hint_"] button{border:0;background:transparent;color:#8a5a00;font-weight:600;padding:2px 0}'
    ".st-key-step_bar{border:1px solid #0071e3;border-radius:8px;background:#f5f9ff;padding:4px 10px}"
    ".sb{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sb b{color:#0060c0;margin-right:6px}"
    # 4. Chat: takes the rest of the height and scrolls by itself (newest first in the DOM + column-reverse).
    '.st-key-tutor_panel>div:has(> div > .st-key-tutor_chat),.st-key-tutor_panel>div>div:has(> .st-key-tutor_chat)'
    "{display:flex;flex-direction:column;flex:1 1 auto;min-height:0}"
    ".st-key-tutor_chat{flex:1 1 auto;min-height:0;overflow-y:auto;flex-direction:column-reverse;gap:4px;flex-wrap:nowrap}"
    ".st-key-tutor_chat>*{flex-shrink:0}"
    ".step-tag{display:inline-block;padding:0 6px;border-radius:4px;background:#fff;border:1px solid #b9d3f3;"
    "font-size:11px;font-weight:600;color:#0060c0}"
    '[data-testid="stChatMessage"]{padding:.3rem .4rem;gap:.5rem;font-size:13px}'
    '[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]){background:#e8f1fc}'
    '[data-testid^="stChatMessageAvatar"]{width:1.4rem;height:1.4rem}'
    # 5. Pinned bottom
    ".st-key-panel_bottom{border-top:1px solid #e3e5e8;padding-top:8px;gap:6px}"
    '.st-key-tutor_actions [data-testid="stColumn"]:first-child button{width:100%}'
    '.st-key-finish_row [data-testid="stColumn"]:first-child{flex:0 0 auto!important}'
    ".st-key-finish_row p{color:#5b6170;font-size:12px}"
    "</style>",
    unsafe_allow_html=True,
)

def _hint_payload(result, steps, i):
    """Marks + caption for showHintMarks() in the Univer iframe. Rebuilt on every render (not stored)."""
    sizes, first = review_page._workbook_info(result)
    sheets = (result.get("spreadsheet_data") or {}).get("sheets") or []
    return hint_marks(steps[i], i, sizes, first, data_last_rows(sheets))


def _capture_sheet_snapshot(nonce, lock=False):
    """Reach into the Univer iframe and grab the current workbook snapshot + active cell.

    The nonce determines the streamlit_js_eval component key — a new nonce forces the
    browser to re-run the JS and return a fresh value. The return value on the *same*
    render where the nonce first appears is always None (one-render lag). The JS polls
    every 500 ms until the Univer workbook is ready (up to 60 s), so the snapshot arrives
    on the rerun after that; streamlit_js_eval sends only one value per key, and a null
    sent before Univer loaded would leave pending actions waiting forever.

    As a side-effect, stores the active cell position in st.session_state["_last_selection"]
    so the tutor can use it as an advisory targeting signal.

    lock=True (a review is preparing or playing): lockForReview() runs first and its Promise
    commits an open cell edit, so the snapshot holds it. Queued review events are drained too.

    Returns:
        (snapshot_dict, is_live) where is_live=True means the value came from the
        iframe and reflects the student's current edits. is_live=False means we fell
        back to the session-state initial data.
    """
    js_code = """
    new Promise(function (resolve) {
        var n = 0;
        var t = setInterval(function () {
            var iframes = window.parent.document.querySelectorAll('iframe');
            var win = null;
            for (var i = 0; i < iframes.length; i++) {
                try {
                    var w = iframes[i].contentWindow;
                    if (w && typeof w.getWorkbookSnapshot === 'function' &&
                        w.univerAPI && w.univerAPI.getActiveWorkbook()) { win = w; break; }
                } catch(e) {}
            }
            if (!win) {
                // Univer not ready yet: try again next tick, give up after 60 s.
                if (++n > 120) { clearInterval(t); resolve(null); }
                return;
            }
            clearInterval(t);
            var lock = (__LOCK__ && typeof win.lockForReview === 'function') ? win.lockForReview() : null;
            Promise.resolve(lock).then(function () {
                try {
                    var snapshot = win.getWorkbookSnapshot();
                    var selection = null;
                    if (typeof win.getActiveCellPosition === 'function') {
                        selection = win.getActiveCellPosition();
                    }
                    // Drain the cell-edit and review queues (univer.js); drain id lets Python write each batch once.
                    var edits = (typeof win.takeEdits === 'function') ? win.takeEdits() : [];
                    var reviewEvents = (typeof win.takeReviewEvents === 'function') ? win.takeReviewEvents() : [];
                    if (snapshot) return JSON.stringify({snapshot: snapshot, selection: selection, edits: edits,
                                                         review_events: reviewEvents, drain: Date.now() + '-' + Math.random()});
                } catch(e) {}
                return null;
            }).then(resolve, function () { resolve(null); });
        }, 500);
    })
    """.replace("__LOCK__", "true" if lock else "false")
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
                    review_page.handle_review_drain(parsed.get("review_events") or [])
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

    The single spot where a step goes from not solved to solved. Each change in a
    step's result is kept in check_history and logged as step_checked (solved steps skipped).
    A Doing lesson is marked done when its review starts (review_page.start_review).
    """
    steps = plan.get("steps", [])
    new = check_cells(raw_snapshot, result.get("expected_values", {}), steps)
    st.session_state["cell_results"] = new
    history = st.session_state.setdefault("check_history", [])
    for ch in check_changes(steps, new, history, skip=set(st.session_state.get("solved_steps", []))):
        history.append({**ch, "trigger": trigger})
        log_event("step_checked", **ch, trigger=trigger)
    # Sticky: once solved, a step stays solved, so a half-loaded snapshot cannot un-tick it
    # and step_solved is logged at most once per step.
    solved = st.session_state.setdefault("solved_steps", [])
    for i, step in enumerate(steps):
        if i not in solved and step_correct(step, new):
            solved.append(i)
            log_event("step_solved", step=i, hinted=i in st.session_state["hinted_steps"])
    st.session_state["current_step_index"] = current_step(steps, new, solved)
    # The card moves only on a press of Check my work (or when it shows no real step).
    old = st.session_state.get("shown_step")
    shown = shown_after_check(old, steps, solved, new, trigger)
    if shown != old:
        st.session_state["shown_step"] = shown
        if old is not None:
            log_event("step_viewed", shown_step=shown, how="auto")
    save_persistent_state()  # a reload must not log step_solved again


def _goal_html(s):
    """Step goal as HTML: escaped, `code` spans kept, `$` never read as LaTeX."""
    out = re.sub(r"`([^`]*)`", r"<code>\1</code>", html.escape(str(s or "")))
    return out.replace("$", "&#36;")


REVIEW_HELP = "Ends the exercise. The tutor explains every step on the sheet."


def _queue(action, nonce):
    """Queue a tutor action and bump the nonce so a fresh snapshot is captured first."""
    st.session_state["_pending_tutor_action"] = action
    st.session_state["_snapshot_nonce"] = nonce + 1
    st.session_state["_snapshot_wait_count"] = 0
    st.rerun()


def _show_step(i, how):
    st.session_state["shown_step"] = i
    log_event("step_viewed", shown_step=i, how=how)
    save_persistent_state()
    st.rerun()


def _toggle(part):
    key = f"fold_{part}"
    st.session_state[key] = not st.session_state.get(key, False)
    log_event("panel_toggled", part=part, open=not st.session_state[key])
    st.rerun()


def _cell_label(step):
    cells = step.get("cells") or []
    if not cells:
        return step.get("target") or ""
    return cells[0] if len(cells) == 1 else f"{cells[0]}:{cells[-1]}"


def _render_scenario(plan, nav_off):
    folded = st.session_state.get("fold_scenario", False)
    with st.container(key="ex_scenario_card"):
        head, btn = st.columns([5, 1], vertical_alignment="center")
        head.markdown('<div class="panel-h">Scenario</div>', unsafe_allow_html=True)
        if btn.button("Show" if folded else "Hide", key="fold_scenario_btn", disabled=nav_off):
            _toggle("scenario")
        if not folded:
            st.caption(md_text(plan.get("scenario") or "Exercise"))


def _render_step(plan, shown, first, nav_off, off, nonce):
    """Step strip + one step card, or the folded blue bar."""
    steps = plan.get("steps", [])
    n = len(steps)
    if not n:
        return
    step = steps[shown]
    solved = st.session_state.get("solved_steps", [])
    label = f"Step {shown + 1} of {n}"
    if st.session_state.get("fold_step", False):
        with st.container(key="step_bar"):
            text, btn = st.columns([5, 1], vertical_alignment="center")
            text.markdown(f'<div class="sb"><b>{label}</b>{_goal_html(step.get("goal"))}</div>', unsafe_allow_html=True)
            if btn.button("Show", key="unfold_step_btn", disabled=nav_off):
                _toggle("step")
        return

    # Pill colours: done = green tick, shown = blue, others grey.
    css = []
    for i in range(n):
        k = pill_state(i, shown, solved)
        if k == "done":
            ring = "box-shadow:0 0 0 2px #0071e3;" if i == shown else ""
            css.append(f".st-key-pill_{i} button{{background:#dcf2e3!important;border-color:#9fd5b0!important;color:#1a7f37!important;{ring}}}")
        elif k == "cur":
            css.append(f".st-key-pill_{i} button{{background:#0071e3!important;border-color:#0071e3!important;color:#fff!important}}")
    st.markdown("<style>" + "".join(css) + "</style>", unsafe_allow_html=True)

    with st.container(key="step_strip"):
        cols = st.columns([4] + [1] * (n + 3), vertical_alignment="center")
        cols[0].markdown(f'<span class="strip-label">{label}</span>', unsafe_allow_html=True)
        if cols[1].button("‹", key="step_prev", disabled=nav_off or shown == 0, help="Previous step"):
            _show_step(shown - 1, "arrow")
        for i in range(n):
            if cols[2 + i].button("✓" if i in solved else str(i + 1), key=f"pill_{i}", disabled=nav_off):
                _show_step(i, "pill")
        if cols[n + 2].button("›", key="step_next", disabled=nav_off or shown >= n - 1, help="Next step"):
            _show_step(shown + 1, "arrow")
        if cols[n + 3].button("Hide", key="fold_step_btn", disabled=nav_off):
            _toggle("step")

    with st.container(key="step_card"):
        sheet = html.escape(str(step.get("sheet") or ""))
        st.markdown(f'<div class="sc-head"><div class="sc-cell"><b>{html.escape(_cell_label(step))}</b>'
                    f'{" · " + sheet if sheet else ""}</div><div class="sc-goal">{_goal_html(step.get("goal"))}</div></div>',
                    unsafe_allow_html=True)
        res = step_result(step, st.session_state.get("cell_results", {}), shown in solved)
        if res == "Done":
            st.markdown('<div class="sc-res ok">✓ Done</div>', unsafe_allow_html=True)
        elif res:
            st.markdown('<div class="sc-res bad">✗ Not right yet <span>· last check</span></div>', unsafe_allow_html=True)
        hinted = st.session_state["hinted_steps"]
        kind, i = hint_row(shown, first, hinted, n)
        if kind == "none":
            return
        with st.container(key="hint_row"):
            if kind == "hint":
                if st.button(f"Show hint for step {i + 1}", key=f"hint_{i}", disabled=off or not can_hint(hinted, i)):
                    st.session_state["_check_feedback"] = None
                    _queue({"type": "hint", "step": i, "shown_step": shown}, nonce)
            elif kind == "used":
                st.markdown(md_text(hint_text(steps[i], i)))
            else:
                st.markdown(f"Hints are for step {i + 1}, your current step.")
                if st.button(f"Go to step {i + 1}", key="go_step", disabled=nav_off):
                    _show_step(i, "pill")


def _render_chat(msgs):
    st.markdown('<div class="panel-h">Chat</div>', unsafe_allow_html=True)
    # Newest first in the DOM; column-reverse shows them oldest on top and keeps the scroll at the bottom.
    with st.container(key="tutor_chat"):
        for msg in reversed(msgs):
            with st.chat_message(msg["role"]):
                if msg["role"] == "user" and msg.get("step") is not None:
                    st.markdown(f'<span class="step-tag">Step {msg["step"] + 1}</span>', unsafe_allow_html=True)
                st.write(md_text(msg["content"]))


def _render_actions(pending, nonce, closed):
    """Check my work (primary) and Show answer (starts the review). No LLM call.

    Always two buttons, so no element is replaced; both off once a review exists or the exercise is closed.
    """
    off = pending is not None or closed or review_state() is not None
    with st.container(key="tutor_actions"):
        cols = st.columns(2)
        if cols[0].button("Check my work", type="primary", disabled=off):
            _queue({"type": "check"}, nonce)
        if cols[1].button("Show answer", key="show_answer", disabled=off, help=REVIEW_HELP):
            review_page.start_review("show_answer", nonce)


def _execute_pending_action(pending, plan, result):
    """Run the queued tutor action using the freshest available sheet snapshot.

    Called once a fresh snapshot has arrived (or after the fallback timeout).
    The caller wraps this in a spinner and calls st.rerun() afterward.
    """
    action_type = pending.get("type")
    fresh_snapshot = st.session_state.get("_last_sheet_snapshot", {})
    steps = plan.get("steps", [])
    # The tutor is told the step shown in the card when the action was queued (hints: always the first open step).
    cur = pending.get("shown_step")
    if cur is None:
        cur = st.session_state.get("current_step_index", 0)
    step = steps[cur] if 0 <= cur < len(steps) else None
    exercise_context = {
        "plan": plan,
        "sheet_snapshot": fresh_snapshot,
        "selection": st.session_state.get("_last_selection"),
        "current_step": {"number": cur + 1, "goal": step.get("goal"), "cells": step.get("cells")} if step else None,
        "forbidden_formula": step_formula(step) if step else "",
    }
    if review_state() == "done":
        # After the review the tutor may discuss the formulas; no guard, no current step.
        exercise_context.update(current_step=None, forbidden_formula="", review_done=True)
    learner_profile = st.session_state.get("learner_profile", "")

    exercise_id = st.session_state.get("exercise_id")

    if action_type == "review":
        review_page.prepare_review(plan, result, reload=bool(pending.get("reload")))

    elif action_type == "review_reload":
        review_page.jump_after_reload()

    elif action_type == "leave":
        review_page.leave_page(plan, result)

    elif action_type == "check":
        # Shown on the next render: a toast fired right before st.rerun() gets lost.
        # cell_results was updated by _run_step_check earlier in this render.
        all_done, text = check_message(steps, st.session_state.get("cell_results", {}),
                                      st.session_state.get("solved_steps", []))
        st.session_state["_toast"] = text
        st.session_state["_check_feedback"] = ("success" if all_done else "warning", text)

    elif action_type == "hint":
        i = pending["step"]
        hint_step = steps[i]
        st.session_state["exercise_messages"].append({"role": "assistant", "content": hint_text(hint_step, i)})
        highlight = step_highlight(hint_step)
        st.session_state["active_highlights"] = highlight
        if i not in st.session_state["hinted_steps"]:
            st.session_state["hinted_steps"].append(i)
        log_event("hint_requested", step=i, shown_step=pending.get("shown_step", i), ranges=[{"sheet": g["sheet"], "ranges": g["ranges"]} for g in highlight],
                  marks=len(_hint_payload(result, steps, i)["marks"]))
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
        log_event("chat_message", where="exercise", role="assistant", text=text, shown_step=cur)


def get_exercise_phase():
    phase = st.session_state.get("exercise_phase")
    if phase:
        return phase
    return "loading"


def render_toolbar():
    """Top bar, the same in every phase: "← Lessons" and the exercise name."""
    lesson = st.session_state.get("current_lesson") or {}
    with st.container(key="ex_topbar"):
        back_col, title_col = st.columns([1, 12], vertical_alignment="center")
        # One exercise per lesson. Before the first review, leaving asks first (leave prompt).
        if back_col.button("← Lessons", key="back_to_lessons"):
            if review_state() in ("preparing", "playing"):
                review_page.request_leave(st.session_state.get("_snapshot_nonce", 0))
            if review_page.leave_prompt_needed(get_exercise_phase()):
                log_event("leave_prompt_shown")
                review_page.leave_dialog()  # Yes / No rerun the app; the dialog's X just closes it
            else:
                save_persistent_state()
                st.switch_page("pages/learning_path.py")
        title_col.markdown(f"**Exercise {lesson.get('number', '')}** · {md_text(lesson.get('topic', ''))}")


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
        # Step map, once per exercise: each step's cells, so the log shows which steps were started.
        steps = step_map(result)
        log_event("exercise_ready", n_steps=len(steps), steps=steps,
                  quality_passed=(result.get("quality_summary") or {}).get("quality_passed"))
        save_persistent_state()
        st.rerun()
    else:
        st.error("Could not generate exercise. Please try again.")
        st.button("Try again")  # the click's rerun is the retry (phase stays "loading"); no st.rerun(), or it generates twice
        # The top bar's "← Lessons" leaves the phase at "loading", so reopening retries.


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

    # Closed once the review has the attempt. The snapshot is still captured (edits typed after
    # the review still reach the log), but nothing is checked or counted.
    closed = bool(st.session_state.get("exercise_finished"))
    steps = plan.get("steps", [])

    nonce = st.session_state.get("_snapshot_nonce", 0)
    review_page.check_review_reload(nonce)
    snapshot, is_live = _capture_sheet_snapshot(nonce, lock=review_state() in ("preparing", "playing"))

    if is_live:
        # Fresh live value from the iframe — store it and mark the nonce as satisfied.
        st.session_state["_last_sheet_snapshot"] = snapshot
        st.session_state["_last_snapshot_nonce"] = nonce
        st.session_state["_snapshot_wait_count"] = 0
        if not closed:
            pending_type = (st.session_state.get("_pending_tutor_action") or {}).get("type")
            trigger = {"check": "button", "review": "review"}.get(pending_type, "auto")
            _run_step_check(snapshot.get("raw_snapshot", {}), result, plan, trigger=trigger)
    elif snapshot and not st.session_state.get("_last_sheet_snapshot"):
        # Fallback only used when we have no prior snapshot at all.
        st.session_state["_last_sheet_snapshot"] = snapshot
    all_done = st.session_state.get("current_step_index", 0) >= len(steps) > 0

    # --- Layout ---
    sheets = spreadsheet_data.get("sheets", [])
    workbook = build_univer_multi_sheet_workbook(sheets, workbook_name="Exercise") if sheets else None
    # Depends only on the exercise, so the iframe HTML stays the same and never reloads.
    frame_h = frame_height(workbook, steps)
    left_col, right_col = st.columns([3, 2], gap="small")

    with left_col:
        if sheets:
            workbook_json = json.dumps(workbook)
            univer_html = get_univer_sheets_html(height="100%", workbook_data=workbook_json)
            # Stamp each cell edit with its lesson and exercise, so edits drained later keep them.
            # Ids go in before univer.js runs: the saved sheet is looked up at load.
            # The key is the exercise id: the Python copy of the sheet never changes within an exercise.
            lesson_id = (st.session_state.get("current_lesson") or {}).get("id")
            ex_id = st.session_state.get("exercise_id")
            sheet_key = ex_id
            univer_html = univer_html.replace(
                "<body>",
                f"<body><script>window.__LESSON_ID__ = {json.dumps(lesson_id)};"
                f"window.__EXERCISE_ID__ = {json.dumps(ex_id)};"
                f"window.__SHEET_KEY__ = {json.dumps(sheet_key)};</script>", 1)
            components.html(univer_html, height=frame_h, scrolling=False)
            # Visual hint: marks + caption drawn inside the live iframe, so a hint never reloads the sheet.
            hl = st.session_state.get("active_highlights")
            hinted = st.session_state.get("hinted_steps") or []
            hint_steps = plan.get("steps", [])
            if hl and ex_id and hinted and hinted[-1] < len(hint_steps):
                streamlit_js_eval(js_expressions=review_page._call_js("showHintMarks", _hint_payload(result, hint_steps, hinted[-1])),
                                  key=f"show_hint_{ex_id}_{len(hinted)}")
            review_page.mount_review_js()
        else:
            st.warning("No spreadsheet data available.")

    with right_col:
        with st.container(key="tutor_panel"):
            # CSS only, so a taller window grows the frame without changing the iframe arguments (no reload).
            # The panel is capped at the window height and stays in view (sticky); only the chat scrolls.
            fh = f"max({frame_h}px, calc(100vh - {FRAME_VIEWPORT_GAP}px))"
            st.markdown(f"<style>.st-key-tutor_panel{{height:calc(100vh - {FRAME_VIEWPORT_GAP}px)}}"
                        f'.st-key-ex_frame iframe[data-testid="stIFrame"]{{height:{fh}!important}}</style>', unsafe_allow_html=True)
            pending = st.session_state.get("_pending_tutor_action")
            rs = review_state()
            # Browsing and folding stay on after the review; off while it plays or an action waits.
            nav_off = pending is not None or rs in ("preparing", "playing")
            off = pending is not None or closed or rs is not None
            first = st.session_state.get("current_step_index", 0)
            if st.session_state.get("shown_step") is None:
                st.session_state["shown_step"] = shown_after_check(None, steps, st.session_state.get("solved_steps", []),
                                                                   st.session_state.get("cell_results", {}), "auto")
            shown = min(st.session_state["shown_step"], max(len(steps) - 1, 0))

            _render_scenario(plan, nav_off)
            _render_step(plan, shown, first, nav_off, off, nonce)
            _render_chat(st.session_state["exercise_messages"])

            with st.container(key="panel_bottom"):
                _render_actions(pending, nonce, closed)
                review_page.render_review_note()
                review_page.render_after_review()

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

                    is_review = pending.get("type") == "review"
                    if fresh_nonce_ready or wait_count >= 3:
                        with st.spinner(review_page.PREPARING_TEXT if is_review else "Thinking..."):
                            _execute_pending_action(pending, plan, result)
                        st.session_state["_pending_tutor_action"] = None
                        st.session_state["_snapshot_wait_count"] = 0
                        st.rerun()
                    else:
                        st.session_state["_snapshot_wait_count"] = wait_count + 1
                        if not is_review:  # the review note already says the tutor is preparing
                            st.caption("Capturing spreadsheet state...")
                else:
                    chat_off = rs in ("preparing", "playing") or (closed and rs != "done")
                    if prompt := st.chat_input("Ask the tutor...", disabled=chat_off):
                        st.session_state["_check_feedback"] = None
                        st.session_state["exercise_messages"].append({"role": "user", "content": prompt, "step": shown})
                        log_event("chat_message", where="exercise", role="user", text=prompt, shown_step=shown)
                        _queue({"type": "chat", "prompt": prompt, "shown_step": shown}, nonce)

                # Finish Exercise: clickable at any time, also with open steps. Same as Show answer: it ends
                # the lesson and starts the tutor's review of every step.
                if closed and rs in (None, "done"):
                    st.caption("Exercise finished. Use ← Lessons to go on.")
                elif all_done and rs is None:
                    st.caption("All steps done. Click Finish Exercise to end the lesson.")
                solved = set(st.session_state.get("solved_steps", [])) | set(st.session_state.get("answered_steps", []))
                with st.container(key="finish_row"):
                    fcol, ncol = st.columns([1, 3], vertical_alignment="center")
                    if fcol.button("Finish Exercise", help=REVIEW_HELP, disabled=off):
                        review_page.start_review("finish", nonce)
                    ncol.markdown(f"{len([i for i in solved if i < len(steps)])} of {len(steps)} done")

                # An exercise that failed the quality check can be replaced, until the lesson is done.
                # `is False`: None (mock data, old stores) shows no button. Also hidden once every
                # step is done (a new exercise would throw that work away) and after Finish.
                lesson_id = (st.session_state.get("current_lesson") or {}).get("id")
                if (result.get("quality_summary") or {}).get("quality_passed") is False \
                        and not (st.session_state.get("lessons_done") or {}).get(lesson_id) \
                        and not all_done and not closed and rs is None:
                    st.caption("If this exercise looks wrong, you can get a new one.")
                    if st.button("Get a new exercise", disabled=(pending is not None)):
                        old_ex = st.session_state.get("exercise_id")
                        # Logged at the click, before the reset (exercise = the old id), so the
                        # wait for the new exercise can be left out of lesson time; also when generation then fails.
                        log_event("new_exercise_requested", old_exercise=old_ex, reason="quality")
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
    with st.container(key="ex_frame"):
        render_toolbar()
        phase = get_exercise_phase()
        if phase == "loading":
            render_loading()
        elif phase == "exercising":
            render_exercising()


render_exercise()
