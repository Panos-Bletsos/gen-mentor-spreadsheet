"""Tests for findings/student_progress.py: steps by outcome and help, and failed checks by status.
The step rows are made up."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "findings"))
# The findings scripts read the repo root and the ids from sys.argv when imported.
_argv = sys.argv
sys.argv = ["student_progress.py", str(HERE.parents[1]), "p1"]
try:
    import student_progress as sp  # noqa: E402
finally:
    sys.argv = _argv


def check(status, trigger="button"):
    return {"type": "step_checked", "status": status, "trigger": trigger}


def step(pid="p1", solved=True, help_at=None, failed_before_help=0, checks=()):
    return {"pid": pid, "solved": solved, "first_help": ("hint", help_at) if help_at is not None else None,
            "failed_before_help": failed_before_help, "checks": list(checks)}


STEPS = [
    step(checks=[check("correct")]),                                                   # solved, no help
    step(checks=[check("wrong_value"), check("correct")]),                             # solved, no help
    step(help_at=5000, checks=[check("empty"), check("correct")]),                     # help, no failed check
    step(help_at=9000, failed_before_help=1,
         checks=[check("wrong_value"), check("wrong_range", "auto"), check("correct")]),
    step(solved=False, help_at=7000, failed_before_help=2,
         checks=[check("wrong_function"), check("partly")]),                           # open, help after fails
    step(solved=False),                                                                # never started
    step(pid="p2", help_at=100, checks=[check("no_formula", "auto"), check("correct")]),
    step(pid="p2", solved=False, checks=[check("wrong_value")]),
]


def test_outcomes_add_up_to_the_steps():
    h = sp.help_split(STEPS)
    assert (h["steps"], h["solved, no help"], h["solved after help"], h["not solved"]) == (8, 2, 3, 3)
    assert h["solved, no help"] + h["solved after help"] + h["not solved"] == h["steps"]


def test_help_before_or_after_a_failed_check():
    h = sp.help_split(STEPS)
    assert (h["with help"], h["help before a failed check"], h["help after a failed check"]) == (4, 2, 2)
    assert h["help before a failed check"] + h["help after a failed check"] == h["with help"]


def test_help_split_of_no_steps():
    assert set(sp.help_split([]).values()) == {0}


def test_failed_checks_by_status():
    n, cnt = sp.failed_by_status(STEPS)
    assert n == 7 == sum(cnt.values())
    assert dict(cnt) == {"wrong_value": 3, "wrong_range": 1, "wrong_function": 1, "partly": 1, "no_formula": 1}


def test_failed_checks_started_with_the_button():
    n, cnt = sp.failed_by_status(STEPS, "button")
    assert n == 5 == sum(cnt.values())
    assert dict(cnt) == {"wrong_value": 3, "wrong_function": 1, "partly": 1}
    assert sp.failed_by_status(STEPS, "auto")[0] == 2


def rows(lines, title):
    """{who: [numbers]} of the table under the given heading."""
    i = next(k for k, line in enumerate(lines) if line.startswith(title))
    out = {}
    for line in lines[i + 3:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        out[cells[0]] = [int(c) for c in cells[1:]]
    return out


def test_tables_per_participant_add_up(monkeypatch):
    monkeypatch.setattr(sp, "PIDS", ["p1", "p2"])
    lines = sp.part4(STEPS)
    for title in ("### Steps by outcome", "### Steps with help", "### Failed checks by status, any trigger",
                  "### Failed checks by status, checks started"):
        t = rows(lines, title)
        assert list(t) == ["p1", "p2", "all"]
        for total, *parts in t.values():
            assert sum(parts) == total
        assert [a + b for a, b in zip(t["p1"], t["p2"])] == t["all"]
    assert rows(lines, "### Steps by outcome")["p2"] == [2, 0, 1, 1]
    assert rows(lines, "### Failed checks by status, checks started")["all"] == [5, 1, 3, 0, 0, 1]
