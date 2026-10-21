import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.review_script import (  # noqa: E402
    build_attempt,
    caption_anchors,
    cells_range,
    fallback_script,
    norm_formula,
    player_payload,
    validate_script,
)

# Spec section 4 example: sheet Sales, steps F2 (wrong), F3 (solved), F4 (empty).
STEPS = [
    {"goal": "Total North sales", "sheet": "Sales", "cells": ["F2"],
     "formula": '=SUMIFS(D2:D31,B2:B31,"North")', "explanation": "SUMIFS adds the amounts of North rows."},
    {"goal": "Count North sales", "sheet": "Sales", "cells": ["F3"],
     "formula": '=COUNTIF(B2:B31,"North")', "explanation": "COUNTIF counts matching rows."},
    {"goal": "Biggest sale", "sheet": "Sales", "cells": ["F4"],
     "formula": "=MAX(D2:D31)", "explanation": "MAX finds the largest number."},
]
SNAP = {"sheets": {"s1": {"name": "Sales", "cellData": {
    "1": {"5": {"f": '=SUMIF(B2:B31,"North")', "v": 0}},
    "2": {"5": {"f": '=COUNTIF(B2:B31,"North")', "v": 12}},
}}}}
EMPTY_SNAP = {"sheets": {"s1": {"name": "Sales", "cellData": {}}}}
EXPECTED = {"Sales": {"F2": 4100, "F3": 12, "F4": 950}}
SIZES = {"Sales": (100, 26)}
ATTEMPT = build_attempt(STEPS, SNAP, EXPECTED, solved_steps=[1], first_sheet="Sales")

SPEC_SCRIPT = {"slides": [
    {"step": 0, "kind": "mistake", "actions": [
        {"type": "select", "range": "F2"},
        {"type": "caption", "text": "You used SUMIF with two parts. It looked in the Region column and tried to add it up."},
        {"type": "box", "range": "B2:B31", "color": "blue", "label": "what you added"},
        {"type": "pause", "ms": 800},
        {"type": "caption", "text": "Region holds words, not numbers, so the total came out wrong."},
    ]},
    {"step": 0, "kind": "answer", "actions": [
        {"type": "clear_marks"},
        {"type": "select", "range": "F2"},
        {"type": "caption", "text": "SUMIFS starts with what to add: the Amount column."},
        {"type": "type_formula", "cell": "F2", "text": "=SUMIFS(D2:D31,"},
        {"type": "box", "range": "D2:D31", "color": "amber", "label": "what to add"},
        {"type": "pause", "ms": 700},
        {"type": "caption", "text": "Then where to look: Region. Only rows that say North count."},
        {"type": "type_formula", "cell": "F2", "text": "B2:B31,"},
        {"type": "box", "range": "B2:B31", "color": "blue", "label": "where to look"},
        {"type": "arrow", "from": "B2:B31", "to": "D2:D31", "color": "blue"},
        {"type": "type_formula", "cell": "F2", "text": '"North")'},
        {"type": "commit", "cell": "F2"},
        {"type": "caption", "text": "Tip: SUMIFS puts the sum range first. Think: what, then where, then which."},
    ]},
    {"step": 1, "kind": "good", "actions": [
        {"type": "select", "range": "F3"},
        {"type": "tick", "range": "F3"},
        {"type": "caption", "text": "Right. COUNTIF counts the North rows, and you used the whole column range."},
    ]},
    {"step": 2, "kind": "answer", "actions": [
        {"type": "select", "range": "F4"},
        {"type": "caption", "text": "The biggest sale is the largest number in Amount."},
        {"type": "box", "range": "D2:D31", "color": "amber", "label": "look here"},
        {"type": "type_formula", "cell": "F4", "text": "=MAX(D2:D31)"},
        {"type": "commit", "cell": "F4"},
        {"type": "caption", "text": "Tip: MAX finds the largest, MIN the smallest. Same range, same shape."},
    ]},
]}

# L10 style: cross-sheet COUNTIFS with quoted sheet names and whole columns, 8 cells.
L10_STEPS = [{"goal": "Count visits per clinic and type", "sheet": "Summary",
              "cells": [f"D{r}" for r in range(2, 10)],
              "formula": "=COUNTIFS('Appointment Log'!C:C,A{row},'Appointment Log'!E:E,B{row})",
              "explanation": "COUNTIFS counts rows that match both conditions."}]
