"""Pure helpers for the tutor's review on the sheet (no Streamlit import).

build_attempt: the student's locked attempt, per step, with the step check's status.
validate_script: checks an LLM review script against the attempt (spec section 4).
fallback_script: the plain review built from the plan when the LLM fails.
player_payload: the script with ranges resolved to 0-based row/col, plus the step cells'
content at the start of every slide and at the end, for the player in univer.js.
caption_anchors: the range each caption is about, so the player shows the caption next to it.
"""

from __future__ import annotations

import re
from typing import Any

from utils.step_check import (
    _ALL_ROWS,
    _FUNC,
    _RANGE,
    _STR,
    check_cells,
    ref_boxes,
    snapshot_cells,
    step_cell_results,
    step_status,
)

CAPTION_MAX = 220
LABEL_MAX = 30
PAUSE_MAX_MS = 3000
MAX_SLIDES, MAX_ACTIONS = 40, 40
ACTION_TYPES = ("select", "type_formula", "commit", "fill", "set_value", "box", "circle",
                "arrow", "tick", "caption", "pause", "clear_marks")
WRITE_TYPES = ("type_formula", "commit", "fill", "set_value")
COLORS = ("amber", "blue", "green", "red")
KINDS = ("good", "mistake", "concept", "answer", "tip")

_FIELDS = {
    "select": ("range",), "type_formula": ("cell", "text"), "commit": ("cell",),
    "fill": ("from", "range"), "set_value": ("cell", "value"), "box": ("range", "color", "label"),
    "circle": ("range", "color"), "arrow": ("from", "to", "color"), "tick": ("range",),
    "caption": ("text",), "pause": ("ms",), "clear_marks": (),
}
_RANGE_FIELDS = ("range", "cell", "from", "to")
_A1 = re.compile(r"^([A-Za-z]{1,3})(\d+)$")


def norm_formula(s: str) -> str:
    return re.sub(r"[\s$]", "", "" if s is None else str(s)).upper()


# Quoted text ("..." strings, '...' sheet names) is left alone by canon_formula and malformed.
_QUOTED = re.compile(r'("(?:[^"]|"")*"|\'(?:[^\']|\'\')*\')')
_CELL_CHAIN = re.compile(r"(?<![A-Za-z0-9$_.])\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+){2,}(?![A-Za-z0-9_])")
_COL_CHAIN = re.compile(r"(?<![A-Za-z0-9$_.])\$?[A-Za-z]{1,3}(?::\$?[A-Za-z]{1,3}){2,}(?![A-Za-z0-9_(])")
_CELL_PART = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d+)")


def _col_num(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _box_cells(m: re.Match) -> str:
    """$C$2:$C$2:$C$9 -> $C$2:$C$9: the box around every corner; each edge keeps the $ of the
    first corner that gives it."""
    parts = [_CELL_PART.fullmatch(p).groups() for p in m.group(0).split(":")]  # type: ignore[union-attr]
    col = lambda p: _col_num(p[1])  # noqa: E731
    row = lambda p: int(p[3])  # noqa: E731
    c1 = min(parts, key=col)
    r1 = min(parts, key=row)
    c2 = max(parts, key=col)
    r2 = max(parts, key=row)
    return f"{c1[0]}{c1[1]}{r1[2]}{r1[3]}:{c2[0]}{c2[1]}{r2[2]}{r2[3]}"


def _box_cols(m: re.Match) -> str:
    parts = [("$" if p.startswith("$") else "", p.lstrip("$")) for p in m.group(0).split(":")]
    lo = min(parts, key=lambda p: _col_num(p[1]))
    hi = max(parts, key=lambda p: _col_num(p[1]))
    return f"{lo[0]}{lo[1]}:{hi[0]}{hi[1]}"


def canon_formula(f: str) -> str:
    """Chained ranges (C2:C2:C9, C:C:C) -> one range around them, as Excel reads them. Univer
    shows #VALUE! for a chained range. Quoted text and sheet names are not touched."""
    if not f:
        return f
    segs = _QUOTED.split(str(f))
    return "".join(seg if i % 2 else _COL_CHAIN.sub(_box_cols, _CELL_CHAIN.sub(_box_cells, seg))
                   for i, seg in enumerate(segs))


def malformed(f: str) -> list[str]:
    """What is wrong with a formula's shape: a chained range, unbalanced quotes or parentheses."""
    f = "" if f is None else str(f)
    problems = []
    if f.count('"') % 2:
        problems.append("unbalanced quotes")
    body = "".join(seg for i, seg in enumerate(_QUOTED.split(f)) if i % 2 == 0)
    if _CELL_CHAIN.search(body) or _COL_CHAIN.search(body):
        problems.append("chained range")
    depth = 0
    for ch in body:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            break
    if depth != 0:
        problems.append("unbalanced parentheses")
    return problems


def step_sheet(step: dict, first_sheet: str) -> str:
    return step.get("sheet") or first_sheet


def _a1_rc(a1: str) -> tuple[int, int]:
    """0-based (row, col)."""
    m = _A1.match(a1.strip())
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)) - 1, col - 1


