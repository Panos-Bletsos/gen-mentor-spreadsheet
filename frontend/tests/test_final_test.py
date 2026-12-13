import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils import final_test as ft  # noqa: E402


def _item(id_, lesson, order, formula, value, sheet="Data"):
    return {
        "id": id_, "lesson": lesson, "order": order, "source": f"book p.{order}",
        "title": f"T{order}", "story": "s", "task": "In D2 ...",
        "answer_sheet": sheet, "answer_cells": ["D2"],
        "exercise_plan": {"steps": [{"sheet": sheet, "target": "D2", "formula": formula, "cells": ["D2"]}]},
        "spreadsheet_data": {"sheets": [{"name": sheet, "cells": {"A1": "h"}}]},
        "expected_values": {sheet: {"D2": value}},
        "probes": [{"input": "=42", "want": "no_formula"}],
    }


ITEMS = [
    _item("i_l2", "L2", 1, "=COUNTA(B2:B31)", 30),
    _item("i_l5", "L5", 2, '=IF(B17>=50,"Pass","Fail")', "Pass"),
    _item("i_l8", "L8", 3, "=VLOOKUP(G2,A2:C31,3,FALSE)", 7.5),
    _item("i_l9", "L9", 4, '=COUNTIFS(B2:B31,"x",C2:C31,"y")', 4),
]


def snap(sheet="Data", cell=None):
    """workbook.save()-shaped snapshot with D2 (row 1, col 3) set to `cell`."""
    data = {"0": {"0": {"v": "h"}}}
    if cell is not None:
        data["1"] = {"3": cell}
    return {"sheets": {"s1": {"name": sheet, "cellData": data}}}


def started(participant=1, done=("L2", "L8"), now=1000.0):
    s = ft.create(participant, list(done), ITEMS, now=now)
    ft.begin(s, now=now)
    return s


# --- load + validate -------------------------------------------------------

def test_load_items_sorts_by_order(tmp_path):
    p = tmp_path / "ft.json"
    p.write_text(json.dumps({"items": list(reversed(ITEMS))}))
    assert [i["id"] for i in ft.load_items(p)] == ["i_l2", "i_l5", "i_l8", "i_l9"]
    p.write_text(json.dumps(list(reversed(ITEMS))))  # a bare list is fine too
    assert [i["order"] for i in ft.load_items(p)] == [1, 2, 3, 4]


@pytest.mark.parametrize("break_it", [
    lambda i: i.pop("source"),
    lambda i: i.update(answer_cells=["D2", "D3"]),
    lambda i: i.update(answer_cells=[]),
    lambda i: i["exercise_plan"]["steps"].append(dict(i["exercise_plan"]["steps"][0])),
    lambda i: i["exercise_plan"]["steps"][0].pop("formula"),
    lambda i: i["exercise_plan"]["steps"][0].update(cells=["E2"]),
    lambda i: i["exercise_plan"]["steps"][0].update(sheet="Other"),
    lambda i: i.update(expected_values={"Data": {}}),
    lambda i: i.update(spreadsheet_data={"sheets": []}),
    lambda i: i.update(lesson="two"),
    lambda i: i.update(probes=None),
])
def test_validate_rejects_bad_items(break_it):
    items = copy.deepcopy(ITEMS)
    break_it(items[1])
    with pytest.raises(ValueError):
        ft.validate_items(items)


def test_validate_rejects_duplicate_ids():
    items = copy.deepcopy(ITEMS)
    items[1]["id"] = "i_l2"
    with pytest.raises(ValueError):
        ft.validate_items(items)


def test_real_asset_loads():
    if not ft.FINAL_TEST_PATH.exists():
        pytest.skip("final_test.json not built yet")
    items = ft.load_items()
    assert items and [i["order"] for i in items] == sorted(i["order"] for i in items)
    for it in items:
        assert ft.mark_item(it, None)["status"] == "empty"


def test_validate_ok():
    ft.validate_items(copy.deepcopy(ITEMS))


# --- state machine + lock --------------------------------------------------

def test_create_is_locked_in_rules_phase():
    assert not ft.is_locked(None) and not ft.is_locked({})
    s = ft.create(3, ["L2"], ITEMS, now=5.0)
    assert s["phase"] == "rules" and s["run_id"] and s["lessons_done_at_start"] == ["L2"]
    assert ft.is_locked(s)
    assert json.loads(json.dumps(s)) == s  # persists to data_store.json