L10_SNAP = {"sheets": {"a": {"name": "Appointment Log", "cellData": {}},
                       "b": {"name": "Summary", "cellData": {}}}}
L10_EXPECTED = {"Summary": {f"D{r}": 3 for r in range(2, 10)}}
L10_SIZES = {"Appointment Log": (40, 8), "Summary": (20, 6)}
L10_ATTEMPT = build_attempt(L10_STEPS, L10_SNAP, L10_EXPECTED, solved_steps=[], first_sheet="Appointment Log")


def _script():
    return copy.deepcopy(SPEC_SCRIPT)


def _content(state, a1, sheet="Sales"):
    r, c = int(a1[1:]) - 1, ord(a1[0]) - 65
    return next(x["content"] for x in state if x["sheet"] == sheet and x["r"] == r and x["c"] == c)


def _has(errors, text):
    return any(text in e for e in errors)


def test_norm_formula():
    assert norm_formula('= sumifs( $D$2:D31, "North")') == '=SUMIFS(D2:D31,"NORTH")'


def test_cells_range():
    assert cells_range([f"D{r}" for r in range(2, 10)]) == "D2:D9"
    assert cells_range(["F2"]) == "F2"


def test_build_attempt_statuses_and_sticky_solved():
    att = build_attempt(STEPS, SNAP, EXPECTED, solved_steps=[1], first_sheet="Sales")
    assert [a["status"] for a in att] == ["wrong_value", "correct", "empty"]
    assert att[0]["cells"]["F2"]["formula"] == '=SUMIF(B2:B31,"North")'
    assert att[0]["cells"]["F2"]["status"] == "wrong_value"
    assert att[0]["correct"]["F2"] == '=SUMIFS(D2:D31,B2:B31,"North")'
    assert att[2]["cells"]["F4"] == {"formula": None, "value": None, "status": "empty"}


def test_solved_step_counts_correct_even_if_snapshot_empty():
    att = build_attempt(STEPS, EMPTY_SNAP, EXPECTED, solved_steps=[1], first_sheet="Sales")
    assert att[1]["status"] == "correct"


def test_spec_example_is_valid():
    assert validate_script(SPEC_SCRIPT, ATTEMPT, SIZES) == []


def test_good_slide_on_wrong_step_rejected():
    s = _script()
    s["slides"][0]["kind"] = "good"
    assert _has(validate_script(s, ATTEMPT, SIZES), "cannot have a good slide")


def test_writes_on_correct_step_rejected():
    s = _script()
    s["slides"][2]["kind"] = "answer"
    s["slides"][2]["actions"] += [{"type": "type_formula", "cell": "F3", "text": "=1"},
                                  {"type": "commit", "cell": "F3"}]
    errs = validate_script(s, ATTEMPT, SIZES)
    assert _has(errs, "no writes allowed")
    assert _has(errs, "all its slides must be good")


def test_typed_pieces_must_spell_formula():
    s = _script()
    s["slides"][1]["actions"] = [a for a in s["slides"][1]["actions"] if a.get("text") != '"North")']
    assert _has(validate_script(s, ATTEMPT, SIZES), "F2 does not end as")


def test_write_outside_step_cells_rejected():
    s = _script()
    s["slides"][1]["actions"] += [{"type": "type_formula", "cell": "G2", "text": "=1"},
                                  {"type": "commit", "cell": "G2"}]
    assert _has(validate_script(s, ATTEMPT, SIZES), "writes outside step 1 cells")


def test_missing_step_rejected():
    s = _script()
    del s["slides"][3]
    assert _has(validate_script(s, ATTEMPT, SIZES), "step 3 has no slide")


def test_steps_out_of_order_rejected():
    s = _script()
    s["slides"] = [s["slides"][2]] + s["slides"][:2] + [s["slides"][3]]
    assert _has(validate_script(s, ATTEMPT, SIZES), "comes after step")


def test_tip_must_be_last_and_have_no_writes():
    s = _script()
    s["slides"].insert(0, {"step": None, "kind": "tip", "actions": [{"type": "caption", "text": "Tip."}]})
    assert _has(validate_script(s, ATTEMPT, SIZES), "must be the last one")
    s = _script()
    s["slides"].append({"step": None, "kind": "tip", "actions": [
        {"type": "type_formula", "cell": "F2", "text": "=1"}]})
    assert _has(validate_script(s, ATTEMPT, SIZES), "tip slide must not write")
    s = _script()
    s["slides"].append({"step": None, "kind": "tip", "actions": [{"type": "caption", "text": "Tip."}]})
    assert validate_script(s, ATTEMPT, SIZES) == []


