#!/usr/bin/env python3
"""Participant trace viewer.

Reads one or more participant folders (tester-logs/pNNN with frontend/events.jsonl, backend/traces/*.jsonl,
backend/http.log, frontend/final_test_snapshot.json, console/*.log; or an archive folder with events.jsonl) and
writes one self-contained, offline HTML page with three linked views: overview grid, session timeline and
trace explorer. Metrics come from analyze.py (analyze.compute), so they match its CSV output. Stdlib only.

Usage: python3 viewer.py FOLDER [FOLDER ...] [--out FILE] [--max-chars N]
  --out: output file (default frontend/user_data/analysis/viewer.html, git-ignored). Real logs must never be
         committed, so keep the page in a git-ignored place.
  --max-chars: strings longer than this are cut (default 100000).
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze  # noqa: E402
import replay  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = Path(__file__).with_name("viewer_template.html")
DEFAULT_OUT = ROOT / "frontend" / "user_data" / "analysis" / "viewer.html"
PLACEHOLDER = "/*__DATA__*/"
WARN_BYTES = 15 * 1024 * 1024

# No model name is logged (llm_type None, model_name null): models as set in the backend config.
DEFAULT_MODEL = "gpt-5.5-2026-04-23"
MODELS = {"OpeningMessageGenerator": "gpt-5.4-mini-2026-03-17"}
MODEL_NOTE = "not logged; from config"


def model_for(agent):
    return f"{MODELS.get(agent, DEFAULT_MODEL)} (from config)"


# ---- small helpers -------------------------------------------------------------------
def utc_ms(s):
    """'2026-01-01 10:00:00' (http.log, UTC) -> ms since epoch."""
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)


def iso_ms(s):
    """ISO time with or without zone (traces) -> ms; None if missing or bad. No zone = UTC."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def cut(s, n):
    return s if len(s) <= n else s[:n] + f"\n[cut {len(s) - n} chars]"


def cut_all(o, n):
    """Cut every string longer than n inside o (dicts and lists, recursively)."""
    if isinstance(o, str):
        return cut(o, n)
    if isinstance(o, list):
        return [cut_all(x, n) for x in o]
    if isinstance(o, dict):
        return {k: cut_all(v, n) for k, v in o.items()}
    return o


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, indent=2)


# ---- http.log --------------------------------------------------------------------------
HEAD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \| (>>>|<<<|!!!) (\S+) (\S+)"
                  r"(?: \[(\d+)\])?(?: (?:failed )?\((\d+(?:\.\d+)?)s\))?(?::? (.*))?$")


def body_of(lines):
    text = "".join(lines).strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def parse_http(path, warns=None):
    """Calls of one http.log: [{id, t_ms, method, path, req, resp, status, dur}]. status None = no response logged,
    "error" = a !!! line (resp = its error text). A response goes to the open request of the same method and path
    whose start best fits (response time - duration), so concurrent calls pair up right."""
    warns = [] if warns is None else warns
    blocks, cur, stray = [], None, 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = HEAD.match(line.rstrip("\n"))
            if m:
                cur = {"ts": utc_ms(m[1]), "dir": m[2], "method": m[3], "path": m[4],
                       "status": int(m[5]) if m[5] else None, "dur": float(m[6]) if m[6] else None,
                       "err": m[7], "body": []}
                blocks.append(cur)
            elif cur:
                cur["body"].append(line)
            elif line.strip():
                stray += 1
    if stray:
        warns.append(f"{path}: {stray} lines before the first request line, ignored")
    calls, pending = [], {}
    for b in blocks:
        body = body_of(b["body"])
        key = (b["method"], b["path"])
        if b["dir"] == ">>>":
            c = {"id": f"h{len(calls) + 1:03d}", "t_ms": b["ts"], "method": b["method"], "path": b["path"],
                 "req": body, "resp": None, "status": None, "dur": None}
            calls.append(c)
            pending.setdefault(key, []).append(c)
            continue
        q = pending.get(key) or []
        start = b["ts"] - (b["dur"] or 0) * 1000
        c = min(q, key=lambda r: abs(start - r["t_ms"])) if q else None
        if c is None:
            warns.append(f"{path}: response with no request: {b['method']} {b['path']} at {b['ts']}")
            c = {"id": f"h{len(calls) + 1:03d}", "t_ms": int(start), "method": b["method"], "path": b["path"],
                 "req": None}
            calls.append(c)
        else:
            q.remove(c)
        c.update(status=b["status"] if b["dir"] == "<<<" else "error", dur=b["dur"],
                 resp=body if b["dir"] == "<<<" else (b["err"] or as_text(body)))
    return calls


