"""Tests for findings/general_metrics.py: steps with a tutor reply while open, by what followed
the first reply. The script runs on import, so it is run on a small made-up log."""
import json
import re
import runpy
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "findings" / "general_metrics.py"


def ev(t_ms, type_, **kw):
    return {"type": type_, "t_ms": t_ms, "ts": "2000-01-01T00:00:00.000Z", "lesson": "L1", **kw}


def msg(t_ms, step, role="user"):
    return ev(t_ms, "chat_message", where="exercise", role=role, step=step, text="what do I type here")


def ready(n):
    return ev(0, "exercise_ready", steps=[{"index": i, "formula": "=SUM(A1:A3)", "goal": "Add the cells",
                                           "cells": [f"B{i + 1}"]} for i in range(n)])


def solved(t_ms, step):
    return ev(t_ms, "step_solved", step=step)


LOGS = {
    "p1": [
        ready(6),
        msg(1000, 0), msg(2000, 0, "assistant"), solved(30000, 0),             # solved, no more help, 28 s
        msg(40000, 1), msg(41000, 1, "assistant"),
        ev(50000, "hint_requested", step=1), solved(60000, 1),                 # a hint before the solve
        msg(70000, 2), msg(71000, 2, "assistant"), msg(80000, 2),
        msg(81000, 2, "assistant"), solved(91000, 2),                          # asked again after the first reply
        msg(92000, 3), msg(93000, 3, "assistant"), solved(103000, 3),          # solved, no more help, 10 s
        msg(200000, 4), msg(201000, 4, "assistant"),                           # never solved
        solved(210000, 5),                                                     # no reply: not counted
        msg(220000, 5), msg(221000, 5, "assistant"),                           # reply after the solve: not counted
    ],
    "p2": [
        ready(1),
        msg(1000, 0), msg(2000, 0, "assistant"), msg(3000, 0), solved(9000, 0),  # asked again, no reply came
    ],
}


@pytest.fixture()
def run(tmp_path, monkeypatch, capsys):
    for pid, events in LOGS.items():
        d = tmp_path / "tester-logs" / pid / "frontend"
        d.mkdir(parents=True)
        (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    monkeypatch.setattr(sys, "argv", ["general_metrics.py", str(tmp_path), ",".join(LOGS)])
    names = runpy.run_path(str(SCRIPT))
    return names, capsys.readouterr().out


def c4(out):
    return out[out.index("C4 "):out.index("D1 ")]


def test_group_of_one_step(run):
    f, groups = run[0]["after_first_reply"], run[0]["REPLY_STEP_GROUPS"]
    assert f(1000, None, [500, 2000]) == groups[2] == "not solved"
    assert f(1000, 9000, []) == groups[0] == "solved, no more help"
    assert f(1000, 9000, [500]) == groups[0]            # help before the reply
    assert f(1000, 9000, [9500]) == groups[0]           # help after the solve
    assert f(1000, 9000, [5000]) == groups[1] == "solved after more help"


def test_steps_with_a_reply_are_split_three_ways(run):
    text = c4(run[1])
    assert "steps: 6 (they hold the 7 replies on an open step)" in text
    assert re.search(r"solved with no more help asked .*: 2 of 6 ", text)
    assert re.search(r"solved after asking for help again .*: 3 of 6 ", text)
    assert "not solved: 1 of 6 " in text
    assert "median 19 (n=2)" in text


def test_rows_per_participant_add_up(run):
    rows = {m.group(1): [int(x) for x in m.group(2).split(" | ")]
            for m in re.finditer(r"^  (p\d+|all): ([\d |]+)$", c4(run[1]), re.M)}
    assert rows == {"p1": [5, 2, 2, 1], "p2": [1, 0, 1, 0], "all": [6, 2, 3, 1]}
    for steps, *groups in rows.values():
        assert sum(groups) == steps
    assert [sum(col) for col in zip(rows["p1"], rows["p2"])] == rows["all"]


def test_three_minute_count_is_still_printed(run):
    assert "step solved within 180 s of the reply: 6 of 7 (86%)" in run[1]         # one step stays open
