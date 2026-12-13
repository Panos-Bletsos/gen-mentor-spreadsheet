var univerAPI;
var SHEET_STORE = "gm_sheet";  // {key: "<exercise id>", snap}
function _sheetStore() { return window.__SHEET_STORE__ || SHEET_STORE; }   // final test: one slot per item
// Paste, fill-down and Delete write cells through set-range-values mutations, not the command.
var BULK_EDIT = /^sheet\.command\.(paste[\w-]*|auto-fill|clear-selection-content)$/;
var BULK_MAX = 500;
var _lastCmd = "";
var CMD_SKIP = /^doc\.|\.(mutation|operation)\./;  // editor (doc.*) commands run inside fill-down; undo must still reset _lastCmd
var REVIEW_STORE = "gm_review_queue";  // tutor review events (slide_viewed, ...) until takeReviewEvents()

(function () {
    var createUniver = UniverPresets.createUniver;
    var LocaleType = UniverCore.LocaleType;
    var mergeLocales = UniverCore.mergeLocales;
    var UniverSheetsCorePreset = UniverPresetSheetsCore.UniverSheetsCorePreset;

    var result = createUniver({
        locale: LocaleType.EN_US,
        locales: {
            [LocaleType.EN_US]: mergeLocales(UniverPresetSheetsCoreEnUS),
        },
        presets: [UniverSheetsCorePreset({
            footer: { sheetBar: true, statisticBar: false, menus: false, zoomSlider: false,
                      addSheetButtonConfig: { show: false } },
        })],
    });

    univerAPI = result.univerAPI;
    univerAPI.createWorkbook(_savedSheet() || window.__WORKBOOK_DATA__ || { name: "GenMentor Sheet" });

    // --- Selection / focus tracking ---
    setupSelectionTracking();

    // --- Cell-edit log: committed edits queue in localStorage until takeEdits() ---
    setupEditLog();

    // --- Saved sheet: a reload shows every edit ---
    setupSheetSave();
})();

/** The workbook this browser saved for the current exercise and hint count, else null. */
function _savedSheet() {
    var key = window.__SHEET_KEY__;
    if (!key) return null;
    try { var s = JSON.parse(localStorage.getItem(_sheetStore()) || "null");
          return s && s.key === key ? s.snap : null; } catch (e) { return null; }
}

/** Save the workbook after every sheet change, so a reload shows every edit. */
function setupSheetSave() {
    var key = window.__SHEET_KEY__;
    if (!key) return;
    function save() {
        try { localStorage.setItem(_sheetStore(), JSON.stringify({ key: key, snap: univerAPI.getActiveWorkbook().save() })); }
        catch (e) { console.warn("sheet save:", e); }
    }
    univerAPI.onCommandExecuted(function (cmd) {
        if (cmd && /^sheet\.(command|mutation)\./.test(cmd.id)) save();
    });
    window.addEventListener("pagehide", save);
}

var EDIT_KEY = "gm_edit_queue";

function _readQueue() {
    try { return JSON.parse(localStorage.getItem(EDIT_KEY) || "[]"); } catch (e) { return []; }
}

function _pushEdit(e) {
    try { var q = _readQueue(); q.push(e); localStorage.setItem(EDIT_KEY, JSON.stringify(q)); } catch (err) {}
}

/** Return and clear the queued cell edits (called by the snapshot JS in exercise.py). */
function takeEdits() {
    var q = _readQueue();
    try { localStorage.removeItem(EDIT_KEY); } catch (e) {}
    return q;
}

/** Log the content cells of the first set-range-values mutation of a bulk edit command; returns true once handled. */
function _logBulk(p) {
    var cells = [], data = p.cellValue || {};
    Object.keys(data).some(function (r) {
        return Object.keys(data[r] || {}).some(function (c) {
            var cell = data[r][c];
            if (cell && typeof cell === "object" && ("v" in cell || "f" in cell || "si" in cell || "p" in cell))
                cells.push([parseInt(r, 10), parseInt(c, 10)]);
            return cells.length > BULK_MAX;
        });
    });
    if (!cells.length) return false;
    if (cells.length > BULK_MAX) return true;   // too big to log; still ends this command's logging
    setTimeout(function () {
        try {
            var wb = univerAPI.getActiveWorkbook();
            var ws = (p.subUnitId && wb.getSheetBySheetId) ? wb.getSheetBySheetId(p.subUnitId) : null;
            ws = ws || wb.getActiveSheet();
            var r0 = Infinity, c0 = Infinity, r1 = -1, c1 = -1;
            cells.forEach(function (x) {
                r0 = Math.min(r0, x[0]); c0 = Math.min(c0, x[1]);
                r1 = Math.max(r1, x[0]); c1 = Math.max(c1, x[1]);
            });
            var range = ws.getRange(r0, c0, r1 - r0 + 1, c1 - c0 + 1);
            var fs = range.getFormulas(), vs = range.getValues();
            var sheetName = ws.getSheetName ? ws.getSheetName() : null;
            var now = Date.now();
            cells.forEach(function (x) {
                var f = fs[x[0] - r0] && fs[x[0] - r0][x[1] - c0];
                var v = vs[x[0] - r0] ? vs[x[0] - r0][x[1] - c0] : undefined;
                _pushEdit({ t_ms: now, lesson: window.__LESSON_ID__ || null,
                            exercise: window.__EXERCISE_ID__ || null, sheet: sheetName,
                            cell: columnIndexToLetter(x[1]) + (x[0] + 1),
                            f: f || null, v: (v === "" || v === undefined) ? null : v });
            });
        } catch (e) { console.warn("bulk edit log:", e); }
    }, 0);
    return true;
}

function setupEditLog() {
    try {
        if (univerAPI.onBeforeCommandExecute) univerAPI.onBeforeCommandExecute(function (cmd) {
            if (window.__PLAYBACK__) return;   // tutor writes during the review are not the student's
            if (cmd && cmd.id && !CMD_SKIP.test(cmd.id)) _lastCmd = cmd.id;
        });
        univerAPI.onCommandExecuted(function (cmd) {
            if (window.__PLAYBACK__) { _lastCmd = ""; return; }   // checked at command time, not in the bulk timeout
            try {
                if (cmd && cmd.id === "sheet.mutation.set-range-values" && BULK_EDIT.test(_lastCmd)) {
                    // One log per command: fill-down's later write/si passes and the formula engine's
                    // result mutation (K2 = SUM(F2:F4)) must not log again. Values are read one tick later.
                    if (_logBulk(cmd.params || {})) _lastCmd = "";
                    return;
                }
                if (!cmd || cmd.id !== "sheet.command.set-range-values") return;
                var p = cmd.params || {};
                var wb = univerAPI.getActiveWorkbook();
                var ws = (p.subUnitId && wb.getSheetBySheetId) ? wb.getSheetBySheetId(p.subUnitId) : null;
                ws = ws || wb.getActiveSheet();
                var sheetName = ws.getSheetName ? ws.getSheetName() : null;
                var range = p.range;
                if (!range) {
                    var pos = getActiveCellPosition();
                    range = pos ? { startRow: pos.row, startColumn: pos.col } : null;
                }
                if (!range || !p.value) return;
                // value is one cell {f, v, ...} or a matrix value[row][col] in absolute sheet coordinates.
                var cells = [];
                if ("v" in p.value || "f" in p.value || "p" in p.value || "s" in p.value) {
                    cells.push([range.startRow, range.startColumn, p.value]);
                } else {
                    Object.keys(p.value).forEach(function (r) {
                        Object.keys(p.value[r] || {}).forEach(function (c) {
                            cells.push([parseInt(r, 10), parseInt(c, 10), p.value[r][c]]);
                        });
                    });
                }
                var now = Date.now();
                cells.forEach(function (x) {
                    var cell = x[2] || {};
                    if (!cell.f && cell.v === undefined) return;  // style-only change
                    _pushEdit({ t_ms: now, lesson: window.__LESSON_ID__ || null,
                                exercise: window.__EXERCISE_ID__ || null, sheet: sheetName,
                                cell: columnIndexToLetter(x[1]) + (x[0] + 1),
                                f: cell.f || null, v: cell.v === undefined ? null : cell.v });
                });
            } catch (e) { console.warn("edit log:", e); }
        });
    } catch (e) { console.warn("edit log setup failed:", e); }
}

/**
 * Convert a 0-based column index to a spreadsheet column letter (0 → A, 25 → Z, 26 → AA, …)
 */
function columnIndexToLetter(index) {
    var letter = "";
    var n = index;
    while (n >= 0) {
        letter = String.fromCharCode((n % 26) + 65) + letter;
        n = Math.floor(n / 26) - 1;
    }
    return letter;
}

/**
 * Get the current active cell position.
 * Returns { row, col, rowDisplay, colLetter, cellRef } or null.
 */
function getActiveCellPosition() {
    if (reviewActive()) return null;   // the player's selections are not the student's
    try {
        var workbook = univerAPI.getActiveWorkbook();
        if (!workbook) return null;
        var sheet = workbook.getActiveSheet();
        if (!sheet) return null;
        var selection = sheet.getSelection();
        if (!selection) return null;
        var range = selection.getActiveRange();
        if (!range) return null;

        var row = range.getRow();        // 0-based
        var col = range.getColumn();     // 0-based
        var colLetter = columnIndexToLetter(col);
        var cellRef = colLetter + (row + 1); // e.g. "B3"
        var sheetName = sheet.getSheetName ? sheet.getSheetName()
                      : (sheet.getName ? sheet.getName() : null);

        return {
            sheetName: sheetName,        // active tab name — used by tutor for targeting
            row: row,
            col: col,
            rowDisplay: row + 1,         // 1-based for display
            colLetter: colLetter,
            cellRef: cellRef,
        };
    } catch (e) {
        console.warn("Could not read active cell:", e);
        return null;
    }
}