# ---- traces ----------------------------------------------------------------------------
JUDGE = re.compile(r"^step_3_judge_(.+)_attempt_(\d+)$")
TOPIC = re.compile(r"(L\d+):")


def tok_of(u, reas=None):
    if not isinstance(u, dict):
        return None
    return {"in": u.get("input_tokens") or 0, "out": u.get("output_tokens") or 0,
            "reas": u.get("reasoning_tokens") if reas is None else reas, "total": u.get("total_tokens") or 0}


def new_trace(tid, typ, ex, started):
    return {"id": tid, "source": "trace", "type": typ, "exercise_id": ex, "lesson": None, "lesson_topic": None,
            "started_ms": started, "dur": None, "success": None, "error": None, "tok": None, "judge": [],
            "quality_passed": None, "spans": [], "other_s": 0, "snapshot": None, "user_message": None, "http": None,
            "_ended": False}


def load_traces(paths, warns=None):
    """Every trace of the given traces_*.jsonl files (read in name order, so a trace may span two days).
    user_message and sheet_snapshot records attach to the next exercise_chat trace of the same exercise. Spans with no
    trace_start get a trace of type "orphan"; a trace with no trace_end has success None (not finished). Judge results
    come from trace_end.quality (spans say success even when the judge failed)."""
    warns = [] if warns is None else warns
    recs = []
    for p in sorted(map(Path, paths), key=lambda p: p.name):
        with open(p, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    recs.append(json.loads(line))
                except ValueError:
                    warns.append(f"{p}: line {n} is not JSON, skipped")
    traces, pending = {}, {}
    for r in recs:
        ev, tid = r.get("event"), r.get("trace_id")
        if ev == "trace_start":
            t = new_trace(tid, r.get("trace_type") or "?", r.get("exercise_id"), iso_ms(r.get("started_at")))
            m = TOPIC.match(str((r.get("metadata") or {}).get("topic") or ""))
            t["lesson_topic"] = m.group(1) if m else None
            t["topic"] = (r.get("metadata") or {}).get("topic")
            if t["type"] == "exercise_chat":
                got = pending.pop(r.get("exercise_id"), {})
                t["user_message"] = got.get("user_message")
                t["snapshot"] = got.get("snapshot")
            if tid in traces:
                warns.append(f"trace {tid}: started twice, keeping the first")
                continue
            traces[tid] = t
        elif ev == "span":
            t = traces.get(tid)
            if t is None:
                warns.append(f"spans of trace {tid} have no trace_start (kept as an orphan trace)")
                t = traces[tid] = new_trace(tid, "orphan", r.get("exercise_id"), None)
            agent = r.get("agent_name") or r.get("agent") or "?"
            t["spans"].append({
                "agent": agent, "label": r.get("step_label") or "", "t0": 0, "dur": r.get("duration_seconds") or 0,
                "tok": tok_of(r.get("token_usage")), "success": r.get("success"), "error": r.get("error"),
                "failed_attempt": False, "judge_reason": None, "model": model_for(agent),
                "input": [{"role": str(m.get("role", "")), "content": as_text(m.get("content"))}
                          for m in (r.get("input_messages") or []) if isinstance(m, dict)],
                "thinking": r.get("thinking"), "raw": as_text(r.get("raw_response")), "parsed": r.get("parsed_output"),
            })
        elif ev == "trace_end":
            t = traces.get(tid)
            if t is None:
                warns.append(f"trace {tid}: trace_end with no trace_start or spans, skipped")
                continue
            t["_ended"] = True
            t["dur"] = r.get("total_duration_seconds")
            t["success"] = r.get("success")
            t["error"] = r.get("error")
            reas = sum((s["tok"] or {}).get("reas") or 0 for s in t["spans"])
            t["tok"] = tok_of(r.get("total_tokens"), reas)
            q = r.get("quality") or {}
            t["quality_passed"] = q.get("quality_passed")
            for sh in q.get("sheets") or []:
                for a in sh.get("attempts") or []:
                    t["judge"].append({"sheet": sh.get("name"), "attempt": a.get("attempt"), "passed": a.get("passed"),
                                       "reason": a.get("reason")})
        elif ev == "user_message":
            pending.setdefault(r.get("exercise_id"), {})["user_message"] = r.get("content")
        elif ev == "sheet_snapshot":
            pending.setdefault(r.get("exercise_id"), {})["snapshot"] = {"sheets": r.get("cell_values") or {}}
    for t in traces.values():
        off = 0
        for s in t["spans"]:
            s["t0"] = round(off, 3)
            off += s["dur"]
            m = JUDGE.match(s["label"])
            if m:
                j = next((j for j in t["judge"] if j["sheet"] == m.group(1) and str(j["attempt"]) == m.group(2)), None)
                if j:
                    s["failed_attempt"] = j["passed"] is False
                    s["judge_reason"] = j["reason"]
        if t["dur"] is None:
            t["dur"] = round(off, 3)
        t["other_s"] = round(max(0, t["dur"] - off), 3)
        if t["tok"] is None and t["spans"] and any(s["tok"] for s in t["spans"]) and not t["_ended"]:
            ts = [s["tok"] for s in t["spans"] if s["tok"]]
            t["tok"] = {k: sum(x.get(k) or 0 for x in ts) for k in ("in", "out", "reas", "total")}
        if t["started_ms"] is None:
            t["started_ms"] = 0
        if not t["_ended"] and t["type"] != "orphan":
            warns.append(f"trace {t['id']} ({t['type']}): no trace_end (not finished)")
        del t["_ended"]
    if pending:
        warns.append(f"sheet snapshots or user messages with no later chat trace: exercises {sorted(map(str, pending))}")
    return list(traces.values())


# ---- events ----------------------------------------------------------------------------
KIND = {"cell_edit": "edit", "test_cell_edit": "edit",
        "step_checked": "check", "step_solved": "check", "quiz_answered": "check", "test_item_result": "check",
        "hint_requested": "hint", "answer_requested": "hint",
        "review_ready": "review", "slide_viewed": "review", "beat_shown": "review", "next_clicked": "review",
        "review_completed": "review", "review_abandoned": "review", "slide_replayed": "review",
        "chat_message": "chat"}


def kind_of(e):
    t = e["type"]
    if t == "review_requested":
        return "hint" if e.get("trigger") == "show_answer" else "review"
    return KIND.get(t, "mile")


def norm_events(events):
    """Events (sorted by t_ms) with i, t, grp ("Pre", "L1".."L10", "Final"), kind and practice added.
    Final = at or after the first test_confirmed/test_started, or any test_* type; Pre = before the first
    lesson_started; else the event's lesson (no lesson: the lesson started last)."""
    t_test = next((e["t_ms"] for e in events if e["type"] in ("test_confirmed", "test_started")), None)
    t_first = next((e["t_ms"] for e in events if e["type"] == "lesson_started"), None)
    out, cur = [], None
    for i, e in enumerate(events):
        t = e.get("t_ms") or 0
        if e["type"] == "lesson_started":
            cur = e.get("lesson")
        if e["type"].startswith("test_") or (t_test is not None and t >= t_test):
            grp = "Final"
        elif t_first is None or t < t_first:
            grp = "Pre"
        else:
            grp = e.get("lesson") or cur or "?"
        x = {k: v for k, v in e.items() if not k.startswith("_")}
        x.update(i=i, t=t, grp=grp, kind=kind_of(e), practice=(e.get("try") or 1) >= 2)
        if e["type"] == "answer_requested" or (e["type"] == "review_requested" and e.get("trigger") == "show_answer"):
            x["show_answer"] = True
        out.append(x)
    return out


# ---- joins -----------------------------------------------------------------------------
DUP = {"/start-exercise": "exercise_generation", "/review-script": "review_script"}
LS = re.compile(r"'id': '(L\d+)'")


def dup_type(c):
    if c["path"] == "/chat-with-tutor":
        return "exercise_chat" if isinstance(c["req"], dict) and c["req"].get("mode") == "exercise" else None
    return DUP.get(c["path"])


def is_floating(c):
    return c["path"] == "/chat-with-tutor" and dup_type(c) is None


def http_lesson(call, starts):
    req = call.get("req")
    m = LS.search(str(req.get("learning_session", ""))) if isinstance(req, dict) else None
    if m:
        return m.group(1)
    return next((L for t, L in reversed(starts) if t <= call["t_ms"] + 1000), "Pre")


def end_ms(t):
    return (t["started_ms"] or 0) + int((t["dur"] or 0) * 1000)


def clock_check(traces, calls, warns, who):
    """Shift http times by whole hours when they disagree with the traces by more than 30 min."""
    by_ex = {t["exercise_id"]: t for t in traces if t["type"] == "exercise_generation"}
    diffs = [by_ex[c["resp"]["exercise_id"]]["started_ms"] - c["t_ms"] for c in calls
             if c["path"] == "/start-exercise" and isinstance(c["resp"], dict) and c["resp"].get("exercise_id") in by_ex]
    if not diffs:
        return
    med = statistics.median(diffs)
    if abs(med) > 30 * 60 * 1000:
        hours = round(med / 3600000)
        for c in calls:
            c["t_ms"] += hours * 3600000
        warns.append(f"{who}: http.log clock is {med / 3600000:.2f} h off the traces; shifted by {hours} h")


def http_trace(who, c, lesson):
    ok = None if c["status"] is None else c["status"] == 200
    err = None
    if c["status"] is None:
        err = "no response logged"
    elif not ok:
        err = as_text(c["resp"])[:2000]
    return {"id": f"{who}-{c['id']}", "source": "http", "type": "http", "endpoint": c["path"],
            "exercise_id": (c["req"] or {}).get("exercise_id") if isinstance(c["req"], dict) else None,
            "lesson": lesson, "lesson_topic": None, "started_ms": c["t_ms"], "dur": c["dur"] or 0, "success": ok,
            "error": err, "tok": None, "judge": [], "quality_passed": None, "other_s": 0, "snapshot": None,
            "user_message": None, "http": {"id": c["id"], "status": c["status"], "dur": c["dur"]},
            "spans": [{"agent": "http.log", "label": f"{c['method']} {c['path']}", "t0": 0, "dur": c["dur"] or 0,
                       "tok": None, "success": ok, "error": err, "failed_attempt": False, "judge_reason": None,
                       "model": model_for(None), "input": [{"role": "request", "content": as_text(c["req"])}],
                       "thinking": None, "raw": as_text(c["resp"]), "parsed": None}]}


def join(who, events, traces, calls, warns):
    """Lesson of every trace and call, http duplicates linked to their trace (one to one), unlinked POSTs turned into
    source "http" traces, and events linked to traces (event["trace"]). Returns (traces, http rows)."""
    ex_lesson = {}
    for e in events:
        if e["type"] == "exercise_ready" and e.get("exercise"):
            ex_lesson.setdefault(e["exercise"], e.get("lesson"))
    topic_of_ex = {t["exercise_id"]: t["lesson_topic"] for t in traces if t.get("lesson_topic")}
    for t in traces:
        topic = t.get("lesson_topic") or topic_of_ex.get(t["exercise_id"])
        evl = ex_lesson.get(t["exercise_id"])
        if evl and topic and evl != topic:
            warns.append(f"{who}: exercise {t['exercise_id']} is {evl} in events but {topic} in its trace topic; "
                         "using the events")
        t["lesson"] = evl or topic or "?"

    clock_check(traces, calls, warns, who)
    starts = [(e["t"], e.get("lesson")) for e in events if e["type"] == "lesson_started"]
    out_http = []
    for c in calls:
        c["lesson"] = http_lesson(c, starts)
        c["linked_trace"] = None
        tt = dup_type(c)
        if tt:
            cands = [t for t in traces if t["type"] == tt and not t["http"]
                     and -1000 <= (t["started_ms"] or 0) - c["t_ms"] <= 3000]
            if c["path"] == "/start-exercise" and isinstance(c["resp"], dict):
                cands = [t for t in cands if t["exercise_id"] == c["resp"].get("exercise_id")] or cands
            if cands:
                t = min(cands, key=lambda t: abs(t["started_ms"] - c["t_ms"]))
                t["http"] = {"id": c["id"], "status": c["status"], "dur": c["dur"]}
                c["linked_trace"] = t["id"]
    for t in traces:
        if t["type"] == "exercise_chat" and not t["http"]:
            warns.append(f"{who}: exercise chat trace {t['id']} has no http.log call")

    all_traces = list(traces)
    for c in calls:
        row = {k: c[k] for k in ("id", "t_ms", "method", "path", "status", "dur", "lesson", "linked_trace")}
        if c["linked_trace"]:
            row["kind"] = "llm"
        elif c["method"] == "POST":
            t = http_trace(who, c, c["lesson"])
            all_traces.append(t)
            row["kind"], row["linked_trace"] = "llm", t["id"]
        else:
            row["kind"] = "other"
            row["req"], row["resp"] = c["req"], c["resp"]
        if row["status"] is None:
            row["status"] = "none"
        out_http.append(row)

    # events -> traces
    gen = {t["exercise_id"]: t for t in all_traces if t["type"] == "exercise_generation"}
    chats = [t for t in all_traces if t["type"] == "exercise_chat"]
    floating = [t for t in all_traces if t["source"] == "http" and t.get("endpoint") == "/chat-with-tutor"]
    used = set()
    last = {}
    for e in events:
        if e["type"] == "exercise_ready" and e.get("exercise") in gen:
            e["trace"] = gen[e["exercise"]]["id"]
        elif e["type"] == "review_ready":
            cands = [t for t in all_traces if t["type"] == "review_script" and t["exercise_id"] == e.get("exercise")
                     and end_ms(t) <= e["t"] + 2000]
            if cands:
                e["trace"] = max(cands, key=end_ms)["id"]
        elif e["type"] == "chat_message":
            where = e.get("where")
            if e.get("role") == "user" and where == "exercise":
                cands = [t for t in chats if t["exercise_id"] == e.get("exercise") and t["id"] not in used
                         and -2000 <= t["started_ms"] - e["t"] <= 5000]
                if cands:
                    t = min(cands, key=lambda t: abs(t["started_ms"] - e["t"]))
                    used.add(t["id"])
                    e["trace"] = last[where] = t["id"]
                else:
                    last.pop(where, None)
            elif e.get("role") == "user" and where == "floating":
                cands = [t for t in floating if t["id"] not in used and -5000 <= t["started_ms"] - e["t"] <= 10000]
                if cands:
                    t = min(cands, key=lambda t: abs(t["started_ms"] - e["t"]))
                    used.add(t["id"])
                    e["trace"] = last[where] = t["id"]
                else:
                    last.pop(where, None)
            elif e.get("role") == "assistant" and where in last:
                e["trace"] = last.pop(where)
    return all_traces, out_http


# ---- files of one folder -------------------------------------------------------------
def find(folder, *names):
    for n in names:
        p = Path(folder) / n
        if p.exists():
            return p
    return None


SNAP_ROWS, SNAP_COLS = 40, 12


def univer_grid(sheet):
    """Univer sheet -> {name, cells: rows x cols of formula or value}, at most SNAP_ROWS x SNAP_COLS."""
    cd = sheet.get("cellData") or {}
    rows = []
    rkeys = sorted(int(k) for k in cd if str(k).isdigit())
    if not rkeys:
        return {"name": sheet.get("name"), "cells": []}
    n_r = min(max(rkeys) + 1, SNAP_ROWS)
    n_c = 0
    for r in rkeys:
        if r < n_r:
            ks = [int(k) for k in cd[str(r)] if str(k).isdigit()] if isinstance(cd[str(r)], dict) else []
            n_c = max([n_c] + [k + 1 for k in ks])
    n_c = min(n_c, SNAP_COLS)
    for r in range(n_r):
        row = cd.get(str(r)) or {}
        out = []
        for c in range(n_c):
            cell = row.get(str(c)) or {}
            v = cell.get("f") or cell.get("v")
            out.append("" if v is None else v)
        rows.append(out)
    return {"name": sheet.get("name"), "cells": rows}


def final_snapshots(path, warns):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as e:
        warns.append(f"{path}: cannot read ({e})")
        return {}
    out = {}
    for item, wb in (d.get("snapshots") or {}).items():
        sheets = (wb or {}).get("sheets") or {}
        order = (wb or {}).get("sheetOrder") or list(sheets)
        if order and order[0] in sheets:
            out[item] = univer_grid(sheets[order[0]])
    return out


ERR_LINE = re.compile(r"\| (ERROR|CRITICAL) |Traceback \(most recent call last\)")


def console_errors(folder):
    n, firsts = 0, []
    for p in sorted((Path(folder) / "console").glob("*.log")):
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if ERR_LINE.search(line):
                    n += 1
                    if len(firsts) < 20:
                        firsts.append(f"{p.name}: {line.rstrip()[:500]}")
    return {"n": n, "first": firsts}


def sheet_names(traces, events):
    """{exercise_id: [sheet names in plan order]} from the planner span, else from exercise_ready steps."""
    out = {}
    for t in traces:
        for s in t["spans"]:
            if s["agent"] == "ExercisePlanner" and isinstance(s["parsed"], dict):
                names = [x.get("name") for x in s["parsed"].get("sheets") or [] if isinstance(x, dict)]
                if names:
                    out[t["exercise_id"]] = names
    for e in events:
        if e["type"] == "exercise_ready" and e.get("exercise") not in out:
            names = []
            for s in e.get("steps") or []:
                if s.get("sheet") and s["sheet"] not in names:
                    names.append(s["sheet"])
            out[e.get("exercise")] = names
    return out


def rename_snapshot(t, names):
    """Sheet keys sheet1, sheet2... -> real sheet names when the counts agree."""
    snap = t.get("snapshot")
    if not snap:
        return
    keys = list(snap["sheets"])
    nm = names.get(t["exercise_id"]) or []
    if len(nm) == len(keys) and len(set(nm)) == len(nm):
        snap["sheets"] = {n: snap["sheets"][k] for k, n in zip(keys, nm)}


# ---- assembly --------------------------------------------------------------------------
def lessons_meta():
    try:
        return [{"id": l["id"], "title": l.get("topic", ""), "band": l.get("band", "")}
                for l in json.load(open(analyze.CURRICULUM, encoding="utf-8"))]
    except (OSError, ValueError, KeyError, TypeError):
        return [{"id": f"L{i}", "title": "", "band": ""} for i in range(1, 11)]


def final_test_titles():
    """{item id: {title, task}} of the final test questions, for the no-scores timeline. Never the answers."""
    try:
        items = json.load(open(ROOT / "frontend" / "assets" / "final_test.json", encoding="utf-8"))["items"]
        return {i["id"]: {"title": i.get("title", ""), "task": i.get("task", "")} for i in items}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def num_or_none(v):
    return None if v in ("", None) else v


def build_lessons(src, events, raw_events, steps, lessons, traces, group, meta):
    gone = analyze.superseded(raw_events) if raw_events else {}
    my_steps = [s for s in steps if s["source"] == src]
    rows = {l["lesson"]: l for l in lessons if l["source"] == src}
    kept_events = analyze.first_try(raw_events) if raw_events else []
    gen = {t["exercise_id"]: t for t in traces if t["type"] == "exercise_generation"}
    out = []
    for L in [m["id"] for m in meta]:
        row = rows.get(L)
        st = next((e for e in events if e["type"] == "lesson_started" and e.get("lesson") == L), None)
        dn = next((e for e in events if e["type"] == "lesson_done" and e.get("lesson") == L), None)
        cond = row["condition"] if row else analyze.rule_condition(L, group)
        exercises = []
        for e in events:
            if e["type"] != "exercise_ready" or e.get("lesson") != L:
                continue
            ex = e.get("exercise")
            if any(x["id"] == ex for x in exercises):
                continue
            spec = {s.get("index"): s for s in e.get("steps") or []}
            srows = [s for s in my_steps if s["exercise"] == ex]
            if srows:
                st_rows = [{**s, "goal": spec.get(s["step"] - 1, {}).get("goal", ""),
                            "formula": spec.get(s["step"] - 1, {}).get("formula", ""),
                            "hint": spec.get(s["step"] - 1, {}).get("hint", "")} for s in srows]
            else:
                st_rows = [{"step": i + 1, "cells": " ".join(s.get("cells") or []), "sheet": s.get("sheet", ""),
                            "goal": s.get("goal", ""), "formula": s.get("formula", ""), "hint": s.get("hint", ""),
                            "outcome": "replaced" if ex in gone else "", "mistakes": ""}
                           for i, s in enumerate(e.get("steps") or [])]
            g = gen.get(ex)
            exercises.append({"id": ex, "replaced": ex in gone,
                              "quality_passed": e.get("quality_passed", g["quality_passed"] if g else None),
                              "n_steps": e.get("n_steps") or len(e.get("steps") or []), "steps": st_rows})
        kept = {x["id"] for x in exercises if not x["replaced"]}
        mistakes = sum(1 for e in kept_events if e["type"] == "step_checked" and e.get("exercise") in kept
                       and e.get("status") != "correct")
        out.append({
            "id": L, "condition": cond, "metrics": row, "started": bool(st), "done": bool(dn),
            "start_ms": st["t"] if st else None, "end_ms": dn["t"] if dn else None, "exercises": exercises,
            "mistakes": mistakes if cond == "Doing" else None,
            "trace_ids": [t["id"] for t in traces if t["lesson"] == L],
        })
    return out


def files_of(folder):
    f = Path(folder)
    ev = analyze.events_dir(f) / "events.jsonl"
    traces = sorted((f / "backend" / "traces").glob("traces_*.jsonl")) + sorted((f / "traces").glob("traces_*.jsonl"))
    http = find(f, "backend/http.log", "http.log")
    fin = find(f, "frontend/final_test_snapshot.json", "final_test_snapshot.json")
    return {"events": ev.is_file() and ev.stat().st_size > 0, "traces": traces, "http": http, "final_test": fin,
            "console": (f / "console").is_dir()}


def grp_of_trace(t, events):
    """Timeline group of a trace: Final after the test started, else its lesson, else Pre (before the first lesson)."""
    t_test = next((e["t"] for e in events if e["type"] in ("test_confirmed", "test_started")), None)
    t_first = next((e["t"] for e in events if e["type"] == "lesson_started"), None)
    start = t["started_ms"] or 0
    if t_test is not None and start >= t_test:
        return "Final"
    if t["lesson"] not in (None, "?", "Pre"):
        return t["lesson"]
    return "Pre" if t_first is None or start < t_first else "?"


def build(folders, max_chars=100000):
    """The JSON embedded in the page."""
    warns = []
    orig_warn = analyze.warn

    def collect(msg):
        warns.append(msg)
    analyze.warn = collect
    try:
        res = analyze.compute(folders)
    finally:
        analyze.warn = orig_warn
    meta_l = lessons_meta()
    people = {p["source"]: p for p in res["people"]}
    loaded = {src: ev for src, ev, *_ in res["loaded"]}
    items_by = {}
    for r in res["items"]:
        items_by.setdefault(r["source"], []).append(r)
    parts = []
    for folder in folders:
        src = Path(folder).name
        fl = files_of(folder)
        raw = loaded.get(src) or []
        if not raw:
            warns.append(f"{src}: no events (built from traces and http.log only)")
        events = norm_events(raw)
        if not fl["traces"]:
            warns.append(f"{src}: no traces files")
        if not fl["http"]:
            warns.append(f"{src}: no http.log")
        traces = load_traces(fl["traces"], warns) if fl["traces"] else []
        calls = parse_http(fl["http"], warns) if fl["http"] else []
        traces, http = join(src, events, traces, calls, warns)
        rp = None
        if raw:
            try:   # calls still hold req/resp here (the http rows drop them)
                rp = replay.build_participant(events, calls, folder)
            except Exception as e:  # a replay bug must never break the viewer
                warns.append(f"{src}: replay not built ({e})")
        names = sheet_names(traces, raw)
        for t in traces:
            rename_snapshot(t, names)
            t["grp"] = grp_of_trace(t, events)
        traces.sort(key=lambda t: t["started_ms"] or 0)
        p = people.get(src)
        pid = p["participant_id"] if p else None
        if pid is None:
            m = re.search(r"\d+", src)
            pid = int(m.group()) if m else None
        if p and not re.fullmatch(rf"[pP]0*{pid}", src):
            warns.append(f"{src}: folder name does not match participant_id {pid}; showing the folder name")
        group = p["group"] if p else ("A" if (pid or 1) % 2 == 1 else "B")
        if raw and not any(e.get("group") for e in raw):
            warns.append(f"{src}: no group in the log; using the odd/even rule ({group})")
        lessons = build_lessons(src, events, raw, res["steps"], res["lessons"], traces, group, meta_l) if raw else []
        items = items_by.get(src, [])
        snaps = final_snapshots(fl["final_test"], warns) if fl["final_test"] else {}
        kpi = None
        llm_tok = sum((t["tok"] or {}).get("total") or 0 for t in traces)
        llm_s = round(sum(t["dur"] or 0 for t in traces), 1)
        if p:
            st, sub = (next((e for e in events if e["type"] == t), None) for t in ("test_started", "test_submitted"))
            kpi = {"hint_alone_n": p["hint_alone"], "hinted_n": p["hinted_steps"],
                   "minutes_doing": num_or_none(p["minutes_doing_total"]),
                   "minutes_text": num_or_none(p["minutes_text_total"]),
                   "quiz_right": p["quiz_right"], "quiz_n": p["quiz_right"] + p["quiz_wrong"] + p["quiz_blank"],
                   "final_score": num_or_none(p["final_score_0_4"]), "final_items": len(items),
                   "final_minutes": num_or_none(p["final_minutes"]), "final_started": bool(st),
                   "final_submitted": bool(sub), "exercises_left_out": p["exercises_left_out"],
                   "answers_total": p["answers_total"], "llm_tokens": llm_tok, "llm_seconds": llm_s,
                   "n_traces": len(traces)}
        times = [e["t"] for e in events] + [t["started_ms"] for t in traces if t["started_ms"]]
        parts.append({
            "id": src, "pid": pid, "group": group,
            "start_ms": min(times) if times else None, "end_ms": max(times) if times else None,
            "files": {"events": fl["events"], "traces": len(fl["traces"]), "http": bool(fl["http"]),
                      "final_test": bool(fl["final_test"]), "console": fl["console"]},
            "kpi": kpi, "lessons": lessons, "events": events, "traces": traces, "http": http,
            "final_test": {"items": items, "snapshots": snaps},
            "console_errors": console_errors(folder),
        })
        if rp is not None:
            parts[-1]["replay"] = rp
    seen, uniq = {}, []
    for w in warns:
        if w in seen:
            seen[w] += 1
        else:
            seen[w] = 1
            uniq.append(w)
    warns = [w if seen[w] == 1 else f"{w} ({seen[w]} times)" for w in uniq]
    data = {"meta": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "folders": [Path(f).name for f in folders], "t_seconds": res["t_info"][0],
                     "t_rule": "computed" if res["t_info"][2] else "fallback", "warnings": warns,
                     "model_note": MODEL_NOTE},
            "lessons": meta_l, "test_items": final_test_titles(), "participants": cut_all(parts, max_chars)}
    return data


