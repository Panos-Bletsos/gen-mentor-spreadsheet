#!/usr/bin/env python3
"""Replay data for the trace viewer's replay screen.

Rebuilds, per participant and lesson, what the exercise page (sheet, step
list, hint marks, chat) or the Text-lesson page (reading, quiz answers) looked like at each logged event. All rules
live here; the page JS only folds sheet patches and filters lists by time. Stdlib only, plus the app's own pure
helpers frontend/utils/tutor_help.py and sheet_data_parser.py (no Streamlit).
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontend"))
from utils import sheet_data_parser, tutor_help  # noqa: E402

HINT_MS = 20000   # univer.js: window.__HINT_MS__ || 20000 (never set)


# ---- sheet rebuild ------------------------------------------------------------
def col_letters(col0):
    n, s = col0 + 1, ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(row0, col0):
    return f"{col_letters(col0)}{row0 + 1}"


A1 = re.compile(r"^([A-Z]+)(\d+)$")


def a1_rc(ref):
    """'K2' -> (1, 10), 0-based."""
    m = A1.match(str(ref).upper())
    if not m:
        return None
    c = 0
    for ch in m.group(1):
        c = c * 26 + ord(ch) - 64
    return int(m.group(2)) - 1, c - 1


def cells_from_start(resp):
    """/start-exercise response -> {sheet: {A1: content}} (values as given)."""
    out = {}
    for s in ((resp or {}).get("spreadsheet_data") or {}).get("sheets") or []:
        if not isinstance(s, dict):
            continue
        out[s.get("name", "")] = {k: v for k, v in (s.get("cells") or {}).items() if v is not None and v != ""}
    return out


def cells_from_univer(raw):
    """Univer workbook -> {sheet: {A1: [content, value]}}; content = f if present else v."""
    out = {}
    sheets = (raw or {}).get("sheets") or {}
    for sid in (raw or {}).get("sheetOrder") or list(sheets):
        sh = sheets.get(sid)
        if not isinstance(sh, dict):
            continue
        cells = {}
        for r, row in (sh.get("cellData") or {}).items():
            if not str(r).isdigit() or not isinstance(row, dict):
                continue
            for c, cell in row.items():
                if not str(c).isdigit() or not isinstance(cell, dict):
                    continue
                f, v = cell.get("f"), cell.get("v")
                if f:
                    cells[a1(int(r), int(c))] = [f, v]
                elif v is not None and v != "":
                    cells[a1(int(r), int(c))] = [v, v]
        out[sh.get("name", sid)] = cells
    return out


def is_formula(x):
    return isinstance(x, str) and x.startswith("=")


def same(a, b):
    """Content equality that ignores 3 vs 3.0 vs "3"."""
    if a == b:
        return True
    if a is None or b is None:
        return False
    return str(a).strip() == str(b).strip() or _num(a) is not None and _num(a) == _num(b)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _timeline(edits, snaps, T):
    items = [(e["t"], 0, i, e) for i, e in enumerate(edits) if e["t"] <= T]
    items += [(s["t"], 1, i, s) for i, s in enumerate(snaps) if s["t"] <= T]
    items.sort(key=lambda x: x[:3])
    return items


def sheet_at(start, edits, snaps, T):
    """{sheet: {A1: [content, shown, flag]}} at time T. Start cells, then edits and full snapshots in time order
    (edits first at equal t). A snapshot replaces everything (flag "s"); an edit back to the last snapshot's content
    keeps its value ("s"); another formula is "f" (value not logged); a typed value is "v"; content None clears."""
    state = {sh: {k: [v, v, "f" if is_formula(v) else "v"] for k, v in cells.items()} for sh, cells in (start or {}).items()}
    last = None
    for _, kind, _, x in _timeline(edits, snaps, T):
        if kind == 1:
            last = x["cells"]
            state = {sh: {k: [c, v, "s"] for k, (c, v) in cells.items()} for sh, cells in last.items()}
            continue
        sh, cell, content = x.get("sheet"), x.get("cell"), x.get("content")
        if not sh or not cell:
            continue
        cells = state.setdefault(sh, {})
        if content is None or content == "":
            cells.pop(cell, None)
            continue
        prev = ((last or {}).get(sh) or {}).get(cell)
        if prev is not None and same(prev[0], content):
            cells[cell] = [prev[0], prev[1], "s"]
        elif is_formula(content):
            cells[cell] = [content, content, "f"]
        else:
            cells[cell] = [content, content, "v"]
    return state


def suspects(start, edits, snaps, T):
    """"Sheet!A1" cells whose content at T differs from the next full snapshot after T and that no edit touches
    between T and that snapshot (an unlogged undo, most likely)."""
    later = sorted((s for s in snaps if s["t"] > T), key=lambda s: s["t"])
    if not later:
        return []
    nxt = later[0]
    now = sheet_at(start, edits, snaps, T)
    touched = {(e.get("sheet"), e.get("cell")) for e in edits if T < e["t"] <= nxt["t"]}
    out = []
    for sh in set(now) | set(nxt["cells"]):
        a, b = now.get(sh) or {}, nxt["cells"].get(sh) or {}
        for cell in set(a) | set(b):
            if (sh, cell) in touched:
                continue
            ca = a[cell][0] if cell in a else None
            cb = b[cell][0] if cell in b else None
            if not same(ca, cb):
                out.append(f"{sh}!{cell}")
    return sorted(out, key=_cell_key)


def _cell_key(s):
    sh, _, cell = s.rpartition("!")
    rc = a1_rc(cell) or (0, 0)
    return sh, rc[0], rc[1]


# ---- snapshot points and selected cell from http.log calls ----------------------
def start_responses(calls):
    """exercise_id -> /start-exercise response body (status 200, dict body)."""
    out = {}
    for c in calls:
        r = c.get("resp")
        if c.get("path") == "/start-exercise" and c.get("status") == 200 and isinstance(r, dict) and r.get("exercise_id"):
            out[r["exercise_id"]] = r
    return out


def _raw_of(c):
    req = c.get("req")
    if not isinstance(req, dict):
        return None, None
    ctx = req.get("exercise_context") or {}
    raw = ((ctx.get("sheet_snapshot") or {}) if isinstance(ctx, dict) else {}).get("raw_snapshot")
    return (raw if isinstance(raw, dict) else None), (ctx.get("selection") if isinstance(ctx, dict) else None)


def snapshot_points(calls, events, ex_id):
    """[{t, cells, sel}] for every exercise chat call of ex_id with a raw workbook. t = the matching user chat_message
    time (ms), else the http second + 999 ms."""
    users = [e for e in events if e.get("type") == "chat_message" and e.get("role") == "user"
             and e.get("where") == "exercise" and e.get("exercise") == ex_id]
    used, out = set(), []
    for c in sorted(calls, key=lambda c: c.get("t_ms") or 0):
        req = c.get("req")
        if c.get("path") != "/chat-with-tutor" or not isinstance(req, dict) or req.get("mode") != "exercise" \
                or req.get("exercise_id") != ex_id:
            continue
        raw, sel = _raw_of(c)
        if raw is None:
            continue
        cands = [(abs(e["t"] - c["t_ms"]), k) for k, e in enumerate(users)
                 if k not in used and -2000 <= e["t"] - c["t_ms"] <= 5000]
        if cands:
            k = min(cands)[1]
            used.add(k)
            t = users[k]["t"]
        else:
            t = c["t_ms"] + 999
        s = None
        if isinstance(sel, dict) and sel.get("cellRef"):
            s = {"sheet": sel.get("sheetName"), "cell": sel.get("cellRef")}
        out.append({"t": t, "cells": cells_from_univer(raw), "sel": s})
    out.sort(key=lambda p: p["t"])
    return out


def selection_at(edits, snaps, T):
    """Selected cell at T: the last chat selection if no edit came after it, else the first cell of the last edit
    batch (approx). None when neither exists yet."""
    snap = max((s for s in snaps if s["t"] <= T and s.get("sel")), key=lambda s: s["t"], default=None)
    past = [e for e in edits if e["t"] <= T and e.get("cell")]
    t_edit = max((e["t"] for e in past), default=None)
    if snap is not None and (t_edit is None or t_edit <= snap["t"]):
        return {"sheet": snap["sel"]["sheet"], "cell": snap["sel"]["cell"], "approx": False}
    if t_edit is None:
        return None
    e = next(e for e in past if e["t"] == t_edit)
    return {"sheet": e.get("sheet"), "cell": e["cell"], "approx": True}


# ---- step state and review state at T --------------------------------------------
def steps_at(n_steps, ex_events, T):
    """Step list state at T: solved (sticky), shown (step card on screen), current (first open), last check status
    per step, hinted steps."""
    solved, hinted, status, shown = set(), set(), {}, 0
    for e in sorted(ex_events, key=lambda e: e["t"]):
        if e["t"] > T:
            break
        ty = e.get("type")
        if ty == "step_solved" and e.get("step") is not None:
            solved.add(e["step"])
        elif ty == "step_viewed" and e.get("shown_step") is not None:
            shown = e["shown_step"]
        elif ty == "step_checked" and e.get("step") is not None:
            status[str(e["step"])] = e.get("status")
        elif ty == "hint_requested" and e.get("step") is not None:
            hinted.add(e["step"])
    current = next((i for i in range(n_steps) if i not in solved), n_steps)
    return {"solved": sorted(solved), "shown": shown, "current": current, "status": status, "hinted": sorted(hinted)}


def _caption(script, slide, beat):
    try:
        caps = [a.get("text") for a in script["slides"][slide]["actions"] if a.get("type") == "caption"]
        return caps[beat]
    except (KeyError, IndexError, TypeError):
        return None


def review_at(ex_events, T):
    """None (no review yet) or {state: waiting|playing|done, slide, beat, caption} at T."""
    st, script = None, None
    for e in sorted(ex_events, key=lambda e: e["t"]):
        if e["t"] > T:
            break
        ty = e.get("type")
        if ty == "review_requested":
            st = {"state": "waiting", "slide": None, "beat": None, "caption": None}
        elif ty == "review_ready":
            script = e.get("script")
            st = {"state": "playing", "slide": 0, "beat": 0, "caption": _caption(script, 0, 0)}
        elif ty == "beat_shown" and st is not None and st["state"] == "playing":
            s, b = e.get("slide") or 0, e.get("beat") or 0
            st = {"state": "playing", "slide": s, "beat": b, "caption": _caption(script, s, b)}
        elif ty in ("review_completed", "review_abandoned"):
            st = {"state": "done", "slide": None, "beat": None, "caption": None}
    return st


def step_result(i, steps_state):
    """"Done" | "Not right yet" | None, as frontend/utils/panel.step_result."""
    if i in (steps_state.get("solved") or []):
        return "Done"
    status = (steps_state.get("status") or {}).get(str(i))
    if status == "correct":
        return "Done"
    if status in (None, "empty"):
        return None
    return "Not right yet"


# ---- hint mark windows from the app's own code ------------------------------------
# Events that make univer.js hideHintMarks() run, or that remove the sheet. Step pill clicks and chat do not.
CLEARS = {"cell_edit": "edit", "hint_requested": "hint", "review_requested": "review", "review_ready": "review",
          "lesson_done": "lesson", "lesson_started": "lesson", "exercise_ready": "lesson"}


def plan_steps(resp, ready_event):
    """The steps the app passed to hint_marks: exercise_plan.steps of the start response, else exercise_ready steps."""
    steps = (((resp or {}).get("exercise_plan") or {}).get("steps")) if isinstance(resp, dict) else None
    return steps if steps else list((ready_event or {}).get("steps") or [])


def _workbook_info(resp):
    """(sheet sizes in workbook order, first sheet name), as frontend/utils/review_page._workbook_info."""
    sheets = ((resp or {}).get("spreadsheet_data") or {}).get("sheets") or []
    wb = sheet_data_parser.build_univer_multi_sheet_workbook(sheets, workbook_name="Exercise") if sheets else {}
    sizes = {}
    for sid in wb.get("sheetOrder") or []:
        s = wb["sheets"][sid]
        sizes[s["name"]] = (s["rowCount"], s["columnCount"])
    return sizes, next(iter(sizes), "")


def hint_windows(ex_id, steps, resp, ex_events):
    """One mark window per hint_requested: rebuilt marks, shown from the hint until the first later event that
    clears them (upper bound), or 20 s."""
    evs = sorted(ex_events, key=lambda e: e["t"])
    out = []
    sizes, first = _workbook_info(resp) if resp else ({}, "")
    for k, e in enumerate(evs):
        if e.get("type") != "hint_requested" or e.get("step") is None:
            continue
        i = e["step"]
        step = steps[i] if 0 <= i < len(steps) else {}
        if resp and step:
            sheets = ((resp.get("spreadsheet_data") or {}).get("sheets")) or []
            p = tutor_help.hint_marks(step, i, sizes, first, tutor_help.data_last_rows(sheets))
        else:
            p = {"sheet": step.get("sheet") or "", "caption": tutor_help.hint_text(step, i), "marks": []}
        t_off, why = e["t"] + HINT_MS, "timer"
        for x in evs[k + 1:]:
            if x["t"] >= t_off:
                break
            w = CLEARS.get(x.get("type"))
            if w and x["t"] >= e["t"]:
                t_off, why = x["t"], w
                break
        out.append({"ex": ex_id, "step": i, "t_on": e["t"], "t_off": t_off, "why_off": why, "sheet": p.get("sheet"),
                    "caption": p.get("caption"), "marks": p.get("marks") or []})
    return out


def marks_at(windows, ex_id, T, force=False):
    """The mark window on screen at T (force: the last one shown, until the next hint)."""
    mine = sorted((w for w in windows if w["ex"] == ex_id), key=lambda w: w["t_on"])
    best = None
    for k, w in enumerate(mine):
        if w["t_on"] > T:
            break
        nxt = mine[k + 1]["t_on"] if k + 1 < len(mine) else None
        if T < w["t_off"] or (force and (nxt is None or T < nxt)):
            best = w
    return best


# ---- chat so far, Text-lesson reading and quiz -------------------------------------
def chat_lines(lesson_events, kind, openings, windows):
    """Chat lines of a lesson, by time. Doing: opening tutor message per exercise (from its start response), one
    hint line per hint, and the exercise chat_message events. Text: floating chat_message events."""
    out = []
    if kind == "doing":
        seen = set()
        for e in lesson_events:
            ex = e.get("exercise")
            if e.get("type") == "exercise_ready" and ex not in seen:
                seen.add(ex)
                msg = ((openings or {}).get(ex) or {}).get("tutor_message")
                if msg:
                    out.append({"t": e["t"], "role": "assistant", "text": msg, "step": None, "kind": "opening", "ex": ex})
        for w in windows or []:
            out.append({"t": w["t_on"], "role": "assistant", "text": w.get("caption") or "", "step": w.get("step"),
                        "kind": "hint", "ex": w["ex"]})
        where, ex_of = "exercise", lambda e: e.get("exercise")
    else:
        where, ex_of = "floating", lambda e: None
    for e in lesson_events:
        if e.get("type") == "chat_message" and e.get("where") == where:
            out.append({"t": e["t"], "role": "user" if e.get("role") == "user" else "assistant", "text": e.get("text") or "",
                        "step": e.get("shown_step"), "kind": "msg", "ex": ex_of(e)})
    out.sort(key=lambda l: l["t"])   # stable: an opening stays before a line at the same ms
    return out


def chat_at(chat, ex_id, T):
    """(lines up to T for this exercise or no exercise, waiting for a reply?)."""
    lines = [l for l in chat if l["t"] <= T and l.get("ex") in (ex_id, None)]
    return lines, bool(lines) and lines[-1]["role"] == "user"


def _opt(q, k):
    try:
        return q["options"][k]
    except (KeyError, IndexError, TypeError):
        return None


def text_doc(data_store, lesson):
    """{markdown, quiz} of a Text lesson from data_store.json document_caches["0-{n-1}"], quiz in the app's order."""
    m = re.fullmatch(r"L(\d+)", str(lesson))
    caches = (data_store or {}).get("document_caches") if isinstance(data_store, dict) else None
    if not m or not isinstance(caches, dict):
        return None
    c = caches.get(f"0-{int(m.group(1)) - 1}")
    if not isinstance(c, dict):
        return None
    qz = c.get("quizzes") or {}
    quiz = []

    def add(typ, q, options, correct):
        quiz.append({"q_index": len(quiz), "type": typ, "question": q.get("question"), "options": options,
                     "correct": correct})

    for q in qz.get("single_choice_questions") or []:
        add("single", q, list(q.get("options") or []), _opt(q, q.get("correct_option")))
    for q in qz.get("multiple_choice_questions") or []:
        add("multi", q, list(q.get("options") or []), [_opt(q, k) for k in q.get("correct_options") or []])
    for q in qz.get("true_false_questions") or []:
        add("true_false", q, ["True", "False"], "True" if q.get("correct_answer") else "False")
    for q in qz.get("short_answer_questions") or []:
        add("short", q, [], q.get("expected_answer"))
    doc = c.get("document")
    return {"markdown": doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False), "quiz": quiz}