/**
 * Wire up a listener that fires whenever the selection changes
 * and updates the cell-info display.
 */
function setupSelectionTracking() {
    var cellInfoEl = document.getElementById("cell-info");

    function updateCellInfo() {
        var pos = getActiveCellPosition();
        if (!cellInfoEl) return;
        
        if (!pos) {
            cellInfoEl.innerHTML = 'Click on a cell to see its position';
            return;
        }

        // Update the cell info display
        cellInfoEl.innerHTML = '<code class="ref">' + pos.cellRef + '</code> Row ' + pos.rowDisplay +
            ', Column ' + pos.colLetter;
    }

    try {
        var workbook = univerAPI.getActiveWorkbook();
        if (workbook) {
            workbook.onSelectionChange(function (_selection) {
                updateCellInfo();
            });
        }
        // Initial update
        updateCellInfo();
    } catch (e) {
        console.warn("Could not register selection listener:", e);
    }
}

/**
 * Parse an A1-notation range string into {r1, c1, r2, c2} (0-based).
 * Handles single cells ("C2") and ranges ("C2:C11").
 */
function _parseA1Range(a1) {
    var m = a1.match(/^([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?$/);
    if (!m) return null;
    function colToIdx(s) {
        s = s.toUpperCase();
        var n = 0;
        for (var i = 0; i < s.length; i++) n = n * 26 + s.charCodeAt(i) - 64;
        return n - 1; // 0-based
    }
    var r1 = parseInt(m[2], 10) - 1;
    var c1 = colToIdx(m[1]);
    var r2 = m[3] ? parseInt(m[4], 10) - 1 : r1;
    var c2 = m[3] ? colToIdx(m[3]) : c1;
    return { r1: r1, c1: c1, r2: r2, c2: c2 };
}

/**
 * Find a sheet by tab name. Returns null (never falls back to active sheet)
 * so callers can skip painting rather than silently target the wrong tab.
 */
function _findSheetByName(workbook, name) {
    try {
        var sheets = workbook.getSheets ? workbook.getSheets() : [];
        for (var i = 0; i < sheets.length; i++) {
            var s = sheets[i];
            var sName = s.getSheetName ? s.getSheetName() : (s.getName ? s.getName() : null);
            if (sName === name) return s;
        }
        // Strict: no match — warn with available names so bugs are visible
        var available = sheets.map(function(s) {
            return s.getSheetName ? s.getSheetName() : (s.getName ? s.getName() : "?");
        });
        console.warn("_findSheetByName: no sheet named '" + name + "'. Available: [" + available.join(", ") + "]");
    } catch (e) {}
    return null;
}

var _hintMarks = [];
/** Visual hint: canvas box over the step's cells. Not in save(), not a command, so not logged. */
function showHint(groups) {
    _hintMarks.forEach(function (d) { try { d.dispose(); } catch (e) {} });
    _hintMarks = [];
    var wb = univerAPI.getActiveWorkbook(), g = (groups || [])[0];   // one step = one sheet
    var ws = wb && g && _findSheetByName(wb, g.sheet);
    if (!ws) return false;
    wb.setActiveSheet(ws);            // highlight() draws on the active sheet only
    g.ranges.forEach(function (a1) {
        _hintMarks.push(ws.getRange(a1).highlight(
            { fill: "rgba(255,193,7,0.25)", stroke: "#f59e0b", strokeWidth: 2, widgets: {} }, null));
    });
    return true;
}

function getWorkbookSnapshot() {
    try {
        var workbook = univerAPI.getActiveWorkbook();
        if (workbook) {
            var snap = workbook.save();
            // Give every formula cell both f and its computed v. save() leaves filled-down
            // formulas as {si} with no f, and may not carry a fresh v.
            try {
                workbook.getSheets().forEach(function (ws) {
                    var sheet = snap.sheets[ws.getSheetId()];
                    var cellData = sheet && sheet.cellData;
                    if (!cellData) return;
                    var rows = 0, cols = 0;
                    Object.keys(cellData).forEach(function (r) {
                        rows = Math.max(rows, parseInt(r, 10) + 1);
                        Object.keys(cellData[r] || {}).forEach(function (c) {
                            cols = Math.max(cols, parseInt(c, 10) + 1);
                        });
                    });
                    if (!rows || !cols) return;
                    var range = ws.getRange(0, 0, rows, cols);
                    var fs = range.getFormulas();
                    var vs = range.getValues();
                    for (var r = 0; r < rows; r++) {
                        for (var c = 0; c < cols; c++) {
                            var f = fs[r] && fs[r][c];
                            if (!f) continue;
                            cellData[r] = cellData[r] || {};
                            var cell = cellData[r][c] = cellData[r][c] || {};
                            cell.f = f;
                            cell.v = vs[r] ? vs[r][c] : cell.v;
                        }
                    }
                });
            } catch (e) {
                console.warn("getWorkbookSnapshot: formula read failed, using plain save()", e);
            }
            return snap;
        }
    } catch (error) {
        console.error("Error getting workbook data:", error);
    }
    return null;
}

function downloadFile(content, filename, mimeType) {
    var blob = new Blob([content], { type: mimeType });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
}

function setStatus(text) {
    var status = document.getElementById("status");
    if (!status) {
        return;
    }
    status.textContent = text;
}

function clearStatusAfter(delayMs) {
    setTimeout(function () {
        setStatus("");
    }, delayMs);
}

function exportJSON() {
    var snapshot = getWorkbookSnapshot();
    if (!snapshot) {
        setStatus("No data to export.");
        return;
    }

    var jsonStr = JSON.stringify(snapshot, null, 2);
    downloadFile(jsonStr, "sheet_data.json", "application/json");
    setStatus("JSON exported!");
    clearStatusAfter(3000);
}

function exportCSV() {
    var snapshot = getWorkbookSnapshot();
    if (!snapshot || !snapshot.sheets) {
        setStatus("No data to export.");
        return;
    }

    var sheetId = Object.keys(snapshot.sheets)[0];
    var sheet = snapshot.sheets[sheetId];
    var cellData = sheet.cellData || {};

    var maxRow = -1;
    var maxCol = -1;

    for (var r in cellData) {
        var rowIdx = parseInt(r, 10);
        if (rowIdx > maxRow) {
            maxRow = rowIdx;
        }
        for (var c in cellData[r]) {
            var colIdx = parseInt(c, 10);
            if (colIdx > maxCol) {
                maxCol = colIdx;
            }
        }
    }

    if (maxRow < 0 || maxCol < 0) {
        setStatus("Sheet is empty.");
        return;
    }

    var rows = [];
    for (var i = 0; i <= maxRow; i++) {
        var cols = [];
        for (var j = 0; j <= maxCol; j++) {
            var cell = cellData[i] && cellData[i][j] ? cellData[i][j] : {};
            var val = cell.v !== undefined && cell.v !== null ? String(cell.v) : "";
            if (val.indexOf(",") !== -1 || val.indexOf('"') !== -1 || val.indexOf("\n") !== -1) {
                val = '"' + val.replace(/"/g, '""') + '"';
            }
            cols.push(val);
        }
        rows.push(cols.join(","));
    }

    downloadFile(rows.join("\n"), "sheet_data.csv", "text/csv");
    setStatus("CSV exported!");
    clearStatusAfter(3000);
}

/* ===================== Tutor review player =====================
 * Python drives it through streamlit_js_eval (utils/review_page.py, pages/exercise.py):
 *   lockForReview() -> Promise, startReview(payload), reviewEvents() -> Promise "ended",
 *   takeReviewEvents() -> [events], jumpToReviewEnd(payload), reviewActive().
 * Every tutor write runs with window.__PLAYBACK__ set, so setupEditLog never logs it.
 */
var REVIEW_COLORS = { amber: "#ff9f0a", blue: "#0071e3", green: "#34c759", red: "#ff3b30" };
var REVIEW_FILL = { amber: "rgba(255,159,10,0.15)", blue: "rgba(0,113,227,0.15)",
                    green: "rgba(52,199,89,0.15)", red: "rgba(255,59,48,0.15)" };
var SVG_NS = "http://www.w3.org/2000/svg";
var _rv = {
    locked: false, playing: false, allowEdit: false, payload: null, sig: null, replay: false,
    slide: 0, beat: 0, token: 0, ready: false, readyAt: 0, beatAt: 0, nextResolve: null, fast: false,
    marks: [], arrived: null, hold: null, markUntil: 0,
    endP: null, endResolve: null, lockP: null, editSub: null, ui: null, view: "", rafOn: false,
    anchor: null, ed: null,
};

function reviewActive() { return !!_rv && (_rv.locked || _rv.playing); }   // _rv is set after the IIFE runs

/* ---------- Visual hint: review-style marks + caption strip on the live sheet, nothing locked ---------- */
var _hint = { on: false, token: 0, timer: null, subs: [], sig: null };

/** Draw a hint ({sheet, caption, marks}) from tutor_help.hint_marks. True once handled (the page polls it). */
function showHintMarks(p) {
    if (reviewActive()) return true;   // a review owns the sheet: no hint marks on top of it
    var wb = univerAPI && univerAPI.getActiveWorkbook && univerAPI.getActiveWorkbook();
    var ws = wb && p && _findSheetByName(wb, p.sheet);
    if (!ws) return false;
    var sig = JSON.stringify(p);
    if (_hint.on && sig === _hint.sig) return true;
    hideHintMarks("new");
    _rvRemoveHint();
    var editing = false;
    try { editing = wb.isCellEditing(); } catch (e) {}
    if (wb.getActiveSheet().getSheetId() !== ws.getSheetId() && !editing) wb.setActiveSheet(ws);
    _rvUI();
    document.body.classList.add("hint-on");
    _hint.on = true;
    _hint.sig = sig;
    var token = ++_hint.token;
    _rvStartLoop();
    _hintDraw(p, token);   // brings the marks on screen and draws the first one before it returns
    var m0 = (p.marks || [])[0];
    _rvSetBubble(p.caption || "", m0 ? (m0.type === "arrow" ? m0.from : m0.range) : null);
    setTimeout(function () { if (token === _hint.token) _hintArm(wb, token); }, 150);
    return true;
}

async function _hintDraw(p, token) {
    var marks = (p.marks || []).filter(function (a) { return (a.type === "arrow" ? a.from : a.range).sheet === p.sheet; });
    if (!marks.length || _rvActiveName() !== p.sheet) return;   // a cell editor kept another sheet open: caption only
    var gs = [];
    marks.forEach(function (a) { if (a.type === "arrow") gs.push(a.from, a.to); else gs.push(a.range); });
    try { _rvBring(gs, []); } catch (e) {}
    for (var i = 0; i < marks.length; i++) {
        if (i > 0) { await _rvSleep(_rvRand(600, 900)); }
        if (token !== _hint.token || !_hint.on) return;
        _rv.marks.push({ a: marks[i], seed: [Math.random(), Math.random(), Math.random(), Math.random()], drawn: false });
        _rvRedraw(true);
        _rvBubbleClear();
    }
}

// Dismiss triggers, armed after the hint's own sheet switch and scroll.
function _hintArm(wb, token) {
    var subs = _hint.subs, live = false;
    // onSelectionChange replays the current selection when subscribed: only later changes count.
    try { subs.push(wb.onSelectionChange(function () { if (live) hideHintMarks("select"); })); } catch (e) {}
    live = true;
    try { subs.push(univerAPI.addEvent(univerAPI.Event.BeforeSheetEditStart, function () { hideHintMarks("edit"); })); } catch (e) {}
    try {
        subs.push(univerAPI.onCommandExecuted(function (cmd) {
            if (cmd && BULK_EDIT.test(cmd.id) && !window.__PLAYBACK__) hideHintMarks("edit");
            if (cmd && cmd.id === "sheet.operation.set-worksheet-active") hideHintMarks("select");   // the student left the sheet
        }));
    } catch (e) {}
    _hint.timer = setTimeout(function () { if (token === _hint.token) hideHintMarks("timeout"); }, window.__HINT_MS__ || 20000);
}

function hideHintMarks(why) {
    if (!_hint.on) return;
    _hint.token++;
    _hint.on = false;
    _hint.sig = null;
    clearTimeout(_hint.timer);
    _hint.timer = null;
    _hint.subs.forEach(function (d) { try { d.dispose(); } catch (e) {} });
    _hint.subs = [];
    if (!reviewActive()) {
        _rvClearMarks();
        if (_rv.ui) _rvSetBubble("", null);
    }
    document.body.classList.remove("hint-on");
    window.__HINT_CLEARED__ = why;   // test probe only
}

function _rvSpeed() { return window.__REVIEW_SPEED__ || 1; }
// Pace of the review (x __REVIEW_SPEED__). The student reads at his own pace: after every beat
// (a caption and the actions after it) the review waits for Next.
var RV_MARK_HOLD_MS = 700;      // after each box, circle, arrow or tick
var RV_TYPE_BEFORE_MS = 400;    // editor open, before the first character of each typed piece
var RV_TYPE_AFTER_MS = 400;     // after each typed piece
var RV_COMMIT_HOLD_MS = 600;    // after the committed result is calculated
var RV_FILL_MS = 1500;          // the fill flash
var RV_CAPTION_LEAD_MS = 600;   // a new caption shows this long before the actions after it
async function _rvSleep(ms) {   // returns at once while fast-forwarding to a beat (Back, Replay)
    if (_rv.fast) return;
    var left = ms * _rvSpeed();
    while (left > 0) {
        var step = Math.min(left, 100);
        await new Promise(function (r) { setTimeout(r, step); });
        left -= step;
    }
}
/** Wait until Date.now() reaches until() (read again on every poll). Stops early when another slide starts. */
async function _rvWaitUntil(until) {
    var token = _rv.token;
    while (token === _rv.token && !_rv.fast && Date.now() < until()) {
        await new Promise(function (r) { setTimeout(r, Math.max(Math.min(until() - Date.now(), 100), 1)); });
    }
}
function _rvRand(lo, hi) { return lo + Math.random() * (hi - lo); }
function _rvCalc() {   // the formula engine's result lands about 100 ms after a commit
    var p = null;
    try { p = univerAPI.getFormula().onCalculationResultApplied(); } catch (e) {}
    return Promise.race([p || Promise.resolve(), new Promise(function (r) { setTimeout(r, 2000); })]);
}
/** Log a review_cell_error for every cell the tutor wrote that now shows an error (#VALUE!, ...). Logging only. */
function _rvLogCellErrors(cells) {
    cells.forEach(function (x) {
        try {
            var v = _rvSheet(x.sheet).getRange(x.r, x.c).getValue();
            if (typeof v === "string" && v.charAt(0) === "#")
                _rvPush("review_cell_error", { sheet: x.sheet, cell: columnIndexToLetter(x.c) + (x.r + 1), value: v });
        } catch (e) {}
    });
}

function _rvReadQueue() {
    try { return JSON.parse(localStorage.getItem(REVIEW_STORE) || "[]"); } catch (e) { return []; }
}
function _rvPush(type, fields) {
    var e = { type: type, t_ms: Date.now(), lesson: window.__LESSON_ID__ || null,
              exercise: window.__EXERCISE_ID__ || null };
    Object.keys(fields || {}).forEach(function (k) { e[k] = fields[k]; });
    try { var q = _rvReadQueue(); q.push(e); localStorage.setItem(REVIEW_STORE, JSON.stringify(q)); } catch (err) {}
}
/** Return and clear the queued review events (drained with every snapshot, like takeEdits). */
function takeReviewEvents() {
    var q = _rvReadQueue();
    try { localStorage.removeItem(REVIEW_STORE); } catch (e) {}
    return q;
}

/** Resolves "ended" after Next on the last slide. A fresh Promise per review. */
function reviewEvents() {
    if (!_rv.endP) _rv.endP = new Promise(function (r) { _rv.endResolve = r; });
    return _rv.endP;
}

function _rvSheet(name) {
    var wb = univerAPI.getActiveWorkbook();
    return (name && _findSheetByName(wb, name)) || wb.getActiveSheet();
}
function _rvRender() {
    var wb = univerAPI.getActiveWorkbook();
    return univerAPI._injector.get(UniverEngineRender.IRenderManagerService).getRenderById(wb.getId());
}
function _rvScrollToCell(r, c) {   // scrolls only when the cell is off screen
    try { _rvRender().with(UniverSheetsUi.SheetsScrollRenderController)
            .scrollToRange({ startRow: r, startColumn: c, endRow: r, endColumn: c }); } catch (e) {}
}
function _rvScrollIntoView(r1, c1, r2, c2) {
    // Univer reveals one corner cell only; end then start shows the whole range when it fits, else its top-left.
    _rvScrollToCell(r2, c2);
    _rvScrollToCell(r1, c1);
    try {   // an open cell editor does not follow a programmatic scroll by itself
        var eb = univerAPI._injector.get(UniverSheetsUi.IEditorBridgeService);
        if (eb.isVisible().visible) {
            eb.refreshEditCellPosition(false);
            _rvRender().with(UniverSheetsUi.SheetCellEditorResizeService).fitTextSize();
        }
    } catch (e) {}
}

function _rvMainBox() {   // the scrolling cell area (viewMain) in iframe CSS px
    var render = _rvRender(), sc = render.scene.getAncestorScale(), vp = render.scene.getViewport("viewMain");
    var c = render.engine.getCanvasElement().getBoundingClientRect();
    var x = c.left + vp.left * sc.scaleX, y = c.top + vp.top * sc.scaleY;
    return { left: x, top: y, right: x + vp.width * sc.scaleX, bottom: y + vp.height * sc.scaleY };
}

/** The part of range g (active sheet) that must be on screen: all of it, or its top row / left column when too big. */
function _rvPart(g) {
    var r = rangeScreenRect(univerAPI.getActiveWorkbook().getActiveSheet(), g.r1, g.c1, g.r2, g.c2), m = _rvMainBox();
    return { r1: g.r1, c1: g.c1, r2: r.height > m.bottom - m.top ? g.r1 : g.r2, c2: r.width > m.right - m.left ? g.c1 : g.c2 };
}

function _rvOnScreen(g) {   // is g's must-see part inside the visible cells? (frozen rows/cols always are)
    try {
        var ws = univerAPI.getActiveWorkbook().getActiveSheet(), fr = ws.getFreeze(), m = _rvMainBox(), p = _rvPart(g);
        var r = rangeScreenRect(ws, p.r1, p.c1, p.r2, p.c2);
        return (p.c1 < Math.max(fr.startColumn, 0) || r.left >= m.left - 1) && (p.r1 < Math.max(fr.startRow, 0) || r.top >= m.top - 1) &&
               r.left + r.width <= m.right + 1 && r.top + r.height <= m.bottom + 1;
    } catch (e) { return true; }
}

function _rvUnion(gs) {   // the must-see parts of ranges on the active sheet, as one range
    var u = null;
    gs.forEach(function (g) {
        var p = _rvPart(g);
        u = u ? { r1: Math.min(u.r1, p.r1), c1: Math.min(u.c1, p.c1), r2: Math.max(u.r2, p.r2), c2: Math.max(u.c2, p.c2) } : p;
    });
    return u;
}

/** Scroll so the ranges gs are on screen, with the ranges in extra too (the cell being typed into, the newest
 *  mark) when all fit. When they do not, gs wins. Every range must be on the active sheet or is skipped. */
function _rvBring(gs, extra) {
    var name = _rvActiveName(), here = function (g) { return g && (!g.sheet || g.sheet === name); };
    gs = gs.filter(here);
    if (!gs.length) return;
    var all = gs.concat((extra || []).filter(here));
    if (all.every(_rvOnScreen)) return;
    var u = _rvUnion(all);
    _rvScrollIntoView(u.r1, u.c1, u.r2, u.c2);
    if (!gs.every(_rvOnScreen)) { u = _rvUnion(gs); _rvScrollIntoView(u.r1, u.c1, u.r2, u.c2); }
}

/** The ranges of the newest mark on the active sheet ([] when none). */
function _rvNewestMark() {
    var name = _rvActiveName();
    for (var i = _rv.marks.length - 1; i >= 0; i--) {
        var a = _rv.marks[i].a, gs = a.type === "arrow" ? [a.from, a.to] : [a.range];
        if (!gs[0].sheet || gs[0].sheet === name) return gs;
    }
    return [];
}

/** The cell the tutor is typing into, when its editor is open on the active sheet. */
function _rvTypingCell() {
    var at = _rv.ed && _rv.ed.at;
    try { return at && at.sheet === _rvActiveName() && univerAPI.getActiveWorkbook().isCellEditing() ? at : null; }
    catch (e) { return null; }
}

/** Screen rect (iframe CSS px) of a range on the active sheet (frozen rows/cols do not scroll). */
function rangeScreenRect(ws, r1, c1, r2, c2) {
    var render = _rvRender();
    var scene = render.scene, vp = scene.getViewport("viewMain"), sc = scene.getAncestorScale();
    var canvas = render.engine.getCanvasElement().getBoundingClientRect();
    var sk = ws.getSkeleton(), fr = ws.getFreeze();
    var fRow = Math.max(fr.startRow, 0), fCol = Math.max(fr.startColumn, 0);
    function sx(c) { return c < fCol ? 0 : vp.viewportScrollX; }
    function sy(r) { return r < fRow ? 0 : vp.viewportScrollY; }
    var a = sk.getCellWithCoordByIndex(r1, c1), b = sk.getCellWithCoordByIndex(r2, c2);
    var left = canvas.left + (a.startX - sx(c1)) * sc.scaleX, top = canvas.top + (a.startY - sy(r1)) * sc.scaleY;
    var right = canvas.left + (b.endX - sx(c2)) * sc.scaleX, bottom = canvas.top + (b.endY - sy(r2)) * sc.scaleY;
    return { left: left, top: top, width: right - left, height: bottom - top };
}

/* ---------- Board UI: banner on top, controls under the grid, caption bubble by the action, shield, mark layer ---------- */
function _rvUI() {
    if (_rv.ui) return _rv.ui;
    var ui = {};
    ui.banner = document.createElement("div");
    ui.banner.id = "rv-banner";
    ui.shield = document.createElement("div");
    ui.shield.id = "rv-shield";
    ui.svg = document.createElementNS(SVG_NS, "svg");
    ui.svg.id = "rv-marks";
    ui.tabs = document.createElement("div");
    ui.tabs.id = "rv-tabs";
    ui.bar = document.createElement("div");
    ui.bar.id = "rv-bar";
    ui.bar.innerHTML =
        '<div id="rv-controls">' +
        '<button type="button" id="rv-back">&#9664;&#xFE0E; Back</button>' +
        '<button type="button" id="rv-replay">&#10226; Replay</button>' +
        '<button type="button" id="rv-next" class="rv-primary">Next &#9654;&#xFE0E;</button>' +
        '<span id="rv-dots"></span><span id="rv-pos"></span></div>';
    ui.bubble = document.createElement("div");
    ui.bubble.id = "rv-bubble";
    ui.bubble.innerHTML = '<span id="rv-caption-text"></span><i class="rv-tail"></i>';
    [ui.shield, ui.svg, ui.tabs, ui.banner, ui.bar, ui.bubble].forEach(function (el) { document.body.appendChild(el); });
    ui.caption = document.getElementById("rv-caption-text");
    ui.tail = ui.bubble.querySelector(".rv-tail");
    ui.back = document.getElementById("rv-back");
    ui.replayBtn = document.getElementById("rv-replay");
    ui.next = document.getElementById("rv-next");
    ui.dots = document.getElementById("rv-dots");
    ui.pos = document.getElementById("rv-pos");
    ui.back.addEventListener("click", _rvBack);
    ui.replayBtn.addEventListener("click", function () { _rvGo(_rv.slide, "replay", _rv.beat); });
    ui.next.addEventListener("click", _rvNext);
    _rv.ui = ui;
    return ui;
}

// Real input while locked: blocked everywhere except the review controls (capture phase, trusted events only).
// The wheel still scrolls the grid, so the student can look around; ctrl/cmd + wheel (Univer's zoom) is blocked.
function _rvBlock(e) {
    if (!_rv.locked || !e.isTrusted) return;
    if (e.type === "wheel" && !e.ctrlKey && !e.metaKey) return;
    if (_rv.ui && e.target && e.target.closest && e.target.closest("#rv-controls")) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
}
var _RV_BLOCKED = ["pointerdown", "mousedown", "mouseup", "click", "dblclick", "contextmenu",
                   "keydown", "keypress", "keyup", "beforeinput", "paste", "cut", "drop", "touchstart"];

function _rvSetLock(on) {
    _RV_BLOCKED.concat(["wheel"]).forEach(function (t) {   // wheel: only the zoom is blocked (see _rvBlock)
        if (on) window.addEventListener(t, _rvBlock, { capture: true, passive: false });
        else window.removeEventListener(t, _rvBlock, { capture: true });
    });
    if (on && !_rv.editSub) {
        try {
            _rv.editSub = univerAPI.addEvent(univerAPI.Event.BeforeSheetEditStart, function (p) {
                if (_rv.locked && !_rv.allowEdit) p.cancel = true;
            });
        } catch (e) { console.warn("review lock:", e); }
    }
    if (!on && _rv.editSub) { try { _rv.editSub.dispose(); } catch (e) {} _rv.editSub = null; }
}

function _rvBoard(mode) {   // mode: "preparing" | "playing"
    var ui = _rvUI();
    document.body.classList.add("review-on");
    document.body.classList.toggle("review-preparing", mode === "preparing");
    ui.banner.textContent = mode === "preparing" ? "The tutor is preparing your review..."
                                                 : "The tutor is explaining on your sheet";
    if (mode === "preparing") { _rvSetBubble("One moment, I am looking at your work.", null); _rvControls(); }
}

/** Shield up, open edit committed (it counts as the student's), then every write is the tutor's. */
function lockForReview() {
    if (_rv.locked || _rv.playing) return _rv.lockP || Promise.resolve(true);
    _rvRemoveHint();
    _rv.locked = true;
    _rvSetLock(true);
    _rvBoard("preparing");
    var wb = univerAPI.getActiveWorkbook();
    var commit = Promise.resolve();
    try { if (wb.isCellEditing && wb.isCellEditing()) commit = wb.endEditingAsync(true).then(_rvCalc); }
    catch (e) { console.warn("review lock commit:", e); }
    _rv.lockP = commit.catch(function () {}).then(function () { window.__PLAYBACK__ = true; return true; });
    return _rv.lockP;
}

/** Commit an open cell edit and wait for the formula result, with no lock or banner (final test Prev/Next/Submit). */
function commitEdit() {
    try { var wb = univerAPI.getActiveWorkbook();
          if (wb.isCellEditing && wb.isCellEditing()) return wb.endEditingAsync(true).then(_rvCalc).catch(function () {}); }
    catch (e) { console.warn("commitEdit:", e); }
    return Promise.resolve();
}

function _rvUnlock() {
    _rv.locked = false;
    _rv.lockP = null;
    _rv.playing = false;
    _rv.allowEdit = false;
    _rv.ready = false;
    _rv.nextResolve = null;
    _rv.fast = false;
    _rvSetLock(false);
    _rvClearMarks();
    _rvSetBubble("", null);
    document.body.classList.remove("review-on", "review-preparing");
}

/** Write cell contents ({sheet, r, c, content}); skips cells that already hold it. */
function _rvWriteCells(cells) {
    (cells || []).forEach(function (x) {
        try {
            var range = _rvSheet(x.sheet).getRange(x.r, x.c);
            var want = x.content, f = range.getFormula(), v = range.getValue();
            if (want === null || want === undefined || want === "") {
                if (f || (v !== null && v !== undefined && v !== "")) range.clearContent();
            } else if (String(want).charAt(0) === "=") {
                if (f !== want) range.setFormula(want);
            } else if (String(v) !== String(want)) {
                range.setValue(/^-?\d+(\.\d+)?$/.test(want) ? Number(want) : want);
            }
        } catch (e) { console.warn("review write:", e); }
    });
}

function _rvRemoveHint() {
    hideHintMarks("review");
    _hintMarks.forEach(function (d) { try { d.dispose(); } catch (e) {} });
    _hintMarks = [];
}

/** Play the review. Called again with payload.replay on the same sheet: restart from the attempt. */
function startReview(payload) {
    if (!payload || !payload.slides || !payload.slides.length) return false;
    var sig = JSON.stringify(payload);
    if (_rv.playing && sig === _rv.sig) return true;   // the same review is already playing
    _rvRemoveHint();
    _rv.sig = sig;
    _rv.payload = payload;
    _rv.replay = !!payload.replay;
    _rv.playing = true;
    _rv.token++;
    var token = _rv.token;
    lockForReview().then(async function () {
        window.__PLAYBACK__ = true;
        if (token !== _rv.token) return;
        _rvBoard("playing");
        if (_rv.replay) { _rvWriteCells(payload.start_states[0]); await _rvCalc(); }
        _rvStartLoop();
        _rvPlay(0, null);
    });
    return true;
}

/** Beats of a slide: the index of the action each one starts at. A beat starts at action 0 and at
 *  every caption after the slide's first caption; the student clicks Next between beats. */
function _rvBeatStarts(slide) {
    var out = [0], first = _rvFirstCaption(slide);
    for (var j = first + 1; first >= 0 && j < slide.actions.length; j++) {
        if (slide.actions[j].type === "caption") out.push(j);
    }
    return out;
}

function _rvControls() {
    var ui = _rv.ui, n = _rv.payload && _rv.playing ? _rv.payload.slides.length : 0, k = _rv.slide;
    if (!ui) return;
    var last = n && k === n - 1 && _rv.beat === _rvBeatStarts(_rv.payload.slides[k]).length - 1;
    ui.back.disabled = !n || (k === 0 && _rv.beat === 0);
    ui.replayBtn.disabled = !n;
    ui.next.disabled = !n || !_rv.ready;
    ui.next.classList.toggle("rv-ready", !!n && _rv.ready);
    ui.next.innerHTML = last ? "End review" : "Next &#9654;&#xFE0E;";
    var dots = "";
    for (var i = 0; i < n; i++) dots += '<i class="' + (i === k ? "on" : i < k ? "seen" : "") + '"></i>';
    ui.dots.innerHTML = dots;
    ui.pos.textContent = n ? (k + 1) + " of " + n : "";
}

/** Replay slide k from its start content, fast-forwarded to beat (Back, Replay). */
function _rvGo(k, how, beat) {
    if (!_rv.playing || k < 0 || k >= _rv.payload.slides.length) return;
    _rvPush("slide_replayed", { slide: k, beat: beat || 0, how: how, replay: _rv.replay });
    _rvPlay(k, how, beat || 0);
}

/** Back: the start of the previous beat, or the last beat of the previous slide. */
function _rvBack() {
    if (!_rv.playing) return;
    if (_rv.beat > 0) { _rvGo(_rv.slide, "back", _rv.beat - 1); return; }
    var k = _rv.slide - 1;
    if (k >= 0) _rvGo(k, "back", _rvBeatStarts(_rv.payload.slides[k]).length - 1);
}

/** Next: once the beat has played, go on to the next beat, the next slide, or the end. */
function _rvNext() {
    if (!_rv.playing || !_rv.ready) return;
    var slide = _rv.payload.slides[_rv.slide], now = Date.now();
    _rvPush("next_clicked", { slide: _rv.slide, beat: _rv.beat, step: slide.step, kind: slide.kind,
                              ready_ms: _rv.readyAt - _rv.beatAt, wait_ms: now - _rv.readyAt, replay: _rv.replay });
    _rv.ready = false;
    var go = _rv.nextResolve;
    _rv.nextResolve = null;
    if (go) { _rvControls(); go(); return; }
    if (_rv.slide < _rv.payload.slides.length - 1) { _rvPlay(_rv.slide + 1, null, 0); return; }
    _rvEnd();
}

/** The beat has played: light up Next and wait for the click. */
function _rvAwaitNext() {
    _rv.ready = true;
    _rv.readyAt = Date.now();
    _rvControls();
    return new Promise(function (r) { _rv.nextResolve = r; });
}

function _rvBeatShown(k, b, n) {
    var slide = _rv.payload.slides[k];
    _rv.beat = b;
    _rv.beatAt = Date.now();
    _rvControls();
    _rvPush("beat_shown", { slide: k, beat: b, n_beats: n, step: slide.step, kind: slide.kind, replay: _rv.replay });
}

async function _rvEnd() {
    _rv.token++;
    _rvPush("review_completed", { replay: _rv.replay });
    _rvUnlock();
    await new Promise(function (r) { setTimeout(r, 50); });
    window.__PLAYBACK__ = false;
    var resolve = _rv.endResolve;
    _rv.endP = null; _rv.endResolve = null;
    if (resolve) resolve("ended"); else _rv.endP = Promise.resolve("ended");
}

/** Play slide k from beat (0: the start). how ("back", "replay") first writes the slide's start content;
 *  a later beat is reached by running the actions before it without waits or animation. */
async function _rvPlay(k, how, beat) {
    beat = beat || 0;
    var token = ++_rv.token, slide = _rv.payload.slides[k], starts = _rvBeatStarts(slide);
    _rv.slide = k;
    _rv.beat = beat;
    _rv.ready = false;
    _rv.nextResolve = null;
    _rv.fast = false;
    _rvControls();
    if (_rv.allowEdit) { try { await univerAPI.getActiveWorkbook().endEditingAsync(false); } catch (e) {} _rv.allowEdit = false; }
    _rvClearMarks();
    _rv.arrived = null; _rv.hold = null;
    var ed = _rv.ed = { cell: null, text: "" };
    if (how) { _rvWriteCells(_rv.payload.start_states[k]); await _rvCalc(); if (token !== _rv.token) return; }
    _rvPush("slide_viewed", { slide: k, step: slide.step, kind: slide.kind, replay: _rv.replay });
    var first = _rvFirstCaption(slide), from = 0;
    if (beat > 0) {   // fast-forward through the beats before it
        _rv.fast = true;
        try {
            for (var j = 0; j < starts[beat]; j++) {
                try { await _rvAct(slide.actions[j], token, ed); }
                catch (e) { console.warn("review fast-forward", slide.actions[j] && slide.actions[j].type, e); }
                if (token !== _rv.token) return;
            }
        } finally { if (token === _rv.token) _rv.fast = false; }
        _rvRedraw(false);
        from = starts[beat];
    } else {
        // The slide's first caption shows at once, before the actions in front of it (select, clear_marks).
        _rvShowCaption(first >= 0 ? slide.actions[first] : null);
    }
    _rvBeatShown(k, beat, starts.length);
    for (var i = from; i < slide.actions.length; i++) {
        var b = starts.indexOf(i);
        if (b > 0 && i > from) {   // the next beat starts here: wait for Next
            await _rvAwaitNext();
            if (token !== _rv.token) return;
            _rvBeatShown(k, b, starts.length);
        }
        if (i === first && beat === 0) {   // already shown
            await _rvSleep(RV_CAPTION_LEAD_MS);
            if (token !== _rv.token) return;
            continue;
        }
        if (i > from && b <= 0) { await _rvSleep(_rvRand(300, 500)); if (token !== _rv.token) return; }
        await _rvHold(slide.actions[i]);
        if (token !== _rv.token) return;
        await _rvMarkHold(slide.actions[i]);
        if (token !== _rv.token) return;
        try { await _rvAct(slide.actions[i], token, ed); }
        catch (e) { console.warn("review action", slide.actions[i] && slide.actions[i].type, e); }
        if (token !== _rv.token) return;
    }
    _rv.ready = true;   // Next goes on to the next slide (or ends the review)
    _rv.readyAt = Date.now();
    _rvControls();
}

/** Activate the range's sheet (a switch clears the marks); returns the sheet. */
function _rvOnSheet(rng) {
    var wb = univerAPI.getActiveWorkbook(), ws = _rvSheet(rng.sheet);
    if (wb.getActiveSheet().getSheetId() !== ws.getSheetId()) {
        _rvClearMarks(); wb.setActiveSheet(ws); _rv.arrived = ws.getSheetName(); _rv.hold = null;
    }
    return ws;
}

function _rvFirstCaption(slide) {
    for (var j = 0; j < slide.actions.length; j++) { if (slide.actions[j].type === "caption") return j; }
    return -1;
}

/** Show a caption action ({text, anchor}) in the bubble, next to its anchor. */
function _rvShowCaption(a) {
    var text = a ? a.text : "";
    var g = a && a.anchor;
    if (g) { try { _rvBring([g], [_rvTypingCell()]); } catch (e) {} }
    _rvSetBubble(text, g || null);
}

function _rvActiveName() { return univerAPI.getActiveWorkbook().getActiveSheet().getSheetName(); }

// Marks drawn on a sheet the slide switched to stay up for at least 1.5 s before an action of the
// same beat may switch away or clear them.
var _RV_SWITCHERS = { select: 1, type_formula: 1, commit: 1, fill: 1, box: 1, circle: 1, arrow: 1, tick: 1, clear_marks: 1 };
async function _rvHold(a) {
    var h = _rv.hold;
    if (!h || !_rv.marks.length || !_RV_SWITCHERS[a.type]) return;
    var g = a.type === "arrow" ? a.from : (a.range || a.cell), active = _rvActiveName();
    if (active !== h.sheet || (a.type !== "clear_marks" && g && g.sheet === active)) return;
    var left = h.until - Date.now();
    await _rvWaitUntil(function () { return h.until; });
    (window.__RV_HOLDS__ = window.__RV_HOLDS__ || []).push({ sheet: h.sheet, waited_ms: Math.max(Math.round(left), 0),
                                                            shown_ms: Date.now() - h.since, next: a.type });   // test probe
}

// A step that would scroll the marks away or switch sheet (e.g. typing resumes in a cell a mark scrolled
// off) waits until the newest mark has been up 1.5 s.
async function _rvMarkHold(a) {
    if (!_rv.marks.length || !_RV_SWITCHERS[a.type] || a.type === "clear_marks") return;
    var gs = a.type === "arrow" ? [a.from, a.to] : [a.range || a.cell], active = _rvActiveName();
    if (gs.every(function (g) { return g.sheet === active; }) && gs.every(_rvOnScreen)) return;
    await _rvWaitUntil(function () { return _rv.markUntil; });
}

async function _rvAct(a, token, ed) {
    var ws, range, ui = _rv.ui;
    switch (a.type) {
    case "select":
        ws = _rvOnSheet(a.range);
        ws.getRange(a.range.r1, a.range.c1, a.range.r2 - a.range.r1 + 1, a.range.c2 - a.range.c1 + 1).activate();
        _rvScrollIntoView(a.range.r1, a.range.c1, a.range.r1, a.range.c2);   // the top: a whole column must not scroll to row 1000
        await _rvSleep(150);
        _rvRedraw(!_rv.fast);
        return;
    case "type_formula":
        var wb = univerAPI.getActiveWorkbook();
        var key = a.cell.sheet + "!" + a.cell.r1 + "," + a.cell.c1;
        if (ed.cell !== key || !wb.isCellEditing()) {
            ws = _rvOnSheet(a.cell);
            ws.getRange(a.cell.r1, a.cell.c1).activate();
            _rvBring([a.cell], _rvNewestMark());   // the newest mark stays in view too when both fit
            _rv.allowEdit = true;
            wb.startEditing();
            ed.cell = key; ed.text = ""; ed.at = a.cell;
            if (_rv.fast) await new Promise(function (r) { setTimeout(r, 50); });   // the editor opens
            await _rvSleep(200);
        } else {
            _rvBring([a.cell], _rvNewestMark());   // back from a mark that scrolled it away, keeping that mark if both fit
        }
        _rvBubbleClear();
        await _rvSleep(RV_TYPE_BEFORE_MS);
        var es = univerAPI._injector.get(UniverDocsUi.IEditorService);
        var cellEd = es.getEditor(UniverCore.DOCS_NORMAL_EDITOR_UNIT_ID_KEY);
        var barEd = es.getEditor("__INTERNAL_EDITOR__DOCS_FORMULA_BAR");
        if (_rv.fast) {   // fast-forward: the whole piece at once
            ed.text += a.text;
            cellEd.replaceText(ed.text);
            if (barEd) barEd.replaceText(ed.text, false);
            return;
        }
        for (var i = 0; i < a.text.length; i++) {
            if (token !== _rv.token) return;
            ed.text += a.text.charAt(i);
            cellEd.replaceText(ed.text);
            if (barEd) barEd.replaceText(ed.text, false);   // the bar does not follow the cell editor by itself
            await _rvSleep(_rvRand(120, 170) + (a.text.charAt(i) === "," ? _rvRand(500, 800) : 0));
        }
        await _rvSleep(RV_TYPE_AFTER_MS);
        return;
    case "commit":
        await univerAPI.getActiveWorkbook().endEditingAsync(true);
        _rv.allowEdit = false;
        ed.cell = null; ed.text = "";
        await _rvCalc();
        _rvLogCellErrors([{ sheet: a.cell.sheet, r: a.cell.r1, c: a.cell.c1 }]);
        ws = _rvSheet(a.cell.sheet);
        ws.getRange(a.cell.r1, a.cell.c1).activate();   // Enter moved the selection one row down
        await _rvSleep(RV_COMMIT_HOLD_MS);
        return;
    case "fill":
        (a.formulas || []).forEach(function (x) {
            try { _rvSheet(x.sheet).getRange(x.r, x.c).setFormula(x.f); } catch (e) { console.warn("review fill:", e); }
        });
        await _rvCalc();
        _rvLogCellErrors(a.formulas || []);
        _rvOnSheet(a.range);
        _rvScrollIntoView(a.range.r1, a.range.c1, a.range.r1, a.range.c2);   // the top of the filled range
        if (_rv.fast) return;
        var flash = { a: { type: "box", range: a.range, color: "amber" }, seed: [0, 0, 0, 0] };
        _rv.marks.push(flash);
        _rvRedraw(true);
        await _rvSleep(RV_FILL_MS);
        _rv.marks = _rv.marks.filter(function (m) { return m !== flash; });
        _rvRedraw(false);
        return;
    case "set_value":
        _rvWriteCells([{ sheet: a.cell.sheet, r: a.cell.r1, c: a.cell.c1, content: a.value === null ? null : String(a.value) }]);
        await _rvCalc();
        return;
    case "caption":   // shown before the actions after it; fast-forward skips it (the beat's own caption shows)
        if (_rv.fast) return;
        _rvShowCaption(a);
        await _rvSleep(RV_CAPTION_LEAD_MS);
        return;
    case "pause":
        await _rvSleep(a.ms || 0);
        return;
    case "clear_marks":
        _rvClearMarks();
        return;
    case "box": case "circle": case "arrow": case "tick":
        _rvMark(a);
        await _rvSleep(RV_MARK_HOLD_MS);
        return;
    }
}

/** Add a mark ({type, ...} action), drawn in the SVG layer. Boxes are SVG too: Univer drops
 *  FRange.highlight() marks once the cell editor opens, and the tutor types right after a box. */
function _rvMark(a) {
    _rvOnSheet(a.type === "arrow" ? a.from : a.range);
    _rvBring(a.type === "arrow" ? [a.from, a.to] : [a.range], [_rvTypingCell()]);
    if (a.type === "arrow" && !_rvOnScreen(a.from)) {   // both ends do not fit: keep the start, lean towards the end
        var t = _rvPart(a.to), f = _rvPart(a.from);
        _rvScrollIntoView(t.r1, t.c1, t.r2, t.c2);
        _rvScrollIntoView(f.r1, f.c1, f.r2, f.c2);
    }
    _rv.markUntil = Date.now() + 1500 * _rvSpeed();
    _rv.marks.push({ a: a, seed: [Math.random(), Math.random(), Math.random(), Math.random()], drawn: false });
    _rvRedraw(!_rv.fast);
    // The caption came before its mark: its range was off screen then, so the bubble went to the edge.
    if (_rv.anchor && _rv.ui && _rv.ui.bubble.getAttribute("data-side") === "none") _rvPlaceBubble();
    else _rvBubbleClear();
    var name = _rvActiveName(), now = Date.now(), h = _rv.hold;
    if (name !== _rv.arrived) return;
    if (!h) h = _rv.hold = { sheet: name, since: now, until: 0 };
    h.until = Math.max(h.until, now + 1500 * _rvSpeed());
}

function _rvClearMarks() {
    _rv.marks = [];
    if (_rv.ui) { _rv.ui.svg.innerHTML = ""; _rv.ui.tabs.innerHTML = ""; }
}

/* ---------- Caption bubble: next to the range the caption talks about (caption.anchor, set in review_script.py) ---------- */
/** Show text in the bubble by range g (or at the top of the grid when g is null or on another sheet); "" hides it. */
function _rvSetBubble(text, g) {
    if (!text && !_rv.ui) return;
    var ui = _rvUI(), b = ui.bubble;
    ui.caption.textContent = text;
    _rv.anchor = g;
    b.classList.toggle("rv-bubble-on", !!text);
    _rvPlaceBubble();
    if (!text) return;
    b.classList.remove("rv-bubble-in");   // restart the fade-in and glow on every new caption
    void b.offsetWidth;
    b.classList.add("rv-bubble-in");
}

function _rvOverlap(a, b) {   // overlapping area of two {left, top, right, bottom} rects
    return Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
           Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
}
function _rvLTRB(r) { return { left: r.left, top: r.top, right: r.left + r.width, bottom: r.top + r.height }; }

/** Where the bubble may go: the visible cells, under the banner and above the controls. */
function _rvBubbleArea() {
    var m = _rvMainBox(), bar = _rv.ui.bar.getBoundingClientRect(), ban = _rv.ui.banner.getBoundingClientRect();
    return { left: Math.max(m.left, 0) + 4, right: Math.min(m.right, innerWidth) - 4,
             top: Math.max(m.top, ban.height ? ban.bottom : 0) + 4,
             bottom: Math.min(m.bottom, bar.height ? bar.top : innerHeight, innerHeight) - 4 };
}

/** What the bubble must not cover, each with a weight: the cell being typed into with its editor (most),
 *  drawn boxes, circles, ticks and box labels, and arrows (least: a thin line, its bounding box is large). */
function _rvObstacles() {
    var ui = _rv.ui, out = [];
    function add(r, w) { r.w = w; out.push(r); }
    ui.svg.querySelectorAll(".rv-box, .rv-circle, .rv-tick").forEach(function (el) { add(_rvLTRB(el.getBoundingClientRect()), 1); });
    ui.tabs.querySelectorAll(".rv-tab").forEach(function (el) { add(_rvLTRB(el.getBoundingClientRect()), 1); });
    ui.svg.querySelectorAll(".rv-arrow").forEach(function (el) { add(_rvLTRB(el.getBoundingClientRect()), 0); });
    var t = _rvTypingCell();
    if (t) {
        var r = _rvLTRB(_rvRect(t));
        r.right = Math.max(r.right, r.left + 220);   // the editor grows to the right as the formula is typed
        add(r, 1000);
    }
    return out;
}

/** Below the anchor, else above, right, left: the first spot inside the grid that covers nothing. */
function _rvPlaceBubble() {
    var ui = _rv.ui;
    if (!ui || !ui.caption.textContent) return;
    var b = ui.bubble, area, obst, A = null, g = _rv.anchor;
    try { area = _rvBubbleArea(); obst = _rvObstacles(); } catch (e) { return; }
    var bw = b.offsetWidth, bh = b.offsetHeight, GAP = 12, TAIL = 7;   // GAP + TAIL clear a box label (16 px) under the anchor
    if (g && (!g.sheet || g.sheet === _rvActiveName())) {
        try {
            var r = _rvLTRB(_rvRect(_rvPart(g)));
            A = { left: Math.max(r.left, area.left), top: Math.max(r.top, area.top),
                  right: Math.min(r.right, area.right), bottom: Math.min(r.bottom, area.bottom) };
            if (A.right <= A.left || A.bottom <= A.top) A = null;   // off screen
        } catch (e) { A = null; }
    }
    var spots = [], cx, cy;
    if (A) {
        ui.tabs.querySelectorAll(".rv-tab").forEach(function (el) {   // the anchor's box label is part of it
            var t = _rvLTRB(el.getBoundingClientRect());
            if (_rvOverlap({ left: A.left - 2, top: A.top - 2, right: A.right + 2, bottom: A.bottom + 2 }, t) > 0) {
                A = { left: Math.min(A.left, t.left), top: Math.min(A.top, t.top), right: Math.max(A.right, t.right), bottom: Math.max(A.bottom, t.bottom) };
            }
        });
        A.w = 1000;
        obst.push(A);
        cx = (A.left + A.right) / 2; cy = (A.top + A.bottom) / 2;
        spots.push({ side: "below", left: cx - bw / 2, top: A.bottom + GAP + TAIL });
        spots.push({ side: "above", left: cx - bw / 2, top: A.top - GAP - TAIL - bh });
        spots.push({ side: "right", left: A.right + GAP + TAIL, top: cy - bh / 2 });
        spots.push({ side: "left", left: A.left - GAP - TAIL - bw, top: cy - bh / 2 });
    }
    if (A) {   // none of those free: the grid's corners, without a tail
        [[area.right - bw, area.bottom - bh], [area.left, area.bottom - bh], [area.right - bw, area.top], [area.left, area.top]]
            .forEach(function (p) { spots.push({ side: "none", left: p[0], top: p[1] }); });
    } else {
        var mid = (area.left + area.right) / 2 - bw / 2;
        spots.push({ side: "none", left: mid, top: area.top + 12 });
        spots.push({ side: "none", left: mid, top: area.bottom - 12 - bh });
    }
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(v, Math.max(lo, hi))); }
    function cover(s) {   // weighted area covered; arrows count apart (s.arrow), as a tie-break
        var me = { left: s.left, top: s.top, right: s.left + bw, bottom: s.top + bh };
        s.arrow = 0;
        return obst.reduce(function (n, o) {
            var a = _rvOverlap(me, o);
            if (!o.w) s.arrow += a;
            return n + a * o.w;
        }, 0);
    }
    spots.forEach(function (s) {   // slide along the anchor's side to stay in the grid
        if (s.side === "left" || s.side === "right") s.top = clamp(s.top, area.top, area.bottom - bh);
        else s.left = clamp(s.left, area.left, area.right - bw);
        s.fits = s.left >= area.left - 0.5 && s.top >= area.top - 0.5 &&
                 s.left + bw <= area.right + 0.5 && s.top + bh <= area.bottom + 0.5;
        s.cover = cover(s);
    });
    var free = spots.filter(function (s) { return s.fits && !s.cover; });
    var pick = free.filter(function (s) { return !s.arrow; })[0] || free[0];   // off an arrow's line when we can
    if (!pick) {   // nothing is free: the spot covering least, inside the grid, without a tail
        spots.forEach(function (s) {
            s.left = clamp(s.left, area.left, area.right - bw);
            s.top = clamp(s.top, area.top, area.bottom - bh);
            s.cover = cover(s);
        });
        pick = spots.reduce(function (x, s) { return s.cover + s.arrow * 0.01 < x.cover + x.arrow * 0.01 ? s : x; });
        pick.side = "none";
    }
    b.style.left = Math.round(pick.left) + "px";
    b.style.top = Math.round(pick.top) + "px";
    b.setAttribute("data-side", pick.side);
    if (pick.side === "below" || pick.side === "above") {
        ui.tail.style.left = clamp(cx - pick.left, 14, bw - 14) - 6 + "px"; ui.tail.style.top = "";
    } else if (pick.side === "left" || pick.side === "right") {
        ui.tail.style.top = clamp(cy - pick.top, 12, bh - 12) - 6 + "px"; ui.tail.style.left = "";
    }
}

/** Move the bubble when a new mark or the typing cell lands under it; otherwise it stays put. */
function _rvBubbleClear() {
    var ui = _rv.ui;
    if (!ui || !ui.caption.textContent) return;
    var me = _rvLTRB(ui.bubble.getBoundingClientRect());
    try { if (_rvObstacles().some(function (o) { return o.w && _rvOverlap(me, o) > 0; })) _rvPlaceBubble(); } catch (e) {}
}

/* ---------- SVG marks (circle, arrow, tick) and box label tabs; redrawn when the view moves ---------- */
function _rvRect(g) {
    var ws = univerAPI.getActiveWorkbook().getActiveSheet();
    return rangeScreenRect(ws, g.r1, g.c1, g.r2, g.c2);
}

function _rvView() {   // a key that changes when the grid scrolls, resizes or zooms
    try {
        var render = _rvRender(), vp = render.scene.getViewport("viewMain");
        var c = render.engine.getCanvasElement().getBoundingClientRect(), sc = render.scene.getAncestorScale();
        return [vp.viewportScrollX, vp.viewportScrollY, c.left, c.top, c.width, c.height, sc.scaleX].join(",");
    } catch (e) { return ""; }
}

function _rvStartLoop() {
    if (_rv.rafOn) return;
    _rv.rafOn = true;
    (function tick() {
        if (!reviewActive() && !_hint.on) { _rv.rafOn = false; return; }
        if (_rvView() !== _rv.view) { _rvRedraw(false); _rvPlaceBubble(); }
        requestAnimationFrame(tick);
    })();
}

function _rvEl(tag, attrs, parent) {
    var el = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    parent.appendChild(el);
    return el;
}

// A hand-drawn ellipse: points round the ellipse with a small wobble, as a closed smooth path.
function _rvWobblyEllipse(cx, cy, rx, ry, seed, amp) {
    var n = 28, pts = [], start = seed[0] * Math.PI * 2;
    for (var i = 0; i <= n + 2; i++) {   // overshoot a little past the start, like a pen stroke
        var t = start + (i / n) * Math.PI * 2;
        var w = amp * Math.sin(i * 1.7 + seed[1] * 10) + amp * 0.6 * Math.sin(i * 0.9 + seed[2] * 10);
        pts.push([cx + (rx + w) * Math.cos(t), cy + (ry + w * 0.7) * Math.sin(t)]);
    }
    var d = "M" + pts[0][0].toFixed(1) + "," + pts[0][1].toFixed(1);
    for (var j = 1; j < pts.length - 1; j++) {
        var mx = (pts[j][0] + pts[j + 1][0]) / 2, my = (pts[j][1] + pts[j + 1][1]) / 2;
        d += " Q" + pts[j][0].toFixed(1) + "," + pts[j][1].toFixed(1) + " " + mx.toFixed(1) + "," + my.toFixed(1);
    }
    return d;
}

function _rvEdgeCentres(a, b) {   // the facing edge centres of two rects
    var ac = [a.left + a.width / 2, a.top + a.height / 2], bc = [b.left + b.width / 2, b.top + b.height / 2];
    var dx = bc[0] - ac[0], dy = bc[1] - ac[1];
    if (Math.abs(dx) * 1.5 >= Math.abs(dy)) {
        return dx >= 0 ? [[a.left + a.width, ac[1]], [b.left, bc[1]]] : [[a.left, ac[1]], [b.left + b.width, bc[1]]];
    }
    return dy >= 0 ? [[ac[0], a.top + a.height], [bc[0], b.top]] : [[ac[0], a.top], [bc[0], b.top + b.height]];
}

function _rvDrawIn(path, ms) {
    var len = 0;
    try { len = path.getTotalLength(); } catch (e) {}
    if (!len) return;
    path.style.strokeDasharray = len + " " + len;
    path.style.strokeDashoffset = len;
    path.getBoundingClientRect();
    path.style.transition = "stroke-dashoffset " + Math.round(ms * _rvSpeed()) + "ms ease-out";
    path.style.strokeDashoffset = "0";
}

function _rvRedraw(animate) {
    var ui = _rv.ui;
    if (!ui) return;
    _rv.view = _rvView();
    ui.svg.innerHTML = "";
    ui.tabs.innerHTML = "";
    if (!_rv.marks.length) return;
    var canvas, cells, main, fRow = 0, fCol = 0, scrolled = false;
    try {   // clip to the cell area (no headers, tabs or toolbar); marks off the frozen rows/cols also to viewMain
        var render = _rvRender(), sc = render.scene.getAncestorScale(), vp = render.scene.getViewport("viewMain");
        var ws0 = univerAPI.getActiveWorkbook().getActiveSheet(), sk = ws0.getSkeleton(), fr = ws0.getFreeze();
        fRow = Math.max(fr.startRow, 0); fCol = Math.max(fr.startColumn, 0);
        scrolled = vp.viewportScrollX > 0 || vp.viewportScrollY > 0;
        canvas = render.engine.getCanvasElement().getBoundingClientRect();
        var hx = (sk.rowHeaderWidth || 0) * sc.scaleX, hy = (sk.columnHeaderHeight || 0) * sc.scaleY;
        cells = { x: canvas.left + hx, y: canvas.top + hy, width: canvas.width - hx, height: canvas.height - hy };
        main = { x: canvas.left + vp.left * sc.scaleX, y: canvas.top + vp.top * sc.scaleY,
                 width: vp.width * sc.scaleX, height: vp.height * sc.scaleY };
    } catch (e) { return; }
    var defs = _rvEl("defs", {}, ui.svg);
    _rvEl("rect", cells, _rvEl("clipPath", { id: "rv-clip" }, defs));
    _rvEl("rect", main, _rvEl("clipPath", { id: "rv-clip-main" }, defs));
    var activeSheet = univerAPI.getActiveWorkbook().getActiveSheet().getSheetName();
    _rv.marks.forEach(function (m) {
        var a = m.a, g = a.type === "arrow" ? a.from : a.range;
        if (g.sheet && g.sheet !== activeSheet) return;
        var g2nd = a.type === "arrow" ? a.to : g;
        // Only while scrolled can a mark slide under the frozen rows/cols; otherwise keep its padding.
        var inMain = scrolled && Math.min(g.r1, g2nd.r1) >= fRow && Math.min(g.c1, g2nd.c1) >= fCol;
        var top = inMain ? main.y : cells.y;
        var layer = _rvEl("g", { "clip-path": inMain ? "url(#rv-clip-main)" : "url(#rv-clip)" }, ui.svg);
        var color = REVIEW_COLORS[a.color] || (a.type === "tick" ? REVIEW_COLORS.green : REVIEW_COLORS.amber);
        var anim = animate && !m.drawn;
        m.drawn = true;
        var r, p;
        if (a.type === "box") {
            r = _rvRect(a.range);
            var c = a.color in REVIEW_COLORS ? a.color : "amber";
            _rvEl("rect", { class: "rv-box", x: r.left + 1, y: r.top + 1, width: Math.max(r.width - 2, 0),
                            height: Math.max(r.height - 2, 0), rx: 2, fill: REVIEW_FILL[c], stroke: REVIEW_COLORS[c],
                            "stroke-width": 2 }, layer);
            if (!a.label || r.top < top || r.top > canvas.bottom - 10 || r.left > canvas.right - 20 ||
                r.left + r.width < cells.x + 20) return;   // no tab for a box scrolled out of view
            var tab = document.createElement("div");
            tab.className = "rv-tab";
            tab.textContent = a.label;
            tab.style.background = color;
            tab.style.left = Math.max(r.left, canvas.left) + 2 + "px";
            tab.style.top = r.top + "px";
            // Above the box unless that covers the header row (range from row 2) or sits off the grid:
            // then below the box, or inside its top-left corner when below is off screen.
            // A range from row 1 keeps its tab above, over the column letters.
            if (a.range.r1 === 1 || (a.range.r1 > 1 && r.top - 16 < top)) {
                if (r.top + r.height + 16 <= canvas.bottom) {
                    tab.className = "rv-tab rv-tab-below";
                    tab.style.top = r.top + r.height + "px";
                } else {
                    tab.className = "rv-tab rv-tab-in";   // top-left: row 2 numbers sit on the right
                }
            }
            ui.tabs.appendChild(tab);
        } else if (a.type === "circle") {
            r = _rvRect(a.range);
            var padTop = a.range.r1 <= 1 ? 0 : 6;   // from row 2: keep clear of the header text in row 1
            var cx = r.left + r.width / 2, rx = r.width / 2 + 6, ry = (r.height + padTop + 6) / 2, cy = r.top - padTop + ry;
            var g2 = _rvEl("g", { class: "rv-circle", "data-cx": cx, "data-cy": cy, "data-rx": rx, "data-ry": ry }, layer);
            p = _rvEl("path", { d: _rvWobblyEllipse(cx, cy, rx, ry, m.seed, 1.5), stroke: color, "stroke-width": 2.5,
                                fill: "none", "stroke-linecap": "round" }, g2);
            var p2 = _rvEl("path", { d: _rvWobblyEllipse(cx + (m.seed[3] - 0.5) * 3, cy + (m.seed[2] - 0.5) * 3, rx, ry,
                                                         [m.seed[1], m.seed[3], m.seed[0]], 1.5),
                                     stroke: color, "stroke-width": 1.2, "stroke-opacity": 0.55, fill: "none",
                                     "stroke-linecap": "round" }, g2);
            if (anim) { _rvDrawIn(p, 400); _rvDrawIn(p2, 500); }
        } else if (a.type === "arrow") {
            var e = _rvEdgeCentres(_rvRect(a.from), _rvRect(a.to));
            var x1 = e[0][0], y1 = e[0][1], x2 = e[1][0], y2 = e[1][1];
            var dx = x2 - x1, dy = y2 - y1, dist = Math.sqrt(dx * dx + dy * dy) || 1;
            var bend = (m.seed[0] < 0.5 ? 1 : -1) * 0.3 * dist;
            var qx = (x1 + x2) / 2 - dy / dist * bend, qy = (y1 + y2) / 2 + dx / dist * bend;
            var g3 = _rvEl("g", { class: "rv-arrow", "data-x1": x1, "data-y1": y1, "data-x2": x2, "data-y2": y2 }, layer);
            p = _rvEl("path", { d: "M" + x1 + "," + y1 + " Q" + qx + "," + qy + " " + x2 + "," + y2, stroke: color,
                                "stroke-width": 2.2, fill: "none", "stroke-linecap": "round" }, g3);
            var ang = Math.atan2(y2 - qy, x2 - qx), h = 10;
            var head = _rvEl("path", { d: "M" + (x2 - h * Math.cos(ang - 0.45)) + "," + (y2 - h * Math.sin(ang - 0.45)) +
                                          " L" + x2 + "," + y2 + " L" + (x2 - h * Math.cos(ang + 0.45)) + "," + (y2 - h * Math.sin(ang + 0.45)),
                                       stroke: color, "stroke-width": 2.2, fill: "none", "stroke-linecap": "round",
                                       "stroke-linejoin": "round" }, g3);
            if (anim) {
                _rvDrawIn(p, 500);
                head.style.opacity = "0";
                setTimeout(function () { head.style.transition = "opacity 150ms"; head.style.opacity = "1"; }, 450 * _rvSpeed());
            }
        } else if (a.type === "tick") {
            r = _rvRect(a.range);
            var tx = r.left + r.width + 4, ty = r.top + Math.min(r.height, 22) / 2 - 8;
            var g4 = _rvEl("g", { class: "rv-tick", "data-x": tx, "data-y": ty }, layer);
            p = _rvEl("path", { d: "M" + tx + "," + (ty + 9) + " l5,6 l11,-15", stroke: REVIEW_COLORS.green,
                                "stroke-width": 3, fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" }, g4);
            if (anim) _rvDrawIn(p, 300);
        }
    });
}

/** After a reload mid-review: no animation, the review's end state written as the tutor's, then unlocked. */
function jumpToReviewEnd(payload) {
    _rvRemoveHint();
    _rv.token++;
    _rv.playing = false;
    window.__PLAYBACK__ = true;
    var wb = univerAPI.getActiveWorkbook();
    var stop = Promise.resolve();
    try { if (wb.isCellEditing()) stop = wb.endEditingAsync(false); } catch (e) {}
    stop.catch(function () {}).then(function () {
        _rvWriteCells((payload && payload.end_state) || []);
        return _rvCalc();
    }).then(function () {
        _rvUnlock();
        setTimeout(function () { window.__PLAYBACK__ = false; }, 50);
    });
    return true;
}
