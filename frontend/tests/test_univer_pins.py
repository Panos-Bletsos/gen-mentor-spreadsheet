"""Guard against unpinned CDN URLs in the Univer iframe (G-01).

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
    """Q-09: the iframe loads this browser's saved sheet first and saves after every change."""
    js = (FRONTEND / "assets" / "univer" / "univer.js").read_text(encoding="utf-8")
    assert "createWorkbook(_savedSheet() ||" in js
    assert js.index("var SHEET_STORE") < js.index("(function () {")
    assert js.index("setupSheetSave();") > js.index("applyHighlights(window.__HIGHLIGHTS__)")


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
