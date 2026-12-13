"""Final test: pure helpers, no Streamlit import.

The state is one JSON-safe dict kept in st.session_state.final_test (persisted). Times are
epoch seconds passed in as `now`. Transitions return a list of (event_type, fields) for the
page to send with log_event(type, state={}, **fields); item events carry lesson + condition.

Public API
- load_items(path) / validate_items(items): read and check assets/final_test.json, sorted by order.
- item_step(item): the item's one exercise_plan step (sheet, target, formula, cells).
- create(participant_id, lessons_done, items, now): new state, phase "rules" (locks the app).
- is_locked(state): True from create on (phases rules, running, done).
- begin(state, now): phase "running", started_at, deadline; enters the first item. Once only.
- duration_s(): FINAL_TEST_DURATION_S env, default 1800.
- time_left(state, now) / expired(state, now) / format_clock(seconds): timer math.
- warning_due(state, now) / show_warning(state): the 5-minute warning, logged once.
- current_item_id(state): id of the item on screen.
- request_nav(state, action, now): action next/prev/submit/timeout; sets pending, bumps nonce.
- pending_ready(state, capture): a {item, snapshot} capture is for the current item and a nav waits.
- accept_snapshot(state, item_id, snapshot): store it only if item_id is the current item.
- apply_pending(state, items, now): do the waiting nav, or finalize on submit/timeout.
- pending_stale(state, now) / fallback(state, items, now): no capture after PENDING_WAIT_S ->
  use the last stored snapshot (snapshot_source "stale", or "none" if there is none).
- drain_edits(state, edits, drain): test edits -> test_cell_edit events + attempted; returns
  (events, other_edits) where other_edits are lesson leftovers for the normal cell_edit log.
- mark_item(item, snapshot): {"status", "right", "raw"} via step_check (rows name raw "content").
- finalize(state, items, now, reason): (results, events); idempotent.
- write_snapshots(state, path): snapshots + results JSON, temp file then rename.
- answer_highlight(item): [{"sheet", "ranges", "color"}] for the answer cell.
- sheet_key(item, run_id=None): per-item localStorage key for window.__SHEET_STORE__.

The page must stamp each item's edits with the item id (window.__EXERCISE_ID__ = item id), so
drain_edits can tell test edits from lesson leftovers.
"""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from pathlib import Path

from utils.curriculum import condition_for, group_for
from utils.step_check import check_cells, snapshot_cells, step_cell_results, step_status

FINAL_TEST_PATH = Path(__file__).resolve().parents[1] / "assets" / "final_test.json"
DEFAULT_DURATION_S = 1800
WARNING_AT_S = 300
PENDING_WAIT_S = 6
HIGHLIGHT_COLOR = "#fff3cd"
NAV_ACTIONS = ("next", "prev", "submit", "timeout")

_REQUIRED = ("id", "lesson", "order", "source", "title", "story", "task", "answer_sheet",
             "answer_cells", "exercise_plan", "spreadsheet_data", "expected_values", "probes")


# --- items -----------------------------------------------------------------

def item_step(item: dict) -> dict:
    plan = item.get("exercise_plan") or {}
    steps = plan.get("steps") if isinstance(plan, dict) and "steps" in plan else [plan]
    return (steps or [{}])[0]


def validate_items(items: list) -> list[dict]:
    if not isinstance(items, list) or not items:
        raise ValueError("final test: need a non-empty list of items")
    seen = set()
    for it in items:
        name = it.get("id") if isinstance(it, dict) else it
        missing = [k for k in _REQUIRED if not isinstance(it, dict) or it.get(k) in (None, "")]
        if missing:
            raise ValueError(f"final test item {name}: missing {missing}")
        if name in seen:
            raise ValueError(f"final test: duplicate id {name}")
        seen.add(name)
        if not re.fullmatch(r"L\d+", str(it["lesson"])):
            raise ValueError(f"{name}: lesson must look like L5")
        cells = it["answer_cells"]
        if not isinstance(cells, list) or len(cells) != 1:
            raise ValueError(f"{name}: answer_cells must hold exactly one cell")
        plan = it["exercise_plan"]
        steps = plan.get("steps") if isinstance(plan, dict) else None
        if not isinstance(steps, list) or len(steps) != 1:
            raise ValueError(f"{name}: exercise_plan.steps must hold exactly one step")
        step = steps[0]
        if any(not step.get(k) for k in ("sheet", "target", "formula", "cells")):
            raise ValueError(f"{name}: step needs sheet, target, formula, cells")
        if step["cells"] != cells or step["sheet"] != it["answer_sheet"]:
            raise ValueError(f"{name}: step sheet/cells must be the answer sheet/cells")
        if cells[0] not in (it["expected_values"].get(it["answer_sheet"]) or {}):
            raise ValueError(f"{name}: expected_values has no value for the answer cell")
        sheets = (it["spreadsheet_data"] or {}).get("sheets")
        if not isinstance(sheets, list) or not sheets:
            raise ValueError(f"{name}: spreadsheet_data.sheets is empty")
        if not isinstance(it["probes"], list):
            raise ValueError(f"{name}: probes must be a list")
    if len({it["order"] for it in items}) != len(items):
        raise ValueError("final test: order values must be distinct")
    return sorted(items, key=lambda i: i["order"])