def answers_from(lesson_events):
    return [{"t": e["t"], "q_index": e.get("q_index"), "answer": e.get("answer"), "correct": e.get("correct")}
            for e in lesson_events if e.get("type") == "quiz_answered"]


# ---- frames per lesson, state_at, resolve_time --------------------------------------
LESSON_EVENTS = ("lesson_started", "lesson_done", "exercise_ready")


def _diff(prev, cur):
    """Patch {sheet: {A1: cell | None}} turning prev into cur; empty dict when equal."""
    out = {}
    for sh in set(prev) | set(cur):
        a, b = prev.get(sh) or {}, cur.get(sh) or {}
        p = {k: b.get(k) for k in set(a) | set(b) if a.get(k) != b.get(k)}
        if p:
            out[sh] = p
    return out


def _sheet_order(resp, steps, edits):
    names = [s.get("name") for s in ((resp or {}).get("spreadsheet_data") or {}).get("sheets") or []
             if isinstance(s, dict) and s.get("name")]
    for x in list(steps) + list(edits):
        if x.get("sheet") and x["sheet"] not in names:
            names.append(x["sheet"])
    return names


def lesson_replay(lesson, kind, events, calls, data_store):
    """LessonReplay: exercises, chat, mark windows, Text doc and answers, and one
    frame per logged event (fill/paste batches share one; a marks_off frame where a 20 s timer ends a hint)."""
    events = sorted(events, key=lambda e: (e["t"], e.get("i") or 0))
    starts = start_responses(calls or [])
    ex_ids = []
    for e in events:
        if e.get("type") == "exercise_ready" and e.get("exercise") and e["exercise"] not in ex_ids:
            ex_ids.append(e["exercise"])
    info, exercises, windows = {}, {}, []
    for ex in ex_ids:
        resp = starts.get(ex)
        ready = next(e for e in events if e.get("type") == "exercise_ready" and e.get("exercise") == ex)
        ex_events = [e for e in events if e.get("exercise") == ex]
        edits = [e for e in ex_events if e.get("type") == "cell_edit"]
        snaps = snapshot_points(calls or [], events, ex)
        psteps = plan_steps(resp, ready)
        shown = list(ready.get("steps") or []) or psteps
        clear = ex_events + [e for e in events if e.get("type") in LESSON_EVENTS and e.get("exercise") != ex]
        ws = hint_windows(ex, psteps, resp, clear)
        windows += ws
        info[ex] = {"start": cells_from_start(resp), "edits": edits, "snaps": snaps, "events": ex_events,
                    "n": ready.get("n_steps") or len(shown)}
        exercises[ex] = {
            "sheet_order": _sheet_order(resp, shown, edits),
            "scenario": (((resp or {}).get("exercise_plan") or {}).get("scenario")) or "",
            "start_logged": resp is not None,
            "steps": [{"goal": s.get("goal", ""), "cells": list(s.get("cells") or []), "sheet": s.get("sheet", ""),
                       "hint": tutor_help.hint_text(psteps[i] if i < len(psteps) else s, i)}
                      for i, s in enumerate(shown)]}
    windows.sort(key=lambda w: w["t_on"])

    # frame skeletons: (t, order, event or None, ex)
    skel, active = [], None
    for e in events:
        if e.get("type") == "exercise_ready" and e.get("exercise") in info:
            active = e["exercise"]
        ex = e.get("exercise") if e.get("exercise") in info else active
        if e.get("type") == "cell_edit" and skel and skel[-1][2] is not None and skel[-1][2].get("type") == "cell_edit" \
                and skel[-1][0] == e["t"] and skel[-1][3] == ex:
            continue
        skel.append((e["t"], 0, e, ex))
    for w in windows:
        if w["why_off"] == "timer":
            skel.append((w["t_off"], 1, None, w["ex"]))
    skel.sort(key=lambda s: (s[0], s[1]))

    frames, last_sheet = [], {}
    for t, _, e, ex in skel:
        f = {"t": t, "i": e.get("i") if e else None, "type": e["type"] if e else "marks_off", "ex": ex,
             "sel": None, "steps": None, "review": None, "suspect": []}
        if ex is not None:
            x = info[ex]
            sheet = sheet_at(x["start"], x["edits"], x["snaps"], t)
            if ex not in last_sheet:
                f["full"] = sheet
            else:
                p = _diff(last_sheet[ex], sheet)
                if p:
                    f["patch"] = p
            last_sheet[ex] = sheet
            f["sel"] = selection_at(x["edits"], x["snaps"], t)
            f["steps"] = steps_at(x["n"], x["events"], t)
            f["review"] = review_at(x["events"], t)
            f["suspect"] = suspects(x["start"], x["edits"], x["snaps"], t)
        frames.append(f)

    return {"lesson": lesson, "kind": kind, "exercises": exercises,
            "chat": chat_lines(events, kind, starts, windows),
            "marks": windows,
            "doc": text_doc(data_store, lesson) if kind == "text" else None,
            "answers": answers_from(events), "frames": frames}