def _rc_a1(r: int, c: int) -> str:
    s, n = "", c + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return f"{s}{r + 1}"


def cells_range(cells: list[str]) -> str:
    rcs = [_a1_rc(a) for a in cells]
    lo = _rc_a1(min(r for r, _ in rcs), min(c for _, c in rcs))
    hi = _rc_a1(max(r for r, _ in rcs), max(c for _, c in rcs))
    return lo if lo == hi else f"{lo}:{hi}"


def build_attempt(steps: list[dict], raw_snapshot: dict, expected_values: dict,
                  solved_steps: list[int], first_sheet: str) -> list[dict]:
    results = check_cells(raw_snapshot, expected_values, steps)
    snap = snapshot_cells(raw_snapshot)
    out = []
    for i, step in enumerate(steps):
        sheet = step_sheet(step, first_sheet)
        cell_res = step_cell_results({**step, "sheet": sheet}, results)
        live = snap.get(sheet, {})
        cells = {}
        for a1 in step.get("cells") or []:
            c = live.get(a1, {})
            cells[a1] = {"formula": c.get("f") or None, "value": c.get("v"), "status": cell_res[a1]}
        formula = canon_formula(str(step.get("formula") or ""))
        correct = {a1: formula.replace("{row}", re.sub(r"^[A-Za-z]+", "", a1))
                   for a1 in step.get("cells") or []}
        status = "correct" if i in set(solved_steps or ()) else step_status(cell_res)
        out.append({"step": i, "sheet": sheet, "status": status, "cells": cells, "correct": correct})
    return out


def _real_sheet(name: str, sheet_sizes: dict) -> str | None:
    low = (name or "").casefold()
    return next((s for s in sheet_sizes if s.casefold() == low), None)


def _resolve(ref: Any, default_sheet: str, sheet_sizes: dict) -> dict:
    """A1 ref (optional sheet) -> {"sheet", "r1", "c1", "r2", "c2"} 0-based; ValueError if bad."""
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError(f"bad range {ref!r}")
    boxes = ref_boxes(ref.strip(), default_sheet)
    if len(boxes) != 1:
        raise ValueError(f"bad range {ref!r}")
    s, c1, r1, c2, r2 = boxes[0]
    sheet = _real_sheet(s, sheet_sizes)
    if sheet is None:
        raise ValueError(f"unknown sheet in {ref!r}")
    rows, cols = sheet_sizes[sheet]
    if r2 >= _ALL_ROWS:
        r2 = rows
    if c2 > cols or r2 > rows:
        raise ValueError(f"range {ref!r} is outside sheet {sheet}")
    return {"sheet": sheet, "r1": r1 - 1, "c1": c1 - 1, "r2": r2 - 1, "c2": c2 - 1}


