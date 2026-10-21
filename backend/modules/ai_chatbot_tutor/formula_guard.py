"""Post-check for tutor chat replies: never let the current step's formula through (D-08).

Pure, no LLM. Cell references lose only their row number, so the same formula on another
row still matches, while another column, another number literal or just the function name
does not.
"""

from __future__ import annotations

import re

BLOCKED_MSG = (
    "I can't give the formula for this step in chat. "
    "Try the 'Get a hint' button, or 'Show answer' to see the tutor solve every step."
)

_REF = re.compile(r"([A-Z]{1,3})\d+")


def _norm(s: str) -> str:
    s = re.sub(r"[\s$]", "", str(s or "").upper())
    if s.startswith("="):
        s = s[1:]
    return _REF.sub(r"\1#", s)


def leaks_formula(text: str, formula: str | None) -> bool:
    f = _norm(formula or "")
    return len(f) >= 4 and f in _norm(text)


def guard_reply(text: str, formula: str | None) -> str:
    return BLOCKED_MSG if leaks_formula(text, formula) else text