def test_begin_sets_deadline_and_enters_first_item(monkeypatch):
    monkeypatch.delenv("FINAL_TEST_DURATION_S", raising=False)
    s = ft.create(1, [], ITEMS, now=0.0)
    ev = ft.begin(s, now=100.0)
    assert s["phase"] == "running" and s["started_at"] == 100.0 and s["deadline"] == 1900.0
    assert ft.current_item_id(s) == "i_l2"
    assert ("test_started", {"run_id": s["run_id"], "deadline": 1900.0}) in ev
    viewed = [f for t, f in ev if t == "test_item_viewed"]
    assert viewed == [{"item": "i_l2", "action": "enter", "how": "begin", "lesson": "L2", "condition": "Text"}]
    assert ft.begin(s, now=500.0) == [] and s["deadline"] == 1900.0  # a rerun/reload never restarts it
    assert ft.is_locked(s)


def test_duration_env(monkeypatch):
    monkeypatch.setenv("FINAL_TEST_DURATION_S", "90")
    assert ft.duration_s() == 90
    monkeypatch.setenv("FINAL_TEST_DURATION_S", "junk")
    assert ft.duration_s() == 1800


def test_timer_math(monkeypatch):
    monkeypatch.delenv("FINAL_TEST_DURATION_S", raising=False)
    s = started(now=0.0)
    assert ft.time_left(s, 0.0) == 1800 and not ft.expired(s, 1799.9)
    assert not ft.warning_due(s, 1499.0)
    assert ft.warning_due(s, 1500.0)
    assert ft.show_warning(s) == [("test_warning_shown", {})]
    assert not ft.warning_due(s, 1600.0) and ft.show_warning(s) == []
    assert ft.expired(s, 1800.0) and ft.time_left(s, 2000.0) == 0
    assert ft.format_clock(65.2) == "01:06"


# --- navigation + snapshots ------------------------------------------------

def test_navigation_waits_for_snapshot_of_current_item():
    s = started(now=0.0)
    n0 = s["nonce"]
    ft.request_nav(s, "next", now=10.0)
    assert s["pending"] == "next" and s["nonce"] == n0 + 1
    assert ft.current_item_id(s) == "i_l2"  # nothing moves before the capture
    wrong = {"item": "i_l5", "snapshot": snap(cell={"v": 1})}
    assert not ft.pending_ready(s, wrong)
    assert not ft.accept_snapshot(s, "i_l5", wrong["snapshot"])
    assert "i_l5" not in s["snapshots"]
    good = {"item": "i_l2", "snapshot": snap(cell={"f": "=COUNTA(B2:B31)", "v": 30})}
    assert ft.pending_ready(s, good)
    assert ft.accept_snapshot(s, "i_l2", good["snapshot"])
    ev = ft.apply_pending(s, ITEMS, now=12.0)
    assert ft.current_item_id(s) == "i_l5" and s["pending"] is None
    assert [(f["item"], f["action"], f["how"]) for t, f in ev if t == "test_item_viewed"] == \
        [("i_l2", "leave", "next"), ("i_l5", "enter", "next")]
    assert s["snapshot_source"]["i_l2"] == "live"


def test_pending_ready_false_without_pending_or_snapshot():
    s = started()
    assert not ft.pending_ready(s, {"item": "i_l2", "snapshot": snap()})
    ft.request_nav(s, "next", now=1.0)
    assert not ft.pending_ready(s, {"item": "i_l2", "snapshot": None})
    assert not ft.pending_ready(s, None)


def test_prev_next_bounds_and_wrapped_snapshot():
    s = started(now=0.0)
    ft.request_nav(s, "prev", now=1.0)
    ft.apply_pending(s, ITEMS, now=1.0)
    assert ft.current_item_id(s) == "i_l2"
    for _ in range(5):
        ft.request_nav(s, "next", now=2.0)
        ft.apply_pending(s, ITEMS, now=2.0)
    assert ft.current_item_id(s) == "i_l9"
    ft.request_nav(s, "prev", now=3.0)
    ft.apply_pending(s, ITEMS, now=3.0)
    assert ft.current_item_id(s) == "i_l8"
    # exercise.py style {"raw_snapshot": ...} is unwrapped
    assert ft.accept_snapshot(s, "i_l8", {"raw_snapshot": snap(cell={"v": 3})})
    assert s["snapshots"]["i_l8"]["sheets"]


