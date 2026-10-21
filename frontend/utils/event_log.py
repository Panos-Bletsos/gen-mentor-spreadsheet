"""Append-only study event log (G-15..G-18): one JSON object per line in user_data/events.jsonl.

No Streamlit import at module level, so the pure helpers can be tested on their own.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

import config
from utils.curriculum import group_for

LOG_PATH = Path(__file__).resolve().parents[1] / "user_data" / "events.jsonl"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def build_event(event_type: str, state: Mapping, fields: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    lesson = state.get("current_lesson") or {}
    doing = lesson.get("condition") == "Doing"
    event = {
        "type": event_type,
        "ts": _iso(now),
        "t_ms": int(now.timestamp() * 1000),
        "participant_id": config.participant_id,
        "group": group_for(config.participant_id),
        "lesson": lesson.get("id"),
        "condition": lesson.get("condition"),
        # Exercise and step only mean something inside a Doing lesson.
        "exercise": state.get("exercise_id") if doing else None,
        "step": state.get("current_step_index") if doing else None,
    }
    if state.get("exercise_try") is not None:
        event["try"] = state["exercise_try"]  # which try of this lesson's exercise (1, 2, ...)
    event.update(fields)
    return event


def log_event(event_type: str, state: Mapping | None = None, path: Path | None = None, **fields) -> None:
    """Append one event line. Never raises."""
    try:
        if state is None:
            import streamlit as st
            state = st.session_state
        path = Path(path or LOG_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(build_event(event_type, state, fields), ensure_ascii=False, default=str) + "\n")
    except Exception as e:  # logging must never break the app
        print(f"event_log: could not write {event_type}: {e}")


def edits_to_events(raw_edits: list) -> list[dict]:
    """Cell edits from the Univer queue -> cell_edit event fields (client t_ms, lesson and exercise kept)."""
    out = []
    for e in raw_edits or []:
        if not isinstance(e, dict) or not e.get("cell") or e.get("t_ms") is None:
            continue
        content = e.get("f") or e.get("v")
        out.append({
            "t_ms": e["t_ms"],
            "ts": _iso(datetime.fromtimestamp(e["t_ms"] / 1000, timezone.utc)),
            "lesson": e.get("lesson"),
            "sheet": e.get("sheet"),
            "cell": e["cell"],
            "content": content,
            "is_formula": isinstance(content, str) and content.startswith("="),
        })
        if e.get("exercise"):
            out[-1]["exercise"] = e["exercise"]  # edit-time stamp beats the drain-time state
    return out


# review_paused / review_resumed: kept for logs from before the click-Next review (no Pause button now).
REVIEW_EVENT_TYPES = ("slide_viewed", "slide_replayed", "review_completed", "review_paused", "review_resumed",
                      "review_cell_error", "beat_shown", "next_clicked")


def review_events_to_log(raw: list) -> list[tuple[str, dict]]:
    """Review events from the Univer queue -> [(type, fields)] for log_event, client t_ms kept.

    Like edits_to_events: the event's own t_ms, ts, lesson and exercise (when present) beat the
    drain-time state; every other payload field (slide, step, kind, how, watch_ms, replay) is kept.
    """
    out = []
    for e in raw or []:
        if not isinstance(e, dict) or e.get("type") not in REVIEW_EVENT_TYPES or e.get("t_ms") is None:
            continue
        fields = {k: v for k, v in e.items() if k != "type" and not (k == "exercise" and not v)}
        fields["ts"] = _iso(datetime.fromtimestamp(e["t_ms"] / 1000, timezone.utc))
        out.append((e["type"], fields))
    return out


def step_map(result: Mapping | None) -> list[dict]:
    """exercise_ready payload: [{index, sheet, cells, goal, formula, expected, hint, explanation}].

    A "" sheet = first sheet (as step_check). `formula` is the raw template ({row} kept);
    `expected` maps each step cell to its expected value (None if the generator gave none).
    """
    result = result or {}
    plan = result.get("exercise_plan") or {}
    sheets = (result.get("spreadsheet_data") or {}).get("sheets") or []
    values = result.get("expected_values") or {}
    first = next(iter(values), "") or (sheets[0].get("name", "") if sheets else "")
    out = []
    for i, s in enumerate(plan.get("steps") or []):
        sheet = s.get("sheet") or first
        cells = list(s.get("cells") or [])
        ev = values.get(sheet) or {}
        out.append({"index": i, "sheet": sheet, "cells": cells, "goal": s.get("goal", ""),
                    "formula": s.get("formula", ""), "expected": {c: ev.get(c) for c in cells},
                    "hint": s.get("hint", ""), "explanation": s.get("explanation", "")})
    return out


def collect_quiz_answers(quiz_data: dict, state: Mapping) -> list[dict]:
    """Read render_questions' widget values; same correctness rules as render_questions."""
    out = []

    def add(q_type, q, answer, correct):
        out.append({"q_index": len(out), "q_type": q_type, "question": q.get("question"),
                    "answer": answer, "correct": bool(answer is not None and correct)})

    for i, q in enumerate(quiz_data.get("single_choice_questions", [])):
        a = state.get(f"single_{i}")
        add("single", q, a, a is not None and a == q["options"][q["correct_option"]])
    for i, q in enumerate(quiz_data.get("multiple_choice_questions", [])):
        chosen = [o for j, o in enumerate(q["options"]) if state.get(f"multi_{i}_option_{j}")]
        right = {q["options"][k] for k in q["correct_options"]}
        add("multi", q, chosen or None, set(chosen) == right)
    for i, q in enumerate(quiz_data.get("true_false_questions", [])):
        a = state.get(f"tf_{i}")
        add("true_false", q, a, a == ("True" if q["correct_answer"] else "False"))
    for i, q in enumerate(quiz_data.get("short_answer_questions", [])):
        a = state.get(f"short_{i}") or None
        add("short", q, a, a is not None and a.strip().lower() == q["expected_answer"].strip().lower())
    return out