def _run(script: dict, attempt: list[dict], sheet_sizes: dict, first_sheet: str):
    """Check and simulate the script. Returns (errors, resolved slides, start_states, end_state)."""
    errors: list[str] = []
    n = len(attempt)
    # Every step cell, keyed (sheet casefold, A1): start content from the attempt.
    state: dict[tuple[str, str], Any] = {}
    names: dict[tuple[str, str], str] = {}
    for a in attempt:
        sheet = _real_sheet(a["sheet"], sheet_sizes) or a["sheet"]
        for a1, c in a["cells"].items():
            key = (sheet.casefold(), a1.upper())
            names[key] = sheet
            state[key] = c.get("formula") if c.get("formula") else c.get("value")
            if state[key] == "":
                state[key] = None

    def snap_state():
        return [{"sheet": names[k], "r": _a1_rc(k[1])[0], "c": _a1_rc(k[1])[1],
                 "content": None if v is None else str(v)} for k, v in state.items()]

    slides = script.get("slides") if isinstance(script, dict) else None
    if not isinstance(slides, list) or not slides:
        return ["script has no slides"], [], [], snap_state()
    if len(slides) > MAX_SLIDES:
        errors.append(f"too many slides ({len(slides)} > {MAX_SLIDES})")

    seen_steps: dict[int, list[str]] = {}
    typed: set[int] = set()
    last_step = -1
    out_slides, start_states = [], []
    for si, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            errors.append(f"slide {si}: not an object")
            continue
        step, kind = slide.get("step"), slide.get("kind")
        if kind not in KINDS:
            errors.append(f"slide {si}: unknown kind {kind!r}")
        if step is None:
            if kind != "tip":
                errors.append(f"slide {si}: a slide without a step must be a tip")
            if si != len(slides):
                errors.append(f"slide {si}: the tip slide must be the last one")
        elif not isinstance(step, int) or isinstance(step, bool) or not 0 <= step < n:
            errors.append(f"slide {si}: bad step {step!r}")
            step = None
        else:
            if kind == "tip":
                errors.append(f"slide {si}: a tip slide has no step")
            if step < last_step:
                errors.append(f"slide {si}: step {step + 1} comes after step {last_step + 1}")
            last_step = max(last_step, step)
            seen_steps.setdefault(step, []).append(kind)
        a = attempt[step] if step is not None else None
        # The closing tip has no step: plain ranges stay on the sheet the slide before it used.
        default_sheet = (_real_sheet(a["sheet"], sheet_sizes) or a["sheet"]) if a \
            else (out_slides[-1]["sheet"] if out_slides else first_sheet)
        step_keys = {(default_sheet.casefold(), x.upper()) for x in a["cells"]} if a else set()
        first_cell = next(iter(a["cells"]), "").upper() if a else ""

        start_states.append(snap_state())
        actions = slide.get("actions")
        if not isinstance(actions, list):
            errors.append(f"slide {si}: actions must be a list")
            actions = []
        if len(actions) > MAX_ACTIONS:
            errors.append(f"slide {si}: too many actions ({len(actions)} > {MAX_ACTIONS})")
        buffers: dict[tuple[str, str], str] = {}
        out_actions = []
        for ai, act in enumerate(actions, 1):
            where = f"slide {si} action {ai}"
            t = act.get("type") if isinstance(act, dict) else None
            if t not in ACTION_TYPES:
                errors.append(f"{where}: unknown action {t!r}")
                continue
            missing = [f for f in _FIELDS[t] if f not in act]
            if missing:
                errors.append(f"{where}: {t} needs {', '.join(missing)}")
                continue
            res = dict(act)
            try:
                for f in _RANGE_FIELDS:
                    if f in _FIELDS[t]:
                        res[f] = _resolve(act[f], default_sheet, sheet_sizes)
            except ValueError as e:
                errors.append(f"{where}: {e}")
                continue
            out_actions.append(res)
            if "color" in _FIELDS[t] and act["color"] not in COLORS:
                errors.append(f"{where}: unknown colour {act['color']!r}")
            if t == "box" and (not isinstance(act["label"], str) or len(act["label"]) > LABEL_MAX):
                errors.append(f"{where}: box label longer than {LABEL_MAX}")
            if t == "caption" and (not isinstance(act["text"], str) or len(act["text"]) > CAPTION_MAX):
                errors.append(f"{where}: caption longer than {CAPTION_MAX}")
            if t == "pause" and (not isinstance(act["ms"], (int, float)) or not 0 <= act["ms"] <= PAUSE_MAX_MS):
                errors.append(f"{where}: pause must be 0..{PAUSE_MAX_MS} ms")
            if t == "arrow" and res["from"]["sheet"] != res["to"]["sheet"]:
                errors.append(f"{where}: arrow must stay on one sheet")
            if t not in WRITE_TYPES:
                continue
            # Writes.
            if a is None or kind in ("good", "tip", "concept"):
                errors.append(f"{where}: {kind} slide must not write")
                continue
            if a["status"] == "correct":
                errors.append(f"{where}: step {step + 1} is correct, no writes allowed")
                continue
            box = res["cell"] if "cell" in res else res["range"]
            keys = [(box["sheet"].casefold(), _rc_a1(r, c))
                    for r in range(box["r1"], box["r2"] + 1) for c in range(box["c1"], box["c2"] + 1)]
            if t != "fill" and len(keys) != 1:
                errors.append(f"{where}: {t} needs one cell")
                continue
            if any(k not in step_keys for k in keys):
                errors.append(f"{where}: writes outside step {step + 1} cells")
                continue
            if t == "type_formula":
                if not isinstance(act["text"], str) or not act["text"]:
                    errors.append(f"{where}: type_formula needs text")
                    continue
                buffers[keys[0]] = buffers.get(keys[0], "") + act["text"]
                typed.add(step)
            elif t == "commit":
                text = buffers.pop(keys[0], "")
                if not text:
                    errors.append(f"{where}: commit with nothing typed")
                    continue
                state[keys[0]] = text
            elif t == "set_value":
                state[keys[0]] = act["value"]
            else:  # fill
                fk = (res["from"]["sheet"].casefold(), _rc_a1(res["from"]["r1"], res["from"]["c1"]))
                if fk != (default_sheet.casefold(), first_cell):
                    errors.append(f"{where}: fill must start from {first_cell}")
                    continue
                formulas = []
                for k in keys:
                    if k == fk:
                        continue
                    f = a["correct"][next(x for x in a["correct"] if x.upper() == k[1])]
                    state[k] = f
                    r, c = _a1_rc(k[1])
                    formulas.append({"sheet": names[k], "r": r, "c": c, "f": f})
                res["formulas"] = formulas
        for k in buffers:
            errors.append(f"slide {si}: {k[1]} typed but not committed")
        out_slides.append({"step": step, "kind": kind, "sheet": default_sheet, "actions": out_actions})

    for i, a in enumerate(attempt):
        kinds = seen_steps.get(i)
        if not kinds:
            errors.append(f"step {i + 1} has no slide")
            continue
        if a["status"] == "correct":
            if any(k not in ("good", "concept") for k in kinds):
                errors.append(f"step {i + 1} is correct: all its slides must be good or concept")
            elif "good" not in kinds:
                errors.append(f"step {i + 1} is correct: it needs a good slide")
            continue
        if "good" in kinds:
            errors.append(f"step {i + 1} is {a['status']}: it cannot have a good slide")
        if i not in typed:
            errors.append(f"step {i + 1} needs a type_formula")
            continue
        sheet = (_real_sheet(a["sheet"], sheet_sizes) or a["sheet"]).casefold()
        for a1, want in a["correct"].items():
            got = state.get((sheet, a1.upper()))
            if norm_formula(got) != norm_formula(want):
                errors.append(f"step {i + 1}: {a1} does not end as {want}")
            elif isinstance(got, str) and got.startswith("=") and malformed(got):
                errors.append(f"step {i + 1}: {a1} formula is malformed")
    return errors, out_slides, start_states, snap_state()


