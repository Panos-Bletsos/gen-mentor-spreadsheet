"""Tests for findings/after_failed_check.py: which failed checks count, events of the same check,
and the label of the next move. The events are made up."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "findings"))
# The findings scripts read the repo root and the ids from sys.argv when imported.
_argv = sys.argv
sys.argv = ["after_failed_check.py", str(HERE.parents[1]), "p1"]
try:
    import after_failed_check as afc  # noqa: E402
finally:
    sys.argv = _argv


def ev(t_ms, type_, **kw):
    return {"type": type_, "t_ms": t_ms, **kw}


def failed(t_ms, step=0, trigger="button", status="wrong_value"):
    return ev(t_ms, "step_checked", step=step, status=status, trigger=trigger)


def ok(t_ms, step=0, trigger="button"):
    return ev(t_ms, "step_checked", step=step, status="correct", trigger=trigger)


def solved(t_ms, step=0):
    return ev(t_ms, "step_solved", step=step)


def chat(t_ms):
    return ev(t_ms, "chat_message", role="user")


def moves(events):
    return dict(afc.count_events(events)[0])


# ---------------------------------------------------------------- which failed checks count

def test_app_started_failed_check_is_not_followed():
    # The student sends a chat message, the app checks the sheet 0.7 s later and finds it wrong.
    # That check is counted as a failed check of the app, not as one of the student's.
    events = [chat(0), failed(700, trigger="auto"), ev(5000, "chat_message", role="assistant"),
              ok(30000), solved(30002)]
    c, n_all, n_auto = afc.count_events(events)
    assert (n_all, n_auto) == (1, 1)
    assert sum(c.values()) == 0


def test_button_failed_check_is_followed():
    events = [failed(0), ev(20000, "hint_requested", step=0), ok(40000), solved(40002)]
    c, n_all, n_auto = afc.count_events(events)
    assert (n_all, n_auto) == (1, 0)
    assert dict(c) == {"hint": 1}


def test_empty_is_not_a_failed_check():
    events = [failed(0, status="empty"), chat(1000)]
    assert afc.count_events(events)[1] == 0


# ---------------------------------------------------------------- events of the same check

def test_solved_step_of_the_same_check_is_not_the_next_move():
    # One press: step 1 wrong, step 0 right. The app logs step_solved 2 ms later.
    # The student then sends a chat message: that is the move, not "again".
    events = [ok(0, step=0), failed(1, step=1), solved(3, step=0), ev(4, "step_viewed"),
              chat(15000)]
    assert moves(events) == {"chat": 1}


def test_second_failed_step_of_the_same_check():
    # One press finds two steps wrong: two failed checks, and neither is the other's next move.
    events = [failed(0, step=0), failed(2, step=1), ev(9000, "hint_requested", step=0)]
    assert moves(events) == {"hint": 2}


def test_cell_edit_inside_a_check_does_not_split_it():
    # Cell edits carry the browser's clock, so one can fall between events of one check.
    events = [failed(0, step=1), ev(1, "cell_edit"), solved(2, step=0), chat(8000)]
    assert moves(events) == {"chat": 1}


def test_later_check_is_checked_again():
    events = [failed(0), ev(10000, "cell_edit"), ok(25000), solved(25002)]
    assert moves(events) == {"again": 1}


def test_quick_second_press_with_an_event_between_is_a_new_check():
    events = [failed(0), ev(300, "step_viewed"), failed(600)]
    assert afc.count_events(events)[0]["again"] == 1


def test_same_check_needs_close_times():
    ids = afc.check_ids([failed(0), solved(5), failed(afc.SAME_CHECK_MS + 5)])
    assert ids[0][0] == ids[1][0] != ids[2][0]


def test_step_solved_takes_the_trigger_of_its_check():
    ids = afc.check_ids([ok(0, trigger="auto"), solved(2)])
    assert ids[1] == (ids[0][0], "auto")


# ---------------------------------------------------------------- next move

def test_app_started_check_before_a_hint_is_skipped():
    # Asking for a hint reruns the page, and the app checks the sheet just before the hint is logged.
    # That check solves another step; the move is still the hint.
    events = [failed(0, step=1), ok(23000, step=2, trigger="auto"), solved(23002, step=2),
              ev(23013, "hint_requested", step=1)]
    assert moves(events) == {"hint": 1}


def test_leaving_for_the_review():
    events = [failed(0), ev(5000, "review_requested"), ev(5001, "lesson_done")]
    assert moves(events) == {"left": 1}


def test_review_check_counts_as_left():
    events = [failed(0), failed(5000, trigger="review")]
    assert moves(events) == {"left": 1}


def test_assistant_message_is_not_a_move():
    events = [failed(0), ev(1000, "chat_message", role="assistant"), ok(9000)]
    assert moves(events) == {"again": 1}


def test_none_when_the_log_ends():
    events = [failed(0), ev(1000, "cell_edit")]
    assert moves(events) == {"none": 1}


# ---------------------------------------------------------------- cell edits before help

def test_cell_edit_before_chat_is_counted():
    events = [failed(0), ev(5000, "cell_edit"), chat(20000)]
    assert dict(afc.edits_before_help(events)) == {"chat": 1, "chat_edited": 1}


def test_help_with_no_cell_edit_before_it():
    events = [failed(0), ev(9000, "hint_requested", step=0), ev(15000, "cell_edit")]
    assert dict(afc.edits_before_help(events)) == {"hint": 1}


def test_cell_edit_before_a_hint_and_other_moves_left_out():
    # The first failed check is followed by a check again (not help); the second by an edit and a hint.
    events = [failed(0), ev(3000, "cell_edit"), failed(30000), ev(35000, "cell_edit"),
              ev(40000, "hint_requested", step=0), failed(60000, trigger="auto")]
    assert dict(afc.edits_before_help(events)) == {"hint": 1, "hint_edited": 1}


def test_next_move_at_gives_the_index_of_the_move():
    events = [failed(0), ev(10, "cell_edit"), chat(5000)]
    ids = afc.check_ids(events)
    assert afc.next_move_at(events, ids, 0) == ("chat", 2)
    assert afc.next_move_at([failed(0)], afc.check_ids([failed(0)]), 0) == ("none", None)


# ---------------------------------------------------------------- the three outcomes

def test_outcomes_add_up_to_the_failed_checks():
    # Four failed checks: a hint, a chat message, a check again, and leaving for the review.
    events = [failed(0), ev(5000, "hint_requested", step=0), failed(20000), chat(25000),
              failed(40000), failed(60000), ev(70000, "review_requested")]
    c = afc.count_events(events)[0]
    assert afc.outcomes(c) == (2, 1, 1, 0)
    assert sum(afc.outcomes(c)) == sum(c.values()) == 4


def test_outcomes_keep_none_apart():
    c = afc.count_events([failed(0)])[0]
    assert afc.outcomes(c) == (0, 0, 0, 1)
