"""Tests for findings/conversations.py: what a message is, what closes a conversation, and the
variant in which a cell edit or a hint closes it too. The events are made up."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "findings"))
# The findings scripts read the repo root and the ids from sys.argv when imported.
_argv = sys.argv
sys.argv = ["conversations.py", str(HERE.parents[1]), "p1"]
try:
    import conversations as conv  # noqa: E402
finally:
    sys.argv = _argv


def ev(t_ms, type_, **kw):
    return {"type": type_, "t_ms": t_ms, "lesson": kw.pop("lesson", "L1"), **kw}


def msg(t_ms, lesson="L1", role="user", where="exercise"):
    return ev(t_ms, "chat_message", lesson=lesson, role=role, where=where)


def check(t_ms, trigger="button", status="wrong_value", step=0):
    return ev(t_ms, "step_checked", step=step, status=status, trigger=trigger)


# ---------------------------------------------------------------- what is a message

def test_only_student_messages_in_an_exercise_count():
    events = [msg(0), msg(1000, role="assistant"), msg(2000, where="lesson"), msg(3000)]
    assert conv.conversations(events) == [2]


def test_no_messages_no_conversations():
    assert conv.conversations([check(0), ev(100, "lesson_done")]) == []
    assert conv.summary([]) == (0, 0, "-", "-", 0)


# ---------------------------------------------------------------- what closes a conversation

def test_button_check_closes():
    events = [msg(0), msg(10000), check(30000), msg(40000)]
    assert conv.conversations(events) == [2, 1]


def test_review_check_closes():
    events = [msg(0), check(30000, trigger="review"), msg(40000)]
    assert conv.conversations(events) == [1, 1]


def test_step_solved_of_a_button_check_closes():
    # A check that only solves a step logs step_checked then step_solved; either closes.
    events = [msg(0), check(30000, status="correct"), ev(30002, "step_solved", step=0), msg(40000)]
    assert conv.conversations(events) == [1, 1]


def test_auto_check_hint_and_cell_edit_do_not_close():
    events = [msg(0), check(700, trigger="auto"), ev(5000, "cell_edit"),
              ev(9000, "hint_requested", step=0), msg(20000)]
    assert conv.conversations(events) == [2]


def test_step_solved_of_an_auto_check_does_not_close():
    events = [msg(0), check(700, trigger="auto", status="correct"), ev(702, "step_solved", step=0),
              msg(20000)]
    assert conv.conversations(events) == [2]


def test_leaving_events_close():
    for t in ("review_requested", "lesson_done", "new_exercise_requested"):
        events = [msg(0), ev(5000, t), msg(9000)]
        assert conv.conversations(events) == [1, 1], t


def test_message_of_another_lesson_closes():
    events = [msg(0), msg(1000), msg(90000, lesson="L2")]
    assert conv.conversations(events) == [2, 1]


def test_end_of_log_closes():
    assert conv.conversations([msg(0), msg(1000), msg(2000)]) == [3]


# ---------------------------------------------------------------- variant and summary

def test_variant_cell_edit_and_hint_close():
    events = [msg(0), ev(5000, "cell_edit"), msg(8000), ev(9000, "hint_requested", step=0), msg(20000)]
    assert conv.conversations(events) == [3]
    assert conv.conversations(events, variant=True) == [1, 1, 1]


def test_summary():
    assert conv.summary([1, 3, 1, 2]) == (4, 7, "1.5", 3, 2)