def validate_script(script: dict, attempt: list[dict], sheet_sizes: dict[str, tuple[int, int]]) -> list[str]:
    """[] when valid. The tip slide's default sheet is the previous slide's (else the first sheet)."""
    return _run(script, attempt, sheet_sizes, next(iter(sheet_sizes), ""))[0]


# Fallback concept slides: what a function does and when to use it, for someone new to spreadsheets.
CONCEPTS = {
    "SUM": "SUM adds up a list of numbers. Use it when you need one total.",
    "AVERAGE": "AVERAGE gives the usual value of a list of numbers. Use it for a typical amount, like an average score.",
    "MIN": "MIN gives back the smallest number in a list. Use it to find the lowest value.",
    "MAX": "MAX gives back the biggest number in a list. Use it to find the highest value.",
    "COUNT": "COUNT tells you how many cells hold a number. Use it to count numeric entries.",
    "COUNTA": "COUNTA tells you how many cells are not empty. Use it to count entries of any kind.",
    "COUNTBLANK": "COUNTBLANK tells you how many cells are empty. Use it to find what is missing.",
    "LEFT": "LEFT takes characters from the start of a text. Use it to cut out a code or prefix.",
    "RIGHT": "RIGHT takes characters from the end of a text. Use it to cut out an ending, like the last digits.",
    "MID": "MID takes characters from the middle of a text. Use it when the part you want sits inside.",
    "CONCAT": "CONCAT joins pieces of text into one. Use it to build a name or a code from parts.",
    "TEXTJOIN": "TEXTJOIN joins pieces of text with a separator between them. Use it to make a list in one cell.",
    "IF": "IF checks a condition and gives one result when it is true and another when it is false.",
    "SUMIF": "SUMIF adds up numbers, but only from rows that pass one check. Use it for a total of one group.",
    "COUNTIF": "COUNTIF counts the rows that pass one check. Use it when the question is how many.",
    "AVERAGEIF": "AVERAGEIF gives the average, but only of rows that pass one check. Use it for one group's usual value.",
    "SUMIFS": "SUMIFS adds up numbers, but only from rows that pass every check you give it.",
    "COUNTIFS": "COUNTIFS counts the rows that pass every check you give it. Use it for how many with more than one condition.",
    "AVERAGEIFS": "AVERAGEIFS gives the average of rows that pass every check you give it.",
    "VLOOKUP": "VLOOKUP finds a value in the first column of a table and gives back something from the same row.",
    "XLOOKUP": "XLOOKUP finds a value in one column and gives back the matching value from another column.",
    "INDEX": "INDEX gives back the value at a given position in a list. Use it to pick one item by its row.",
    "MATCH": "MATCH finds where a value sits in a list and gives back its position, like 3 for the third row.",
    "ROUND": "ROUND cuts a number to the number of decimal places you choose.",
}
DOLLAR_CONCEPT = "The $ signs keep a range fixed, so it does not move when the formula is filled down."
UNKNOWN_CONCEPT = ("{name} is a spreadsheet function: it takes inputs inside the brackets, split by commas, "
                   "and gives back one result.")

