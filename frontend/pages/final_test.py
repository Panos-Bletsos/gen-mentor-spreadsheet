"""Final test page: rules -> running -> end. No AI, no chat, no hints.

All logic lives in utils/final_test.py; this page only renders, captures the sheet and logs.
Snapshot on navigate: a Prev/Next/Submit click sets `pending` and bumps the nonce, the capture JS
(key ft_snap_{nonce}_{item}) commits an open cell edit in that item's iframe and returns
{item, snapshot, edits, drain}; only then is the navigation applied, so the iframe swaps after
the capture. Every new key also captures once (entry capture, and recovery after a reload).
"""
import html as _html
import json
import time

import streamlit as st
import streamlit.components.v1 as components
from streamlit_js_eval import streamlit_js_eval

import config
from assets.js.univer_sheets import get_univer_sheets_html
from utils import final_test as ft
from utils.event_log import edits_to_events, log_event
from utils.sheet_data_parser import a1_to_rowcol, build_univer_multi_sheet_workbook, frame_height
from utils.state import initialize_session_state, save_persistent_state

SNAPSHOT_PATH = config.user_data_dir / "final_test_snapshot.json"
END_TEXT = "Test submitted, thank you. Please tell the researcher."

initialize_session_state()

# Not confirmed yet (no state): the test is started only from the Learning Path dialog.
if not ft.is_locked(st.session_state.get("final_test")):
    st.switch_page("pages/learning_path.py")
    st.stop()