def test_unknown_action_and_bad_range_rejected():
    s = _script()
    s["slides"][0]["actions"] += [{"type": "wiggle"},
                                  {"type": "box", "range": "ZZZ99999", "color": "blue", "label": "x"},
                                  {"type": "select", "range": "Nope!A1"}]
    errs = validate_script(s, ATTEMPT, SIZES)
    assert _has(errs, "unknown action 'wiggle'")
    assert _has(errs, "outside sheet")
    assert _has(errs, "unknown sheet")


def test_long_caption_rejected():
    s = _script()
    s["slides"][0]["actions"].append({"type": "caption", "text": "x" * 221})
    assert _has(validate_script(s, ATTEMPT, SIZES), "caption longer")


def test_arrow_across_sheets_rejected():
    s = {"slides": [{"step": 0, "kind": "mistake", "actions": [
        {"type": "arrow", "from": "'Appointment Log'!C:C", "to": "D2:D9", "color": "blue"}]}]}
    s["slides"] += fallback_script(L10_STEPS, L10_ATTEMPT)["slides"]
    assert _has(validate_script(s, L10_ATTEMPT, L10_SIZES), "arrow must stay on one sheet")


def test_bad_colour_and_pause_rejected():
    s = _script()
    s["slides"][0]["actions"] += [{"type": "circle", "range": "B2:B31", "color": "pink"},
                                  {"type": "pause", "ms": 5000}]
    errs = validate_script(s, ATTEMPT, SIZES)
    assert _has(errs, "unknown colour")
    assert _has(errs, "pause must be")


def test_fallback_is_valid_for_spec_example():
    assert validate_script(fallback_script(STEPS, ATTEMPT), ATTEMPT, SIZES) == []


def test_fallback_good_slide_has_no_writes():
    s = next(x for x in fallback_script(STEPS, ATTEMPT)["slides"] if x["kind"] == "good")
    assert [a["type"] for a in s["actions"]] == ["select", "tick", "caption"]
    assert s["actions"][2]["text"] == "Step 2 is right."


def test_l10_style_step_fallback_types_first_and_fills():
    s = fallback_script(L10_STEPS, L10_ATTEMPT)["slides"][-1]
    assert s["kind"] == "answer"
    assert [a["type"] for a in s["actions"]][-2:] == ["commit", "fill"]
    assert s["actions"][-1] == {"type": "fill", "from": "D2", "range": "D2:D9"}
    assert validate_script(fallback_script(L10_STEPS, L10_ATTEMPT), L10_ATTEMPT, L10_SIZES) == []


def test_l10_style_whole_column_box_resolves_to_all_rows():
    script = {"slides": [{"step": 0, "kind": "mistake", "actions": [
        {"type": "box", "range": "'Appointment Log'!C:C", "color": "blue", "label": "where"}]}]}
    p = player_payload(script, L10_ATTEMPT, L10_SIZES, "Appointment Log")
    assert p["slides"][0]["actions"][0]["range"] == {"sheet": "Appointment Log", "r1": 0, "c1": 2, "r2": 39, "c2": 2}
    assert p["slides"][0]["sheet"] == "Summary"


def test_payload_start_states_follow_writes():
    p = player_payload(SPEC_SCRIPT, ATTEMPT, SIZES, "Sales")
    assert p["replay"] is False
    assert len(p["start_states"]) == 4
    assert _content(p["start_states"][0], "F2") == '=SUMIF(B2:B31,"North")'
    assert _content(p["start_states"][2], "F2") == '=SUMIFS(D2:D31,B2:B31,"North")'
    assert _content(p["start_states"][0], "F4") is None
    assert _content(p["end_state"], "F4") == "=MAX(D2:D31)"
    # A good step keeps the student's formula (G3).
    assert _content(p["end_state"], "F3") == '=COUNTIF(B2:B31,"North")'
    sel = p["slides"][0]["actions"][0]
    assert sel == {"type": "select", "range": {"sheet": "Sales", "r1": 1, "c1": 5, "r2": 1, "c2": 5}}