# Role of each argument: (fixed roles, roles that repeat for the rest).
ROLES = {
    "SUM": ((), ("the numbers",)), "AVERAGE": ((), ("the numbers",)), "MIN": ((), ("the numbers",)),
    "MAX": ((), ("the numbers",)), "COUNT": ((), ("the cells",)), "COUNTA": ((), ("the cells",)),
    "COUNTBLANK": ((), ("the cells",)),
    "LEFT": (("the text", "how many characters"), ()), "RIGHT": (("the text", "how many characters"), ()),
    "MID": (("the text", "start at", "how many"), ()),
    "CONCAT": ((), ("what to join",)), "TEXTJOIN": (("separator", "skip empty"), ("what to join",)),
    "IF": (("the test", "if true", "if false"), ()),
    "SUMIF": (("where to look", "what to match", "what to add"), ()),
    "COUNTIF": (("where to look", "what to count"), ()),
    "AVERAGEIF": (("where to look", "what to match", "what to average"), ()),
    "SUMIFS": (("what to add",), ("where to look", "what to match")),
    "COUNTIFS": ((), ("where to look", "what to match")),
    "AVERAGEIFS": (("what to average",), ("where to look", "what to match")),
    "VLOOKUP": (("what to find", "the table", "which column", "exact match"), ()),
    "XLOOKUP": (("what to find", "where to look", "what to give back", "if not found"), ()),
    "INDEX": (("where the answer is", "which row", "which column"), ()),
    "MATCH": (("what to find", "where to look", "exact match"), ()),
    "ROUND": (("the number", "decimal places"), ()),
}


