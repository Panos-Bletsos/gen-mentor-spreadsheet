"""One structured LLM call that writes the review script for a finished exercise.

The script is returned as is; the frontend validates it and falls back to a plain script.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from base import BaseStructuredAgent
from modules.exercise_reviewer.prompts.exercise_reviewer import (
    exercise_reviewer_system_prompt,
    exercise_reviewer_task_prompt,
)
from modules.exercise_reviewer.schemas import ReviewScript
from utils.tracing import TraceSession


class ExerciseReviewer(BaseStructuredAgent):
    output_schema = ReviewScript

    def __init__(self, model: Any):
        super().__init__(model=model, system_prompt=exercise_reviewer_system_prompt)


def make_review_script_with_llm(llm: Any, exercise_plan: dict, attempt: list[dict], sheet_preview: dict,
                                trace_session: Optional[TraceSession] = None) -> dict:
    agent = ExerciseReviewer(llm)
    inputs = {
        "exercise_plan": json.dumps(exercise_plan, ensure_ascii=False, default=str),
        "attempt": json.dumps(attempt, ensure_ascii=False, default=str),
        "sheet_preview": json.dumps(sheet_preview, ensure_ascii=False, default=str),
    }
    if trace_session is None:
        script = agent.invoke(inputs, task_prompt=exercise_reviewer_task_prompt)
    else:
        with trace_session.span("ExerciseReviewer", "review_script") as rec:
            messages = agent._build_messages(inputs, task_prompt=exercise_reviewer_task_prompt)
            rec.set_input(messages)
            raw = agent._model.with_structured_output(ReviewScript, include_raw=True).invoke(messages)
            rec.set_response(raw["raw"])
            script = raw["parsed"]
            if script is None:
                raise ValueError(f"review script did not parse: {raw.get('parsing_error')}")
            rec.set_parsed(script)
    return script.model_dump(by_alias=True, exclude_none=True)