def test_submit_beats_nav_and_timeout_keeps_submit():
    s = started()
    ft.request_nav(s, "submit", now=1.0)
    ft.request_nav(s, "next", now=1.5)
    assert s["pending"] == "submit"
    ft.request_nav(s, "timeout", now=2.0)
    assert s["pending"] == "submit"
    s2 = started()
    ft.request_nav(s2, "next", now=1.0)
    ft.request_nav(s2, "timeout", now=2.0)
    assert s2["pending"] == "timeout"


def test_fallback_uses_stored_snapshot_and_marks_stale():
    s = started(now=0.0)
    ft.accept_snapshot(s, "i_l2", snap(cell={"f": "=COUNTA(B2:B31)", "v": 30}))  # entry capture
    ft.request_nav(s, "next", now=10.0)
    assert not ft.pending_stale(s, 15.9)
    assert ft.pending_stale(s, 16.0)
    ft.fallback(s, ITEMS, now=16.0)
    assert ft.current_item_id(s) == "i_l5"
    assert s["snapshot_source"]["i_l2"] == "stale"
    ft.request_nav(s, "next", now=20.0)
    ft.fallback(s, ITEMS, now=26.0)
    assert s["snapshot_source"]["i_l5"] == "none"


def test_time_per_item_ms():
    s = started(now=0.0)
    ft.request_nav(s, "next", now=10.0)
    ft.apply_pending(s, ITEMS, now=10.5)
    ft.request_nav(s, "prev", now=20.0)
    ft.apply_pending(s, ITEMS, now=20.25)
    assert s["time_ms"]["i_l2"] == 10500 and s["time_ms"]["i_l5"] == 9750
    ft.request_nav(s, "submit", now=30.0)
    ft.apply_pending(s, ITEMS, now=30.0)
    assert s["time_ms"]["i_l2"] == 10500 + 9750


# --- edits -----------------------------------------------------------------

def test_drain_edits_splits_test_and_lesson_edits():
    s = started()
    edits = [
        {"cell": "D2", "sheet": "Data", "t_ms": 1, "f": "=1", "exercise": "i_l5"},
        {"cell": "B4", "sheet": "Data", "t_ms": 2, "v": 3, "exercise": "i_l9"},
        {"cell": "C3", "sheet": "Sales", "t_ms": 3, "v": 3, "lesson": "L4", "exercise": "ex123"},
    ]
    events, other = ft.drain_edits(s, edits, drain="d1")
    assert events == [("test_cell_edit", {"item": "i_l5", "cell": "D2", "lesson": "L5", "condition": "Doing"}),
                      ("test_cell_edit", {"item": "i_l9", "cell": "B4", "lesson": "L9", "condition": "Doing"})]
    assert other == [edits[2]]
    assert s["attempted"] == ["i_l5"]  # only the answer cell counts
    assert ft.drain_edits(s, edits, drain="d1") == ([], [])  # same drain id: written once


# --- marking ---------------------------------------------------------------

@pytest.mark.parametrize("cell,status", [
    ({"v": 30}, "no_formula"),
    ({"f": "=42", "v": 42}, "no_formula"),
    ({"f": "=30", "v": 30}, "no_formula"),
    (None, "empty"),
    ({"f": "=COUNTA(B2:B31)", "v": 30}, "correct"),
    ({"f": "=COUNTA(B2:B30)", "v": 29}, "wrong_value"),
    ({"f": "=COUNT(B2:B31)", "v": 30}, "wrong_function"),
])
def test_mark_item(cell, status):
    m = ft.mark_item(ITEMS[0], snap(cell=cell))
    assert m["status"] == status and m["right"] == (status == "correct")
    assert m["raw"] == (None if cell is None else (cell.get("f") or cell.get("v")))


def test_mark_item_without_snapshot():
    assert ft.mark_item(ITEMS[0], None) == {"status": "empty", "right": False, "raw": None}


