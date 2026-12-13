"""Guard against unpinned CDN URLs in the Univer iframe.

An unpinned unpkg URL broke the sheet when @univerjs/presets 1.x dropped lib/umd.
Every unpkg URL must name an exact X.Y.Z version, and all @univerjs packages must match.
"""
import re
import sys
from pathlib import Path

FRONTEND = Path(__file__).parents[1]
sys.path.insert(0, str(FRONTEND))

URL_RE = re.compile(r"https://unpkg\.com/([^\"'\s>]+)")
PINNED_RE = re.compile(r"^(@[^/]+/)?[^/@]+@\d+\.\d+\.\d+(/|$)")
UNIVER_VERSION_RE = re.compile(r"^@univerjs/[^/@]+@(\d+\.\d+\.\d+)")


def check_pins(html):
    paths = URL_RE.findall(html)
    assert paths, "no unpkg URLs found"
    unpinned = [p for p in paths if not PINNED_RE.match(p)]
    assert not unpinned, f"unpinned unpkg URLs: {unpinned}"
    univer_versions = {m.group(1) for p in paths if (m := UNIVER_VERSION_RE.match(p))}
    assert len(univer_versions) == 1, f"@univerjs versions differ or missing: {univer_versions}"


def test_index_html_pins():
    check_pins((FRONTEND / "assets" / "univer" / "index.html").read_text(encoding="utf-8"))


def test_built_html_pins():
    from assets.js.univer_sheets import get_univer_sheets_html

    html = get_univer_sheets_html()
    assert "@univerjs/presets@" in html
    check_pins(html)


def test_univer_restores_saved_sheet():
    """The iframe loads this browser's saved sheet first and saves after every change."""
    js = (FRONTEND / "assets" / "univer" / "univer.js").read_text(encoding="utf-8")
    assert "createWorkbook(_savedSheet() ||" in js
    assert js.index("var SHEET_STORE") < js.index("(function () {")
    assert "setupSheetSave();" in js
    assert "function showHint" in js and ".highlight(" in js
    assert "setBackgroundColor" not in js


def test_plain_sheet_has_no_sheet_key():
    from assets.js.univer_sheets import get_univer_sheets_html

    assert "__SHEET_KEY__ =" not in get_univer_sheets_html()


def test_univer_logs_bulk_edits():
    """Paste, fill-down and Delete are logged from their set-range-values mutations."""
    js = (FRONTEND / "assets" / "univer" / "univer.js").read_text(encoding="utf-8")
    assert '"sheet.command.set-range-values"' in js  # typed edits
    assert '"sheet.mutation.set-range-values"' in js
    assert "onBeforeCommandExecute" in js
    m = re.search(r"var BULK_EDIT = /(.+)/;", js)
    assert m, "BULK_EDIT regex missing"
    bulk = re.compile(m.group(1))
    for cmd in ("sheet.command.paste-by-short-key", "sheet.command.paste",
                "sheet.command.auto-fill", "sheet.command.clear-selection-content"):
        assert bulk.match(cmd), cmd
    for cmd in ("sheet.command.set-range-values", "sheet.command.set-style", "univer.command.undo"):
        assert not bulk.match(cmd), cmd
    m = re.search(r"var CMD_SKIP = /(.+)/;", js)
    assert m, "CMD_SKIP regex missing"
    skip = re.compile(m.group(1))
    for cmd in ("doc.command-replace-snapshot", "doc.command.insert-text",
                "sheet.mutation.set-range-values", "sheet.operation.set-activate-cell-edit"):
        assert skip.search(cmd), cmd
    for cmd in ("sheet.command.auto-fill", "sheet.command.paste", "sheet.command.set-range-values",
                "univer.command.undo", "univer.command.redo"):
        assert not skip.search(cmd), cmd
    assert "!CMD_SKIP.test(cmd.id)" in js
    for n in ("var BULK_EDIT", "var BULK_MAX", "var _lastCmd", "var CMD_SKIP"):
        assert js.index(n) < js.index("(function () {"), n


def test_bulk_edit_logged_once_per_command():
    """Fill-down's extra passes and formula results after a bulk edit are not logged again."""
    js = (FRONTEND / "assets" / "univer" / "univer.js").read_text(encoding="utf-8")
    assert 'if (_logBulk(cmd.params || {})) _lastCmd = "";' in js
    body = js[js.index("function _logBulk"):js.index("function setupEditLog")]
    assert body.count("return false;") == 1
    assert body.count("return true;") == 2
    assert "if (!cells.length || cells.length > BULK_MAX) return;" not in js