def load_items(path: Path = FINAL_TEST_PATH) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_items(data["items"] if isinstance(data, dict) else data)


def _lesson_number(lesson: str) -> int:
    return int(str(lesson)[1:])


# --- state -----------------------------------------------------------------

def create(participant_id: int, lessons_done: list, items: list[dict], now: float,
           run_id: str | None = None) -> dict:
    group = group_for(participant_id)
    return {
        "phase": "rules",
        "run_id": run_id or uuid.uuid4().hex[:12],
        "participant": participant_id,
        "group": group,
        "lessons_done_at_start": list(lessons_done),
        "created_at": now,
        "started_at": None,
        "deadline": None,
        "duration_s": None,
        "order": [it["id"] for it in items],
        "meta": {it["id"]: {"lesson": it["lesson"], "order": it["order"], "source": it["source"],
                            "answer_sheet": it["answer_sheet"], "answer_cell": it["answer_cells"][0],
                            "condition": condition_for(_lesson_number(it["lesson"]), group)}
                 for it in items},
        "index": 0,
        "pending": None,
        "pending_since": None,
        "nonce": 0,
        "snapshots": {},
        "snapshot_source": {},
        "time_ms": {},
        "entered_at": None,
        "attempted": [],
        "last_drain": None,
        "warning_shown": False,
        "submit_reason": None,
        "submitted_at": None,
        "results": None,
    }


def is_locked(state) -> bool:
    return bool(state) and state.get("phase") in ("rules", "running", "done")


def current_item_id(state: dict) -> str | None:
    order = state.get("order") or []
    return order[state["index"]] if 0 <= state.get("index", 0) < len(order) else None


def _tags(state: dict, item_id: str) -> dict:
    m = state["meta"][item_id]
    return {"item": item_id, "lesson": m["lesson"], "condition": m["condition"]}


def _enter(state: dict, now: float, how: str) -> list:
    state["entered_at"] = now
    item = current_item_id(state)
    return [("test_item_viewed", {"item": item, "action": "enter", "how": how,
                                  "lesson": state["meta"][item]["lesson"],
                                  "condition": state["meta"][item]["condition"]})]


def _leave(state: dict, now: float, how: str) -> list:
    item = current_item_id(state)
    if state.get("entered_at") is None or item is None:
        return []
    ms = int(round((now - state["entered_at"]) * 1000))
    state["time_ms"][item] = state["time_ms"].get(item, 0) + max(ms, 0)
    state["entered_at"] = None
    return [("test_item_viewed", {"item": item, "action": "leave", "how": how,
                                  "lesson": state["meta"][item]["lesson"],
                                  "condition": state["meta"][item]["condition"]})]


def duration_s() -> int:
    try:
        return int(os.environ.get("FINAL_TEST_DURATION_S", DEFAULT_DURATION_S))
    except ValueError:
        return DEFAULT_DURATION_S


def begin(state: dict, now: float) -> list:
    if state.get("phase") != "rules":
        return []
    d = duration_s()
    state.update(phase="running", started_at=now, deadline=now + d, duration_s=d, index=0)
    return [("test_started", {"run_id": state["run_id"], "deadline": state["deadline"]})] + _enter(state, now, "begin")


# --- timer -----------------------------------------------------------------

def time_left(state: dict, now: float) -> float:
    if not state.get("deadline"):
        return float(state.get("duration_s") or duration_s())
    return max(0.0, state["deadline"] - now)


def expired(state: dict, now: float) -> bool:
    return state.get("phase") == "running" and now >= state["deadline"]