def test_payload_fill_carries_per_cell_formulas():
    p = player_payload(fallback_script(L10_STEPS, L10_ATTEMPT), L10_ATTEMPT, L10_SIZES,
                       "Appointment Log", replay=True)
    assert p["replay"] is True
    fill = p["slides"][-1]["actions"][-1]
    assert fill["from"] == {"sheet": "Summary", "r1": 1, "c1": 3, "r2": 1, "c2": 3}
    assert len(fill["formulas"]) == 7
    assert fill["formulas"][0] == {"sheet": "Summary", "r": 2, "c": 3,
                                   "f": "=COUNTIFS('Appointment Log'!C:C,A3,'Appointment Log'!E:E,B3)"}
    assert all(x["content"].startswith("=COUNTIFS(") for x in p["end_state"])


def test_tip_slide_ranges_default_to_the_previous_slides_sheet():
    # E8 (real LLM, L10): the closing tip selected "D2:F9" meaning Summary, but it landed on the first sheet.
    s = fallback_script(L10_STEPS, L10_ATTEMPT)
    s["slides"].append({"step": None, "kind": "tip", "actions": [
        {"type": "select", "range": "D2:D9"}, {"type": "caption", "text": "Tip."}]})
    assert validate_script(s, L10_ATTEMPT, L10_SIZES) == []
    tip = player_payload(s, L10_ATTEMPT, L10_SIZES, "Appointment Log")["slides"][-1]
    assert tip["sheet"] == "Summary" and tip["actions"][0]["range"]["sheet"] == "Summary"


def _rng(sheet, r1, c1, r2=None, c2=None):
    return {"sheet": sheet, "r1": r1, "c1": c1, "r2": r1 if r2 is None else r2, "c2": c1 if c2 is None else c2}


def _captions(slides):
    return [a for s in slides for a in s["actions"] if a["type"] == "caption"]


def test_anchor_is_next_mark_not_typing_cell():
    f2, d = _rng("Sales", 1, 5), _rng("Sales", 1, 3, 30, 3)
    slides = [{"actions": [{"type": "caption", "text": "a"}, {"type": "type_formula", "cell": f2, "text": "=S"},
                           {"type": "box", "range": d}, {"type": "caption", "text": "b"}]}]
    caption_anchors(slides)
    assert slides[0]["actions"][0]["anchor"] == d


def test_arrow_anchors_on_from():
    b, d = _rng("Sales", 1, 1, 30, 1), _rng("Sales", 1, 3, 30, 3)
    slides = [{"actions": [{"type": "caption", "text": "a"}, {"type": "arrow", "from": b, "to": d}]}]
    caption_anchors(slides)
    assert slides[0]["actions"][0]["anchor"] == b


def test_no_mark_anchors_on_typing_cell():
    f4 = _rng("Sales", 3, 5)
    slides = [{"actions": [{"type": "caption", "text": "a"}, {"type": "pause", "ms": 500},
                           {"type": "type_formula", "cell": f4, "text": "=MAX(D2:D31)"}, {"type": "commit", "cell": f4}]}]
    caption_anchors(slides)
    assert slides[0]["actions"][0]["anchor"] == f4


def test_closing_caption_anchors_on_mark_before_it():
    f3 = _rng("Sales", 2, 5)
    slides = [{"actions": [{"type": "select", "range": f3}, {"type": "tick", "range": f3},
                           {"type": "caption", "text": "Right."}]}]
    caption_anchors(slides)
    assert slides[0]["actions"][2]["anchor"] == f3


def test_tip_caption_with_nothing_around_keeps_previous_anchor():
    d = _rng("Sales", 1, 3, 30, 3)
    slides = [{"actions": [{"type": "caption", "text": "a"}, {"type": "box", "range": d}]},
              {"actions": [{"type": "caption", "text": "Tip: ..."}]}]
    caption_anchors(slides)
    assert slides[1]["actions"][0]["anchor"] == d


def test_no_ranges_anchor_is_none():
    slides = [{"actions": [{"type": "caption", "text": "a"}, {"type": "pause", "ms": 500}]}]
    caption_anchors(slides)
    assert slides[0]["actions"][0]["anchor"] is None