# --- finalize --------------------------------------------------------------

def _finish(participant):
    s = started(participant=participant, done=("L2", "L8"), now=0.0)
    ft.accept_snapshot(s, "i_l2", snap(cell={"f": "=COUNTA(B2:B31)", "v": 30}))
    ft.request_nav(s, "next", now=60.0)
    ft.apply_pending(s, ITEMS, now=60.0)
    ft.drain_edits(s, [{"cell": "D2", "sheet": "Data", "t_ms": 1, "v": "", "exercise": "i_l5"}])
    ft.request_nav(s, "submit", now=90.0)
    ft.accept_snapshot(s, "i_l5", snap(cell=None))
    ev = ft.apply_pending(s, ITEMS, now=90.0)
    return s, ev


def test_finalize_rows_and_events():
    s, ev = _finish(participant=1)
    assert s["phase"] == "done" and s["submit_reason"] == "button" and ft.is_locked(s)
    rows = s["results"]
    assert [r["item"] for r in rows] == ["i_l2", "i_l5", "i_l8", "i_l9"]
    r0, r1, r2 = rows[0], rows[1], rows[2]
    assert r0 == {
        "participant": 1, "run_id": s["run_id"], "item": "i_l2", "item_order": 1, "lesson": "L2",
        "condition": "Text", "lesson_done": True, "right": True, "attempted": True, "status": "correct",
        "content": "=COUNTA(B2:B31)", "time_on_item_ms": 60000, "snapshot_source": "live", "source": "book p.1",
    }
    assert r1["attempted"] and not r1["right"] and r1["status"] == "empty" and r1["condition"] == "Doing"
    assert not r1["lesson_done"]
    assert r2["snapshot_source"] == "none" and not r2["attempted"] and r2["lesson_done"]
    submitted = [f for t, f in ev if t == "test_submitted"]
    assert submitted == [{"reason": "button", "n_right": 1, "n_attempted": 2}]
    assert [f["item"] for t, f in ev if t == "test_item_result"] == ["i_l2", "i_l5", "i_l8", "i_l9"]


def test_condition_follows_group():
    s, _ = _finish(participant=2)
    assert [r["condition"] for r in s["results"]] == ["Doing", "Text", "Doing", "Text"]


def test_finalize_is_idempotent():
    s, _ = _finish(participant=1)
    first = copy.deepcopy(s["results"])
    rows, ev = ft.finalize(s, ITEMS, now=500.0, reason="timeout")
    assert rows == first and ev == [] and s["submit_reason"] == "button"
    assert ft.apply_pending(s, ITEMS, now=600.0) == []


def test_timeout_finalizes_with_reason():
    s = started(now=0.0)
    ft.request_nav(s, "timeout", now=1800.0)
    ft.accept_snapshot(s, "i_l2", snap(cell={"v": 30}))
    ev = ft.apply_pending(s, ITEMS, now=1801.0)
    assert s["submit_reason"] == "timeout"
    assert s["results"][0]["status"] == "no_formula" and s["results"][0]["attempted"]
    assert any(t == "test_submitted" and f["reason"] == "timeout" for t, f in ev)


def test_write_snapshots(tmp_path):
    s, _ = _finish(participant=1)
    p = tmp_path / "sub" / "final_test_snapshot.json"
    ft.write_snapshots(s, p)
    data = json.loads(p.read_text())
    assert data["run_id"] == s["run_id"] and set(data["snapshots"]) == {"i_l2", "i_l5"}
    assert data["results"] == s["results"]
    assert [x.name for x in p.parent.iterdir()] == ["final_test_snapshot.json"]  # no temp file left


# --- page helpers ----------------------------------------------------------

def test_answer_highlight_and_sheet_key():
    hl = ft.answer_highlight(ITEMS[2])
    assert hl == [{"sheet": "Data", "ranges": ["D2"], "color": ft.HIGHLIGHT_COLOR}]
    assert ft.sheet_key(ITEMS[0]) != ft.sheet_key(ITEMS[1])
    assert ft.sheet_key(ITEMS[0], "r1") != ft.sheet_key(ITEMS[0], "r2")
    assert ft.sheet_key(ITEMS[0]).startswith("gm_sheet_ft_")
