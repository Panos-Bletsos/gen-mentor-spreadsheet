var univerAPI;
var SHEET_STORE = "gm_sheet";  // {key: "<exercise id>:<hints used>", snap} (Q-09)
// Paste, fill-down and Delete write cells through set-range-values mutations, not the command.
var BULK_EDIT = /^sheet\.command\.(paste[\w-]*|auto-fill|clear-selection-content)$/;
var BULK_MAX = 500;
var _lastCmd = "";
var CMD_SKIP = /^doc\.|\.(mutation|operation)\./;  // editor (doc.*) commands run inside fill-down; undo must still reset _lastCmd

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
        presets: [UniverSheetsCorePreset()],
    });

    univerAPI = result.univerAPI;
    univerAPI.createWorkbook(_savedSheet() || window.__WORKBOOK_DATA__ || { name: "GenMentor Sheet" });

    // --- Selection / focus tracking ---
    setupSelectionTracking();

    // --- Cell-edit log (G-16): committed edits queue in localStorage until takeEdits() ---
    setupEditLog();

    // --- Tutor highlights (re-applied on every iframe mount) ---
    applyHighlights(window.__HIGHLIGHTS__);

    // --- Saved sheet (Q-09): a reload shows every edit ---
    setupSheetSave();
})();

/** The workbook this browser saved for the current exercise and hint count, else null. */
function _savedSheet() {
    var key = window.__SHEET_KEY__;
    if (!key) return null;
    try { var s = JSON.parse(localStorage.getItem(SHEET_STORE) || "null");
          return s && s.key === key ? s.snap : null; } catch (e) { return null; }
}

/** Save the workbook after every sheet change, so a reload shows every edit (Q-09). */
function setupSheetSave() {
    var key = window.__SHEET_KEY__;
    if (!key) return;
    function save() {
        try { localStorage.setItem(SHEET_STORE, JSON.stringify({ key: key, snap: univerAPI.getActiveWorkbook().save() })); }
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
            if (cmd && cmd.id && !CMD_SKIP.test(cmd.id)) _lastCmd = cmd.id;
        });
        univerAPI.onCommandExecuted(function (cmd) {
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
            cellInfoEl.innerHTML = '<span style="color: #999;">Click on a cell to see its position</span>';
            return;
        }

        // Update the cell info display
        cellInfoEl.innerHTML = 
            '<span style="font-weight: 600; color: #1e40af;">Active Cell:</span> ' +
            '<code style="background: white; padding: 2px 8px; border: 1px solid #3b82f6; border-radius: 3px; font-weight: 700; color: #1e40af;">' + 
            pos.cellRef + 
            '</code> ' +
            '<span style="color: #6b7280;">|</span> ' +
            '<span style="color: #374151;">Row <strong>' + pos.rowDisplay + '</strong>, Column <strong>' + pos.colLetter + '</strong></span>';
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

/**
 * Apply tutor highlight groups to the spreadsheet.
 * payload: array of {sheet, ranges, color} — same format as window.__HIGHLIGHTS__.
 * Safe to call with null/undefined (no-op).
 */
function applyHighlights(payload) {
    if (!payload || !Array.isArray(payload) || payload.length === 0) return;
    try {
        var workbook = univerAPI.getActiveWorkbook();
        if (!workbook) return;
        var _switchedTab = false;
        payload.forEach(function (g) {
            var sheet = _findSheetByName(workbook, g.sheet);
            if (!sheet) return;
            // Bring the first highlighted tab into view so the student sees it
            if (!_switchedTab) {
                try {
                    if (workbook.setActiveSheet) workbook.setActiveSheet(sheet);
                    else if (sheet.activate) sheet.activate();
                } catch (e) {
                    console.warn("applyHighlights: could not switch tab", e);
                }
                _switchedTab = true;
            }
            var color = g.color || "#fff3cd";
            (g.ranges || []).forEach(function (a1) {
                try {
                    var range = null;
                    // Try A1-string overload first
                    if (sheet.getRange) {
                        try { range = sheet.getRange(a1); } catch (e1) {}
                    }
                    // Fallback: parse A1 and call numeric overload
                    if (!range) {
                        var coords = _parseA1Range(a1);
                        if (coords && sheet.getRange) {
                            range = sheet.getRange(
                                coords.r1, coords.c1,
                                coords.r2 - coords.r1 + 1,
                                coords.c2 - coords.c1 + 1
                            );
                        }
                    }
                    if (range) {
                        if (range.setBackgroundColor) range.setBackgroundColor(color);
                        else if (range.setBackground) range.setBackground(color);
                    }
                } catch (e) {
                    console.warn("applyHighlights: could not apply range", a1, e);
                }
            });
        });
    } catch (e) {
        console.warn("applyHighlights failed:", e);
    }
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