def test_player_payload_sets_anchors():
    p = player_payload(SPEC_SCRIPT, ATTEMPT, SIZES, "Sales")
    caps = _captions(p["slides"])
    assert all("anchor" in c for c in caps)
    assert caps[0]["anchor"] == _rng("Sales", 1, 1, 30, 1)      # the box after it (B2:B31)
    assert caps[2]["anchor"] == _rng("Sales", 1, 3, 30, 3)      # answer: the box D2:D31, not F2 typed first
    assert caps[3]["anchor"] == _rng("Sales", 1, 1, 30, 1)      # box B2:B31 before the arrow
    assert caps[5]["anchor"] == _rng("Sales", 2, 5)             # good slide: the tick on F3 before it
    fb = player_payload(fallback_script(STEPS, ATTEMPT), ATTEMPT, SIZES, "Sales")
    assert _captions(fb["slides"])[0]["anchor"] == _rng("Sales", 1, 5)   # the step box F2


# Chained range in a reference formula (docs/superpowers/plans/2026-10-21-chained-range-fix.md).
# p101, exercise ef20e1c4 (L9): the plan's step 2 had $C$2:$C$2:$C$9; Univer showed #VALUE!.
import json  # noqa: E402
from pathlib import Path  # noqa: E402

from utils.review_script import canon_formula, malformed  # noqa: E402
from utils.tutor_help import step_formula  # noqa: E402

L9 = json.loads((Path(__file__).parent / "fixtures" / "l9_chained_review.json").read_text())
L9_SIZES = {k: tuple(v) for k, v in L9["sheet_sizes"].items()}
L9_LOGGED = "=SUMIFS($E$2:$E$9,$B$2:$B$9,F2,$C$2:$C$2:$C$9,G2,$D$2:$D$9,H2)"
L9_INTENDED = "=SUMIFS($E$2:$E$9,$B$2:$B$9,F2,$C$2:$C$9,G2,$D$2:$D$9,H2)"


def _l9_attempt():
    return build_attempt(L9["steps"], {"sheets": {"s1": {"name": "Training Audit", "cellData": {}}}},
                         L9["expected_values"], [], "Training Audit")


def test_canon_formula_fixes_logged_chain():
    assert canon_formula(L9_LOGGED) == L9_INTENDED
    assert malformed(L9_LOGGED) == ["chained range"]
    assert malformed(L9_INTENDED) == []


def test_canon_formula_bounding_box_and_columns():
    assert canon_formula("=SUM(A3:B1:A2)") == "=SUM(A1:B3)"
    assert canon_formula("=SUM($B$9:A2:$C$5)") == "=SUM(A2:$C$9)"
    assert canon_formula("=COUNTIF(C:C:C,G2)") == "=COUNTIF(C:C,G2)"
    assert canon_formula("=SUM($D:B:C)") == "=SUM(B:$D)"
    assert canon_formula("=SUM('Log'!C2:C2:C9)") == "=SUM('Log'!C2:C9)"


def test_canon_formula_leaves_text_and_normal_ranges():
    for f in ('=COUNTIF(A2:A9,"1:2:3")', "=VLOOKUP(B2,'A1:A1:A2'!$A$2:$B$4,2,FALSE)",
              "=SUMIFS($E$2:$E$9,$B$2:$B$9,F2)", "=INDEX($G$2:$G$4,MATCH(B2,$F$2:$F$4,0))",
              '=IF(B2>=50,"Pass","Fail")', "=F2*2", "", "=SUM(E:E)"):
        assert canon_formula(f) == f, f
    assert malformed('=COUNTIF(A2:A9,"1:2:3")') == []
    assert malformed("=SUM(A1:A2") == ["unbalanced parentheses"]
    assert malformed('=IF(A1="x,1,2)') == ["unbalanced quotes"]


def test_build_attempt_cleans_chained_correct():
    a = _l9_attempt()[1]
    assert a["correct"]["J2"] == L9_INTENDED
    assert a["correct"]["J9"] == L9_INTENDED.replace("F2", "F9").replace("G2", "G9").replace("H2", "H9")
    assert all(not malformed(f) for f in a["correct"].values())


def test_step_formula_cleans_chain():
    assert step_formula(L9["steps"][1]) == L9_INTENDED


def test_logged_l9_script_is_invalid():
    # Fresh attempt (cleaned reference): the tutor's typed chain does not match it.
    errors = validate_script(L9["logged_script"], _l9_attempt(), L9_SIZES)
    assert any(e.startswith("step 2: J2 does not end as") for e in errors), errors
    # Attempt stored before the fix (chained reference): the end check still rejects it.
    errors = validate_script(L9["logged_script"], L9["logged_attempt"], L9_SIZES)
    assert "step 2: J2 formula is malformed" in errors, errors