st.markdown("<style>" + open("./assets/css/main.css").read() + "</style>", unsafe_allow_html=True)
st.markdown(
    "<style>"
    ".st-key-ft_item *{box-sizing:border-box;max-width:100%}"
    '[data-testid="stLogo"],[data-testid="stSidebarCollapsedControl"],section[data-testid="stSidebar"]{display:none}'
    'div[data-testid="stMainBlockContainer"]{padding:.75rem 1.25rem 1rem!important;max-width:100%!important}'
    # The capture helper (streamlit_js_eval) takes no space.
    '[data-testid="stElementContainer"]:has(> iframe[data-testid="stCustomComponentV1"])'
    "{position:absolute!important;width:1px!important;height:0!important;overflow:hidden}"
    '[data-testid="stMainBlockContainer"] [data-testid="stElementContainer"]:has(> .stMarkdown style){display:none}'
    ".st-key-ft_item{background:#f5f6f8;border:1px solid #e4e6ea;border-radius:8px;padding:8px 12px;gap:4px}"
    ".ft-task{font-size:15px;font-weight:600;line-height:1.4}"
    ".ft-cell{font-family:Menlo,Consolas,monospace;background:#fff3cd;border:1px solid #e0b100;border-radius:4px;padding:0 4px}"
    ".ft-clock{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;text-align:right}"
    ".ft-clock.low{color:#b42318}.ft-warn{color:#b42318;font-size:12px;font-weight:600;text-align:right}"
    "</style>",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

@st.cache_data
def _items():
    return ft.load_items()


def _send(events):
    for t, f in events:
        log_event(t, state={}, **f)


def _after(s, events):
    """Log a transition's events; on finalize write the snapshot file. Saves state."""
    _send(events)
    if s.get("phase") == "done":
        ft.write_snapshots(s, SNAPSHOT_PATH)
    save_persistent_state()


def _workbook(item):
    """The item's workbook, with the answer cell filled with the highlight colour (stays in the sheet)."""
    wb = build_univer_multi_sheet_workbook(item["spreadsheet_data"]["sheets"], workbook_name="Final test")
    by_name = {sh["name"]: sh for sh in wb["sheets"].values()}
    for g in ft.answer_highlight(item):
        sheet = by_name.get(g["sheet"])
        if not sheet:
            continue
        for a1 in g["ranges"]:
            r, c = a1_to_rowcol(a1)
            cell = sheet["cellData"].setdefault(str(r), {}).setdefault(str(c), {})
            style = cell.get("s") if isinstance(cell.get("s"), dict) else {}
            border = {"s": 2, "cl": {"rgb": "#e0b100"}}
            cell["s"] = {**style, "bg": {"rgb": g["color"]}, "bd": {"t": border, "b": border, "l": border, "r": border}}
    return wb


_SNAP_JS = """
new Promise(function (resolve) {
    var n = 0, want = __ITEM__;
    var t = setInterval(function () {
        var iframes = window.parent.document.querySelectorAll('iframe'), win = null;
        for (var i = 0; i < iframes.length; i++) {
            try {
                var w = iframes[i].contentWindow;
                if (w && w.__TEST_ITEM__ === want && typeof w.getWorkbookSnapshot === 'function' &&
                    w.univerAPI && w.univerAPI.getActiveWorkbook()) { win = w; break; }
            } catch (e) {}
        }
        if (!win) { if (++n > 120) { clearInterval(t); resolve(null); } return; }
        clearInterval(t);
        var c = null;
        try { c = (typeof win.commitEdit === 'function') ? win.commitEdit() : null; } catch (e) {}
        Promise.resolve(c).catch(function () {}).then(function () {
            try {
                var snapshot = win.getWorkbookSnapshot();
                var edits = (typeof win.takeEdits === 'function') ? win.takeEdits() : [];
                return JSON.stringify({item: want, snapshot: snapshot, edits: edits,
                                       drain: Date.now() + '-' + Math.random()});
            } catch (e) { return null; }
        }).then(resolve, function () { resolve(null); });
    }, 500);
})
"""


def _capture(s, items):
    """Capture the current item's sheet; apply a waiting navigation once its snapshot is in."""
    item_id = ft.current_item_id(s)
    raw = streamlit_js_eval(js_expressions=_SNAP_JS.replace("__ITEM__", json.dumps(item_id)),
                            key=f"ft_snap_{s['nonce']}_{item_id}")
    if not raw or not isinstance(raw, str):
        return
    try:
        cap = json.loads(raw)
    except ValueError:
        return
    if not isinstance(cap, dict):
        return
    # Drain on every capture, even one for another item: edits must never be lost.
    events, other = ft.drain_edits(s, cap.get("edits") or [], cap.get("drain"))
    _send(events)
    for e in edits_to_events(other):
        log_event("cell_edit", **e)
    new_snap = cap.get("item") == ft.current_item_id(s) and s["snapshots"].get(cap["item"]) != cap.get("snapshot")
    if new_snap:
        ft.accept_snapshot(s, cap["item"], cap.get("snapshot"))
    if ft.pending_ready(s, cap):
        _after(s, ft.apply_pending(s, items, time.time()))
        st.rerun()
    elif new_snap or events or other:
        save_persistent_state()


def _nav(s, action):
    ft.request_nav(s, action, time.time())
    st.session_state["_ft_confirm"] = False
    save_persistent_state()
    st.rerun()


# ---------------------------------------------------------------------------
# screens
# ---------------------------------------------------------------------------

def render_rules(s, items):
    st.title("Final test")
    minutes = round(ft.duration_s() / 60)
    st.markdown(
        f"- You have **{minutes} minutes**. The clock starts when you click **Begin**.\n"
        f"- There are **{len(items)} questions**, one per page. You can go back and forth with **Prev** and **Next**.\n"
        "- Each question names **one answer cell**, marked yellow on the sheet. Write your formula there.\n"
        "- No AI tutor, no chat and no hints during the test.\n"
        "- When you are done, click **Submit test**. You can submit only once.\n"
        "- When the clock reaches 00:00, the test is submitted for you.\n"
        "- You will not see a score."
    )
    if st.button("Begin", type="primary"):
        _after(s, ft.begin(s, time.time()))
        st.rerun()


@st.fragment(run_every=1)
def render_clock():
    s = st.session_state.get("final_test")
    if not s or s.get("phase") != "running":
        return
    now = time.time()
    if ft.expired(s, now) and s.get("pending") not in ("submit", "timeout"):
        ft.request_nav(s, "timeout", now)
        save_persistent_state()
        st.rerun()
    if ft.pending_stale(s, now):
        _after(s, ft.fallback(s, _items(), now))
        st.rerun()
    if ft.warning_due(s, now):
        _after(s, ft.show_warning(s))
    left = ft.time_left(s, now)
    low = left <= ft.WARNING_AT_S
    # One line, so the warning never pushes the sheet down while someone is typing.
    note = '<div class="ft-warn">5 min or less left</div>' if low else ""
    st.markdown(f'<div class="ft-clock{" low" if low else ""}">{ft.format_clock(left)}</div>{note}', unsafe_allow_html=True)


def render_running(s, items):
    by_id = {it["id"]: it for it in items}
    _capture(s, items)
    item_id = ft.current_item_id(s)
    item = by_id[item_id]
    idx, n = s["index"], len(s["order"])
    busy = bool(s.get("pending"))

    head, clock = st.columns([4, 1], vertical_alignment="center")
    head.markdown(f"### Final test · Question {idx + 1} of {n}")
    with clock:
        render_clock()

    with st.container(key="ft_item"):
        st.markdown(f"**{item['title']}**")
        st.markdown(item["story"])
        cell = item["answer_cells"][0]
        st.markdown(f'<div class="ft-task">{_html.escape(item["task"])}</div>'
                    f'<div>Answer cell: <span class="ft-cell">{item["answer_sheet"]}!{cell}</span></div>',
                    unsafe_allow_html=True)

    c_prev, c_next, c_sub, c_msg = st.columns([1, 1, 1.4, 4], vertical_alignment="center")
    if c_prev.button("◀ Prev", disabled=busy or idx == 0, use_container_width=True):
        _nav(s, "prev")
    if c_next.button("Next ▶", disabled=busy or idx >= n - 1, use_container_width=True):
        _nav(s, "next")
    if not st.session_state.get("_ft_confirm"):
        if c_sub.button("Submit test", type="primary", disabled=busy, use_container_width=True):
            st.session_state["_ft_confirm"] = True
            st.rerun()
        if busy:
            c_msg.caption("Saving your answer...")
    else:
        with c_msg:
            st.markdown("Submit now? You cannot change your answers after this.")
            yes, no = st.columns(2)
            if yes.button("Yes, submit", type="primary", disabled=busy):
                _nav(s, "submit")
            if no.button("Cancel", disabled=busy):
                st.session_state["_ft_confirm"] = False
                st.rerun()

    wb = _workbook(item)
    html = get_univer_sheets_html(height="100%", workbook_data=json.dumps(wb))
    # Ids go in before univer.js runs: own localStorage slot per item, edits stamped with the item id.
    html = html.replace(
        "<body>",
        "<body><script>window.__LESSON_ID__ = null;"
        f"window.__EXERCISE_ID__ = {json.dumps(item_id)};"
        f"window.__TEST_ITEM__ = {json.dumps(item_id)};"
        f"window.__SHEET_KEY__ = {json.dumps(item_id)};"
        f"window.__SHEET_STORE__ = {json.dumps(ft.sheet_key(item, s['run_id']))};</script>", 1)
    components.html(html, height=frame_height(wb, [ft.item_step(item)]), scrolling=False)


def render_done():
    st.title("Final test")
    st.success(END_TEXT)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def render_final_test():
    s = st.session_state["final_test"]
    items = _items()
    if s["phase"] == "rules":
        render_rules(s, items)
    elif s["phase"] == "running":
        render_running(s, items)
    else:
        render_done()


render_final_test()