def _apply(sheet, f):
    if "full" in f:
        sheet = {sh: dict(c) for sh, c in f["full"].items()}
    for sh, cells in (f.get("patch") or {}).items():
        d = sheet.setdefault(sh, {})
        for k, v in cells.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
    return sheet


def expand(lr):
    """Full sheet per frame (None for frames with no exercise), by folding full + patches per exercise."""
    cur, out = {}, []
    for f in lr["frames"]:
        ex = f.get("ex")
        if ex is None:
            out.append(None)
            continue
        cur[ex] = _apply(cur.get(ex) or {}, f)
        out.append({sh: dict(c) for sh, c in cur[ex].items()})
    return out


def frame_at(lr, T):
    k = 0
    for j, f in enumerate(lr["frames"]):
        if f["t"] <= T:
            k = j
        else:
            break
    return k


def state_at(lr, T, force_marks=False):
    """What the replay screen shows at T (Python mirror of the page lookup)."""
    fr = lr["frames"]
    if not fr:
        return {"frame": None, "ex": None, "sheet": None, "sel": None, "steps": None, "review": None, "suspect": [],
                "chat": [], "waiting": False, "marks": None, "answers": []}
    k = frame_at(lr, T)
    f = fr[k]
    ex = f.get("ex")
    sheet = None
    if ex is not None:
        sheet = {}
        for g in fr[:k + 1]:
            if g.get("ex") == ex:
                sheet = _apply(sheet, g)
    chat, waiting = chat_at(lr["chat"], ex, T)
    return {"frame": k, "ex": ex, "sheet": sheet, "sel": f.get("sel"), "steps": f.get("steps"),
            "review": f.get("review"), "suspect": f.get("suspect") or [], "chat": chat, "waiting": waiting,
            "marks": marks_at(lr["marks"], ex, T, force_marks) if ex is not None else None,
            "answers": [a for a in lr["answers"] if a["t"] <= T]}