def _role(name: str, i: int) -> str | None:
    fixed, rest = ROLES[name]
    if i < len(fixed):
        return fixed[i]
    return rest[(i - len(fixed)) % len(rest)] if rest else None


def ordered_functions(f: str) -> list[str]:
    """Function names in f, each once, an inner function before the one around it (MATCH before INDEX)."""
    body = _STR.sub(lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', f or "")
    starts = {m.end() - 1: m.group(0).rstrip("( \t").upper() for m in _FUNC.finditer(body)}
    stack, out = [], []
    for i, ch in enumerate(body):
        if ch == "(":
            stack.append(starts.get(i))
        elif ch == ")" and stack:
            name = stack.pop()
            if name and name not in out:
                out.append(name)
    out += [n for n in stack[::-1] if n and n not in out]   # unclosed brackets
    return out


def _split_args(formula: str) -> tuple[str, list[str]] | None:
    """=NAME(a,b,c) -> ("NAME", ["a", "b", "c"]) when the whole formula is one call, else None.
    Commas inside quotes or inner brackets do not split."""
    m = re.match(r"=\s*([A-Za-z_][\w.]*)\(", formula or "")
    if not m or not formula.endswith(")"):
        return None
    args, cur, depth, quote = [], "", 0, None
    for ch in formula[m.end():-1]:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return None   # the first call closes before the end: not one call
        elif ch == "," and depth == 0:
            args.append(cur)
            cur = ""
            continue
        cur += ch
    if depth or quote:
        return None
    return m.group(1).upper(), args + [cur]


def _cap(text: str) -> str:
    return text if len(text) <= CAPTION_MAX else text[:CAPTION_MAX - 3].rstrip() + "..."


def _goal(step: dict) -> str:
    g = re.sub(r"^In cells? [A-Z]+\d+(?::[A-Z]+\d+)?,\s*", "", (step.get("goal") or "").strip())
    return g[:1].upper() + g[1:]


def _answer_actions(formula: str, first: str) -> list[dict]:
    """Type the formula one argument at a time: a caption with the argument's role, the piece, then
    a box on it when it is a range on the step's sheet. A formula that is not one known call is
    typed whole."""
    split = _split_args(formula)
    if not split or split[0] not in ROLES or any(_role(split[0], i) is None for i in range(len(split[1]))):
        return [{"type": "type_formula", "cell": first, "text": formula}]
    name, args = split
    head = formula[:formula.index("(") + 1]
    acts = []
    for i, arg in enumerate(args):
        role = _role(name, i)
        piece = (head if i == 0 else "") + arg + ("," if i < len(args) - 1 else ")")
        acts.append({"type": "caption", "text": _cap(f"{role[:1].upper() + role[1:]}: {arg.strip()}.")})
        acts.append({"type": "type_formula", "cell": first, "text": piece})
        # The box last: the beat ends on it, so it stays in view while the student reads (the typing
        # cell may scroll away on a wide sheet). None on another sheet: that would hop sheets mid-typing.
        if _RANGE.fullmatch(arg.strip()) and "!" not in arg:
            acts.append({"type": "box", "range": arg.strip(), "color": "amber", "label": role[:LABEL_MAX]})
    return acts


def fallback_script(steps: list[dict], attempt: list[dict]) -> dict:
    slides, taught = [], set()
    for i, (step, a) in enumerate(zip(steps, attempt)):
        cells = list(a["cells"])
        if not cells:
            continue
        first, rng = cells[0], cells_range(cells)
        formula = a["correct"][first]
        # Concept slides: each function once per review, inner first; the $ signs once, where a fill needs them.
        concepts = []
        for name in ordered_functions(formula):
            if name not in taught:
                taught.add(name)
                concepts.append(CONCEPTS.get(name) or UNKNOWN_CONCEPT.format(name=name))
        if "$" not in taught and "$" in formula and len(cells) > 1:
            taught.add("$")
            concepts.append(DOLLAR_CONCEPT)
        concept_slides = []
        for text in concepts:
            acts = [{"type": "select", "range": first}, {"type": "caption", "text": _cap(text)}]
            if text != DOLLAR_CONCEPT and _goal(step):
                acts.append({"type": "caption", "text": _cap(f"Here: {_goal(step)}")})
            concept_slides.append({"step": i, "kind": "concept", "actions": acts})
        if a["status"] == "correct":
            slides.append({"step": i, "kind": "good", "actions": [
                {"type": "select", "range": first},
                {"type": "tick", "range": rng},
                {"type": "caption", "text": f"Step {i + 1} is right."},
            ]})
            slides += concept_slides
            continue
        wrote = (a["cells"][first] or {}).get("formula")
        if wrote:
            slides.append({"step": i, "kind": "mistake", "actions": [
                {"type": "select", "range": first},
                {"type": "circle", "range": first, "color": "red"},
                {"type": "caption", "text": _cap(f"Not right yet: you wrote {wrote}")},
            ]})
        slides += concept_slides
        actions = [{"type": "select", "range": first}]
        why = (step.get("explanation") or "").strip() or _goal(step)
        if not concept_slides and why:   # no concept slide before it: say why first
            actions.append({"type": "caption", "text": _cap(why)})
        actions += _answer_actions(formula, first)
        actions.append({"type": "commit", "cell": first})
        if len(cells) > 1:
            actions.append({"type": "fill", "from": first, "range": rng})
        slides.append({"step": i, "kind": "answer", "actions": actions})
    return {"slides": slides}


_MARKS = ("box", "circle", "tick", "arrow")


def _target(act: dict, kinds: tuple) -> dict | None:
    t = act.get("type")
    if t in kinds:
        return act["from"] if t == "arrow" else act.get("range") or act.get("cell")
    return None


def caption_anchors(slides: list[dict]) -> None:
    """Set caption["anchor"] on resolved slides: the range the caption is about, or None.

    A caption talks about what comes after it, up to the next caption: the first mark there
    (an arrow's "from"), else the first cell typed, selected or filled. With nothing after it
    (a closing remark), the newest mark or cell before it on the same slide, else the previous
    caption's anchor.
    """
    prev = None
    for slide in slides:
        acts = slide["actions"]
        for i, act in enumerate(acts):
            if act["type"] != "caption":
                continue
            j = next((k for k in range(i + 1, len(acts)) if acts[k]["type"] == "caption"), len(acts))
            after, before = acts[i + 1:j], acts[:i][::-1]
            anchor = None
            for group, kinds in ((after, _MARKS), (after, ("type_formula", "select", "fill")),
                                 (before, _MARKS), (before, ("type_formula", "select", "fill"))):
                anchor = next((g for g in (_target(a, kinds) for a in group) if g), None)
                if anchor:
                    break
            act["anchor"] = anchor or prev
            prev = act["anchor"]


def player_payload(script: dict, attempt: list[dict], sheet_sizes: dict[str, tuple[int, int]],
                   first_sheet: str, replay: bool = False) -> dict:
    """Script for univer.js. Expects a script that passed validate_script."""
    _, slides, start_states, end_state = _run(script, attempt, sheet_sizes, first_sheet)
    caption_anchors(slides)
    return {"replay": replay, "slides": slides, "start_states": start_states, "end_state": end_state}