def format_clock(seconds: float) -> str:
    s = max(0, math.ceil(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def warning_due(state: dict, now: float) -> bool:
    return (state.get("phase") == "running" and not state.get("warning_shown")
            and time_left(state, now) <= WARNING_AT_S)


def show_warning(state: dict) -> list:
    if state.get("warning_shown"):
        return []
    state["warning_shown"] = True
    return [("test_warning_shown", {})]


# --- navigation + snapshots ------------------------------------------------

def request_nav(state: dict, action: str, now: float) -> None:
    if action not in NAV_ACTIONS:
        raise ValueError(f"unknown action {action}")
    if state.get("phase") != "running":
        return
    if state.get("pending") in ("submit", "timeout"):
        return  # a submit or timeout already waits: it wins
    state["pending"] = action
    state["pending_since"] = now
    state["nonce"] = state.get("nonce", 0) + 1


def pending_ready(state: dict, capture) -> bool:
    return (bool(state.get("pending")) and isinstance(capture, dict)
            and capture.get("item") == current_item_id(state) and bool(capture.get("snapshot")))


def accept_snapshot(state: dict, item_id: str, snapshot) -> bool:
    if state.get("phase") != "running" or item_id != current_item_id(state) or not snapshot:
        return False
    if isinstance(snapshot, dict) and "raw_snapshot" in snapshot:
        snapshot = snapshot["raw_snapshot"]
    state["snapshots"][item_id] = snapshot
    state["snapshot_source"][item_id] = "live"
    return True


def apply_pending(state: dict, items: list[dict], now: float) -> list:
    action = state.get("pending")
    if state.get("phase") != "running" or not action:
        return []
    state["pending"] = None
    state["pending_since"] = None
    if action in ("submit", "timeout"):
        events = _leave(state, now, action)
        return events + finalize(state, items, now, "button" if action == "submit" else "timeout")[1]
    new = state["index"] + (1 if action == "next" else -1)
    if not 0 <= new < len(state["order"]):
        return []
    events = _leave(state, now, action)
    state["index"] = new
    return events + _enter(state, now, action)


def pending_stale(state: dict, now: float, wait_s: float = PENDING_WAIT_S) -> bool:
    return bool(state.get("pending")) and now - (state.get("pending_since") or now) >= wait_s


def fallback(state: dict, items: list[dict], now: float) -> list:
    """No capture came: keep the last stored snapshot of the current item and go on."""
    item = current_item_id(state)
    if item is not None:
        state["snapshot_source"][item] = "stale" if item in state["snapshots"] else "none"
    return apply_pending(state, items, now)


def drain_edits(state: dict, edits: list, drain=None) -> tuple[list, list]:
    if drain is not None:
        if drain == state.get("last_drain"):
            return [], []
        state["last_drain"] = drain
    events, other = [], []
    for e in edits or []:
        if not isinstance(e, dict):
            continue
        item = e.get("item") or e.get("exercise")
        if item not in state["meta"]:
            other.append(e)
            continue
        events.append(("test_cell_edit", {"item": item, "cell": e.get("cell"),
                                          "lesson": state["meta"][item]["lesson"],
                                          "condition": state["meta"][item]["condition"]}))
        m = state["meta"][item]
        if e.get("cell") == m["answer_cell"] and e.get("sheet") in (None, m["answer_sheet"]) \
                and item not in state["attempted"]:
            state["attempted"].append(item)
    return events, other


# --- marking + results -----------------------------------------------------

def _answer_raw(item: dict, snapshot) -> object:
    cell = snapshot_cells(snapshot or {}).get(item["answer_sheet"], {}).get(item["answer_cells"][0], {})
    raw = cell.get("f") or cell.get("v")
    return None if raw in (None, "") else raw


def mark_item(item: dict, snapshot) -> dict:
    if not snapshot:
        return {"status": "empty", "right": False, "raw": None}
    step = item_step(item)
    results = check_cells(snapshot, item["expected_values"], [step])
    status = step_status(step_cell_results(step, results))
    return {"status": status, "right": status == "correct", "raw": _answer_raw(item, snapshot)}


def finalize(state: dict, items: list[dict], now: float, reason: str) -> tuple[list, list]:
    if state.get("results") is not None:
        return state["results"], []
    if state.get("entered_at") is not None:
        _leave(state, now, "submit" if reason == "button" else "timeout")
    by_id = {it["id"]: it for it in items}
    done = set(state.get("lessons_done_at_start") or [])
    rows = []
    for item_id in state["order"]:
        item, m = by_id[item_id], state["meta"][item_id]
        snap = state["snapshots"].get(item_id)
        mark = mark_item(item, snap)
        rows.append({
            "participant": state["participant"],
            "run_id": state["run_id"],
            "item": item_id,
            "item_order": m["order"],
            "lesson": m["lesson"],
            "condition": m["condition"],
            "lesson_done": m["lesson"] in done,
            "right": mark["right"],
            "attempted": item_id in state["attempted"] or mark["raw"] is not None,
            "status": mark["status"],
            "content": mark["raw"],
            "time_on_item_ms": state["time_ms"].get(item_id, 0),
            "snapshot_source": state["snapshot_source"].get(item_id, "none"),
            "source": m["source"],
        })
    state.update(phase="done", results=rows, submit_reason=reason, submitted_at=now,
                 pending=None, pending_since=None)
    events = [("test_submitted", {"reason": reason, "n_right": sum(r["right"] for r in rows),
                                  "n_attempted": sum(r["attempted"] for r in rows)})]
    events += [("test_item_result", dict(r)) for r in rows]
    return rows, events


def write_snapshots(state: dict, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {k: state.get(k) for k in ("run_id", "participant", "group", "lessons_done_at_start",
                                      "started_at", "submitted_at", "submit_reason",
                                      "snapshots", "snapshot_source", "results")}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


# --- page helpers ----------------------------------------------------------

def answer_highlight(item: dict) -> list[dict]:
    return [{"sheet": item["answer_sheet"], "ranges": list(item["answer_cells"]), "color": HIGHLIGHT_COLOR}]


def sheet_key(item: dict, run_id: str | None = None) -> str:
    return f"gm_sheet_ft_{run_id}_{item['id']}" if run_id else f"gm_sheet_ft_{item['id']}"
