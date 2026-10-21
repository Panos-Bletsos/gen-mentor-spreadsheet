"""Review script: the tutor's walk through the whole exercise, played on the student's sheet."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ReviewAction(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    type: Literal["select", "type_formula", "commit", "fill", "set_value", "box", "circle",
                  "arrow", "tick", "caption", "pause", "clear_marks"]
    range: str | None = None
    cell: str | None = None
    text: str | None = None
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    color: Literal["amber", "blue", "green", "red"] | None = None
    label: str | None = None
    value: str | float | None = None
    ms: int | None = None


class ReviewSlide(BaseModel):
    step: int | None
    kind: Literal["good", "mistake", "concept", "answer", "tip"]
    actions: list[ReviewAction]


class ReviewScript(BaseModel):
    slides: list[ReviewSlide]