def _js():
    return (FRONTEND / "assets" / "univer" / "univer.js").read_text(encoding="utf-8")


def test_player_functions_present():
    js = _js()
    for fn in ("function lockForReview", "function startReview", "function jumpToReviewEnd",
               "function reviewEvents", "function takeReviewEvents", "function reviewActive"):
        assert fn in js, fn
    assert js.index('var REVIEW_STORE = "gm_review_queue"') < js.index("(function () {")


def test_tutor_writes_skipped_at_command_time():
    js = _js()
    body = js[js.index("function setupEditLog"):]
    handler = body[body.index("onCommandExecuted(function (cmd) {"):]
    flag = handler.index("window.__PLAYBACK__")
    assert flag < handler.index("_logBulk(")                              # before the bulk branch
    assert flag < handler.index('"sheet.command.set-range-values"')      # before the typed-edit branch
    before = body[body.index("onBeforeCommandExecute"):body.index("onCommandExecuted")]
    assert "window.__PLAYBACK__" in before                                # _lastCmd not set during playback


def test_player_selection_not_the_students():
    js = _js()
    body = js[js.index("function getActiveCellPosition"):]
    assert body.index("reviewActive()") < body.index("getSelection()")


def test_review_hides_formula_popup():
    """Univer's formula help popup would cover the tutor's typing, so it is hidden while body.review-on."""
    from assets.js.univer_sheets import get_univer_sheets_html

    assert 'body.review-on [class~="univer-w-[250px]"]' in get_univer_sheets_html()


def test_visual_hint_present():
    """Get a hint draws review-style marks with the caption bubble, without the review lock or a layout change."""
    from assets.js.univer_sheets import get_univer_sheets_html

    js = _js()
    assert "function showHintMarks" in js and "function hideHintMarks" in js
    html = get_univer_sheets_html()
    assert "body.hint-on #rv-bubble" in html
    assert "body.hint-on #app" not in html and "body.hint-on #rv-bar" not in html


def test_review_wheel_scrolls_but_does_not_zoom():
    """The student may scroll the grid during the review; ctrl/cmd + wheel (zoom) stays blocked."""
    from assets.js.univer_sheets import get_univer_sheets_html

    js = _js()
    blocked = js[js.index("var _RV_BLOCKED = ["):]
    blocked = blocked[:blocked.index("];")]
    assert '"wheel"' not in blocked
    guard = js[js.index("function _rvBlock"):js.index("var _RV_BLOCKED")]
    assert 'e.type === "wheel" && !e.ctrlKey && !e.metaKey' in guard
    assert "pointer-events: none" in get_univer_sheets_html().split("body.review-on #rv-shield")[1].split("}")[0]


def test_review_bubble_and_click_next():
    """No autoplay: Next after every beat (pulsing rv-ready), no Pause button, no reading-time waits."""
    from assets.js.univer_sheets import get_univer_sheets_html

    js = _js()
    assert "rv-pause" not in js and "_rvTogglePause" not in js and "_rvReadMs" not in js
    assert 'ui.bubble.id = "rv-bubble"' in js and 'id="rv-caption-text"' in js
    assert "function _rvPlaceBubble" in js and "function _rvBeatStarts" in js
    assert '"beat_shown"' in js and '"next_clicked"' in js
    assert '"rv-ready"' in js and "rv-next-pulse" in get_univer_sheets_html()
    assert "commit: 1" in js[js.index("var _RV_SWITCHERS"):]


def test_sheet_store_per_item():
    """Final test: window.__SHEET_STORE__ gives each item its own saved-sheet slot; lessons keep gm_sheet."""
    js = _js()
    assert 'function _sheetStore() { return window.__SHEET_STORE__ || SHEET_STORE; }' in js
    assert 'var SHEET_STORE = "gm_sheet";' in js
    assert js.index("function _sheetStore") < js.index("(function () {")
    assert "localStorage.getItem(_sheetStore())" in js and "localStorage.setItem(_sheetStore()," in js
    assert "localStorage.getItem(SHEET_STORE)" not in js and "localStorage.setItem(SHEET_STORE" not in js


def test_commit_edit_no_lock():
    """Final test Prev/Next/Submit: commitEdit() saves a half-typed cell, with no review lock or banner."""
    js = _js()
    body = js[js.index("function commitEdit() {"):]
    body = body[:body.index("\n}\n")]
    assert "endEditingAsync(true).then(_rvCalc)" in body
    for banned in ("_rvSetLock", "_rvBoard", "__PLAYBACK__", "_rv.locked"):
        assert banned not in body, banned