REPLAY_ASSETS = {"/*__REPLAY_CSS__*/": TEMPLATE.with_name("replay_view.css"),
                 "/*__REPLAY_JS__*/": TEMPLATE.with_name("replay_view.js")}


def render(data):
    html = TEMPLATE.read_text(encoding="utf-8")
    for ph, path in REPLAY_ASSETS.items():   # inline the replay screen, so the page stays one offline file
        if ph not in html:
            raise ValueError(f"{TEMPLATE}: no {ph} placeholder")
        if not path.is_file():
            raise ValueError(f"{path} is missing")
        html = html.replace(ph, path.read_text(encoding="utf-8"), 1)
    blob = json.dumps(data, ensure_ascii=False, default=str).replace("<", "\\u003c")
    if PLACEHOLDER not in html:
        raise ValueError(f"{TEMPLATE}: no {PLACEHOLDER} placeholder")
    return html.replace(PLACEHOLDER, blob, 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--max-chars", type=int, default=100000)
    args = ap.parse_args(argv)
    data = build(args.folders, args.max_chars)
    html = render(data)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    size = len(html.encode("utf-8"))
    for w in data["meta"]["warnings"]:
        print(f"WARNING: {w}", file=sys.stderr)
    if size > WARN_BYTES:
        print(f"WARNING: page is {size / 1e6:.1f} MB (over 15 MB); lower --max-chars", file=sys.stderr)
    print(f"Wrote {out} ({size / 1e6:.1f} MB, {len(data['participants'])} participants)")
    for p in data["participants"]:
        if p.get("replay"):
            print(f"Replay data: {p['id']} {p['replay']['bytes'] / 1000:.0f} kB")
    try:
        r = subprocess.run(["git", "check-ignore", "-q", str(out.resolve())], cwd=ROOT, capture_output=True)
        if r.returncode != 0:
            print(f"WARNING: {out} is not git-ignored. It holds real logs: never commit it.", file=sys.stderr)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
