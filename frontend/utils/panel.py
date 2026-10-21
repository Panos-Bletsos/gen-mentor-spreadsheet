"""Pure helpers for the Exercise panel (one step at a time). No Streamlit import.

The panel shows one step in a card. `shown` is the index of that step; `first_open` is the
first step not yet solved (the "current step" the hints and the event log use).
"""

from __future__ import annotations

from utils.step_check import current_step, step_cell_results, step_status


def first_open(steps, solved, cell_results) -> int:
    return current_step(steps or [], cell_results or {}, solved or [])


def shown_after_check(shown, steps, solved, cell_results, trigger) -> int:
    """The step to show after a check. A press of Check my work moves off a step that is now
    solved, to the first open step. Automatic checks never move the card."""
    n = len(steps or [])
    valid = shown is not None and 0 <= shown < n
    if valid and not (trigger == "button" and shown in (solved or [])):
        return shown
    f = first_open(steps, solved, cell_results)
    if f < n:
        return f
    return shown if valid else max(n - 1, 0)  # all done: stay put (or show the last step)


def step_result(step, cell_results, solved_i) -> str | None:
    """Result line of the step card: "Done", "Not right yet", or None (nothing typed yet)."""
    if solved_i:
        return "Done"
    status = step_status(step_cell_results(step, cell_results or {}))
    if status == "correct":
        return "Done"
    if status == "empty":
        return None
    return "Not right yet"


def hint_row(shown, first_open_i, hinted, n):
    """("hint", i) | ("used", i) | ("goto", first_open_i) | ("none", None).

    Hints are only for the first open step (D-09)."""
    if first_open_i is None or first_open_i >= n:
        return ("none", None)
    if shown != first_open_i:
        return ("goto", first_open_i)
    if first_open_i in (hinted or []):
        return ("used", first_open_i)
    return ("hint", first_open_i)


def pill_state(i, shown, solved) -> str:
    if i in (solved or []):
        return "done"
    if i == shown:
        return "cur"
    return "todo"