TIME = re.compile(r"^(\d{1,2}):(\d\d):(\d\d)(?:\.(\d{1,3}))?$")


def resolve_time(lr, hhmmss):
    """'HH:MM:SS[.mmm]' UTC on the UTC date of the lesson's first frame (next day if more than 1 h earlier)."""
    m = TIME.match(str(hhmmss).strip())
    if not m:
        raise ValueError(f"bad time {hhmmss!r}")
    t0 = lr["frames"][0]["t"] if lr.get("frames") else 0
    d = datetime.fromtimestamp(t0 / 1000, timezone.utc).replace(hour=int(m[1]), minute=int(m[2]), second=int(m[3]),
                                                               microsecond=int((m[4] or "0").ljust(3, "0")) * 1000)
    t = int(d.timestamp() * 1000)
    if t < t0 - 3600000:
        t += int(timedelta(days=1).total_seconds() * 1000)
    return t


def _data_store(folder):
    for n in ("frontend/data_store.json", "data_store.json"):
        p = Path(folder) / n
        if p.is_file():
            try:
                return json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError):
                return None
    return None


def build_participant(events, calls, folder):
    """{"lessons": {L: LessonReplay}, "bytes": n} for every lesson group L1..L10 in the normalized events."""
    ds = _data_store(folder)
    groups = {}
    for e in events:
        if re.fullmatch(r"L\d+", str(e.get("grp"))):
            groups.setdefault(e["grp"], []).append(e)
    lessons = {}
    for L in sorted(groups, key=lambda g: int(g[1:])):
        evs = groups[L]
        cond = next((e.get("condition") for e in evs if e.get("type") == "lesson_started" and e.get("condition")), None)
        cond = cond or next((e.get("condition") for e in evs if e.get("condition")), None)
        kind = "text" if cond == "Text" else "doing"
        lessons[L] = lesson_replay(L, kind, evs, calls, ds)
    return {"lessons": lessons, "bytes": len(json.dumps(lessons, ensure_ascii=False, default=str))}