def test_l9_fallback_is_valid_and_clean():
    attempt = _l9_attempt()
    script = fallback_script(L9["steps"], attempt)
    assert validate_script(script, attempt, L9_SIZES) == []
    typed = "".join(x["text"] for s in script["slides"] if s["step"] == 1
                    for x in s["actions"] if x["type"] == "type_formula")
    assert typed == L9_INTENDED
    payload = player_payload(script, attempt, L9_SIZES, "Training Audit")
    fills = [f["f"] for s in payload["slides"] for x in s["actions"] if x["type"] == "fill" for f in x["formulas"]]
    assert fills and not any(malformed(f) for f in fills)


# Teaching review: concept slides, click Next (docs/superpowers/plans/2026-10-21-teaching-review-click-next.md).
from utils.review_script import CONCEPTS, DOLLAR_CONCEPT, LABEL_MAX, ordered_functions  # noqa: E402

COUNTIF_CONCEPT = {"step": 1, "kind": "concept", "actions": [
    {"type": "select", "range": "F3"},
    {"type": "caption", "text": "COUNTIF counts the rows that pass one check."},
    {"type": "caption", "text": "Use it when the question is how many."}]}


def _with_concept_after_good():
    s = _script()
    s["slides"].insert(3, copy.deepcopy(COUNTIF_CONCEPT))
    s["slides"].insert(1, {"step": 0, "kind": "concept", "actions": [
        {"type": "select", "range": "F2"},
        {"type": "caption", "text": "SUMIFS adds up numbers, but only from rows that pass every check."},
        {"type": "box", "range": "B2:B31", "color": "blue", "label": "the checks look here"}]})
    return s


def test_concept_kind_valid_wrong_and_correct_steps():
    # Wrong step: mistake -> concept -> answer; correct step: good + concept.
    assert validate_script(_with_concept_after_good(), ATTEMPT, SIZES) == []


def test_concept_slide_that_writes_rejected():
    s = _with_concept_after_good()
    s["slides"][1]["actions"] += [{"type": "type_formula", "cell": "F2", "text": "=1"}, {"type": "commit", "cell": "F2"}]
    assert _has(validate_script(s, ATTEMPT, SIZES), "concept slide must not write")


def test_correct_step_with_concept_only_rejected():
    s = _script()
    s["slides"][2] = copy.deepcopy(COUNTIF_CONCEPT)
    assert _has(validate_script(s, ATTEMPT, SIZES), "step 2 is correct: it needs a good slide")


# L7-like plan: COUNTIF, SUMIF, AVERAGEIF, then COUNTIF again; nothing typed.
L7_STEPS = [
    {"goal": "In cell F2, count the North sales.", "sheet": "Sales", "cells": ["F2"], "formula": '=COUNTIF(B2:B31,"North")'},
    {"goal": "Total North sales", "sheet": "Sales", "cells": ["F3"], "formula": '=SUMIF(B2:B31,"North",D2:D31)'},
    {"goal": "Average North sale", "sheet": "Sales", "cells": ["F4"], "formula": '=AVERAGEIF(B2:B31,"North",D2:D31)'},
    {"goal": "Count the South sales", "sheet": "Sales", "cells": ["F5"], "formula": '=COUNTIF(B2:B31,"South")'},
]
L7_ATTEMPT = build_attempt(L7_STEPS, EMPTY_SNAP, {}, solved_steps=[], first_sheet="Sales")


def _concepts(script):
    return [(s["step"], s["actions"][1]["text"]) for s in script["slides"] if s["kind"] == "concept"]


def test_fallback_teaches_each_function_once_at_its_first_step():
    script = fallback_script(L7_STEPS, L7_ATTEMPT)
    assert _concepts(script) == [(0, CONCEPTS["COUNTIF"]), (1, CONCEPTS["SUMIF"]), (2, CONCEPTS["AVERAGEIF"])]
    assert [s["kind"] for s in script["slides"] if s["step"] == 3] == ["answer"]
    assert validate_script(script, L7_ATTEMPT, SIZES) == []
    # Empty steps: no mistake slide; the concept comes before the answer.
    assert [s["kind"] for s in script["slides"] if s["step"] == 0] == ["concept", "answer"]
    first = next(s for s in script["slides"] if s["kind"] == "concept")
    assert first["actions"][2]["text"] == "Here: Count the North sales."


def test_fallback_wrong_step_mistake_then_concept_then_answer():
    script = fallback_script(STEPS, ATTEMPT)
    assert [(s["step"], s["kind"]) for s in script["slides"]] == [
        (0, "mistake"), (0, "concept"), (0, "answer"), (1, "good"), (1, "concept"), (2, "concept"), (2, "answer")]
    assert script["slides"][0]["actions"][2]["text"] == 'Not right yet: you wrote =SUMIF(B2:B31,"North")'


def test_ordered_functions_inner_first():
    assert ordered_functions("=INDEX($G$2:$G$4,MATCH(B2,$F$2:$F$4,0))") == ["MATCH", "INDEX"]
    assert ordered_functions('=IF(A1="SUM(",1,2)') == ["IF"]


def test_fallback_index_match_teaches_match_first():
    steps = [{"goal": "Find the price", "sheet": "Sales", "cells": ["F2"], "formula": "=INDEX(D2:D31,MATCH(\"Pens\",C2:C31,0))"}]
    att = build_attempt(steps, EMPTY_SNAP, {}, [], "Sales")
    script = fallback_script(steps, att)
    assert [t for _, t in _concepts(script)] == [CONCEPTS["MATCH"], CONCEPTS["INDEX"]]
    assert validate_script(script, att, SIZES) == []


def test_fallback_unknown_function_gets_generic_text():
    steps = [{"goal": "Today", "sheet": "Sales", "cells": ["F2"], "formula": "=FOOBAR(D2:D31)"}]
    att = build_attempt(steps, EMPTY_SNAP, {}, [], "Sales")
    script = fallback_script(steps, att)
    assert _concepts(script)[0][1].startswith("FOOBAR is a spreadsheet function:")
    assert "".join(a["text"] for s in script["slides"] for a in s["actions"] if a["type"] == "type_formula") == "=FOOBAR(D2:D31)"


def test_fallback_dollar_taught_once():
    steps = [{"goal": f"Share {k}", "sheet": "Sales", "cells": [f"E{r}" for r in range(2, 6)],
              "formula": "=D{row}/SUM($D$2:$D$5)"} for k in (1, 2)]
    steps[1]["cells"] = [f"F{r}" for r in range(2, 6)]
    att = build_attempt(steps, EMPTY_SNAP, {}, [], "Sales")
    script = fallback_script(steps, att)
    texts = [t for _, t in _concepts(script)]
    assert texts.count(DOLLAR_CONCEPT) == 1 and texts.count(CONCEPTS["SUM"]) == 1
    assert validate_script(script, att, SIZES) == []


def test_fallback_answer_pieces_and_role_boxes():
    script = fallback_script(STEPS, ATTEMPT)
    ans = next(s for s in script["slides"] if s["kind"] == "answer" and s["step"] == 0)
    pieces = [a["text"] for a in ans["actions"] if a["type"] == "type_formula"]
    assert pieces == ["=SUMIFS(D2:D31,", "B2:B31,", '"North")']
    assert "".join(pieces) == ATTEMPT[0]["correct"]["F2"]
    boxes = [(a["range"], a["label"]) for a in ans["actions"] if a["type"] == "box"]
    assert boxes == [("D2:D31", "what to add"), ("B2:B31", "where to look")]
    caps = [a["text"] for a in ans["actions"] if a["type"] == "caption"]
    assert caps == ["What to add: D2:D31.", "Where to look: B2:B31.", 'What to match: "North".']


def test_fallback_l10_pieces_join_and_limits():
    script = fallback_script(L10_STEPS, L10_ATTEMPT)
    ans = script["slides"][-1]
    assert "".join(a["text"] for a in ans["actions"] if a["type"] == "type_formula") == L10_ATTEMPT[0]["correct"]["D2"]
    for s in script["slides"]:
        for a in s["actions"]:
            if a["type"] == "caption":
                assert len(a["text"]) <= 220
            if a["type"] == "box":
                assert len(a["label"]) <= LABEL_MAX
    long = [dict(L10_STEPS[0], goal="x" * 400)]
    att = build_attempt(long, L10_SNAP, L10_EXPECTED, [], "Appointment Log")
    assert validate_script(fallback_script(long, att), att, L10_SIZES) == []


def test_concept_texts_are_short():
    assert all(len(t) <= 220 for t in CONCEPTS.values())
