"""Build player payloads for the offline player check (review_player.js).

  python make_fixture.py SEED [SNAPSHOT] [--rich | --wide | --l9]

SEED is a file in seeds/ (seed-L2-v2.json, seed-L10-v2.json). SNAPSHOT is a workbook snapshot
read from the live sheet (getWorkbookSnapshot()); without it the generated workbook is used.
Writes fixtures/<seed>-fallback.json = player_payload(fallback_script(...)); with --rich (L2 only)
fixtures/l2-rich.json from a hand-written script that uses every action type; with --wide (L10 only)
fixtures/l10-wide.json, a script whose marks and typing span Summary A..F (wider than the grid at
1280x720), with one beat on Appointment Log. With --l9 (seed-L9-chained.json) fixtures/l9-review.json the way
prepare_review builds it: the tutor's logged script from tests/fixtures/l9_chained_review.json if
validate_script accepts it, else the fallback. Prints the paths (and the source for --l9).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))

from utils.review_script import build_attempt, fallback_script, player_payload, validate_script  # noqa: E402
from utils.sheet_data_parser import build_univer_multi_sheet_workbook  # noqa: E402

# L2: E2 =SUM(C2,C7) (mistake), E3 right, E4 and E5 empty.
L2_RICH = {"slides": [
    {"step": 0, "kind": "mistake", "actions": [
        {"type": "select", "range": "E2"},
        {"type": "caption", "text": "You added only two cells: C2 and C7."},
        {"type": "circle", "range": "C2", "color": "red"},
        {"type": "circle", "range": "C7", "color": "red"},
        {"type": "pause", "ms": 600},
        {"type": "caption", "text": "A comma picks single cells. The rows in between were left out."},
    ]},
    {"step": 0, "kind": "answer", "actions": [
        {"type": "clear_marks"},
        {"type": "select", "range": "E2"},
        {"type": "caption", "text": "SUM with a colon adds every cell from C2 down to C7."},
        {"type": "type_formula", "cell": "E2", "text": "=SUM("},
        {"type": "box", "range": "C2:C7", "color": "amber", "label": "what to add"},
        {"type": "type_formula", "cell": "E2", "text": "C2:C7"},
        {"type": "arrow", "from": "C2:C7", "to": "E2", "color": "blue"},
        {"type": "type_formula", "cell": "E2", "text": ")"},
        {"type": "commit", "cell": "E2"},
        {"type": "caption", "text": "Tip: a colon means from ... to. C2:C7 is the whole list."},
    ]},
    {"step": 1, "kind": "good", "actions": [
        {"type": "select", "range": "E3"},
        {"type": "tick", "range": "E3"},
        {"type": "caption", "text": "Right. AVERAGE over the same list gives the usual session size."},
    ]},
    {"step": 2, "kind": "answer", "actions": [
        {"type": "select", "range": "E4"},
        {"type": "box", "range": "C2:C7", "color": "blue", "label": "where to look"},
        {"type": "caption", "text": "The biggest session is the largest number in Attendees."},
        {"type": "type_formula", "cell": "E4", "text": "=MAX(C2:C7)"},
        {"type": "commit", "cell": "E4"},
    ]},
    {"step": 3, "kind": "answer", "actions": [
        {"type": "select", "range": "E5"},
        {"type": "caption", "text": "MIN is the other side: the smallest number in the same list."},
        {"type": "type_formula", "cell": "E5", "text": "=MIN("},
        {"type": "type_formula", "cell": "E5", "text": "C2:C7)"},
        {"type": "commit", "cell": "E5"},
        {"type": "set_value", "cell": "E5", "value": "=MIN(C2:C7)"},
    ]},
    {"step": None, "kind": "tip", "actions": [
        {"type": "caption", "text": "Remember: MAX finds the largest, MIN the smallest. Same range, same shape."},
    ]},
]}


_SUMIFS_F2 = "=SUMIFS('Appointment Log'!F:F,'Appointment Log'!C:C,A2,'Appointment Log'!E:E,B2,'Appointment Log'!D:D,C2)"
_COUNTIFS_E2 = "=COUNTIFS('Appointment Log'!C:C,A2,'Appointment Log'!E:E,B2,'Appointment Log'!D:D,C2)"
# L10 seed, generated workbook: D2:D9 hold formulas (no values yet), E2 holds step 2's formula without the
# visit type (E3:E9 empty), F empty.
L10_WIDE = {"slides": [
    {"step": 0, "kind": "answer", "actions": [
        {"type": "select", "range": "D2"},
        {"type": "caption", "text": "COUNTIFS counts the rows that match the department and the status."},
        {"type": "type_formula", "cell": "D2", "text": "=COUNTIFS('Appointment Log'!C:C,A2,'Appointment Log'!E:E,B2)"},
        {"type": "commit", "cell": "D2"},
        {"type": "tick", "range": "D2:D9"},
    ]},
    {"step": 1, "kind": "mistake", "actions": [
        {"type": "select", "range": "E2"},
        {"type": "caption", "text": "This count also needs the visit type in column C."},
        {"type": "box", "range": "C2:C9", "color": "red", "label": "missing"},
    ]},
    {"step": 1, "kind": "answer", "actions": [
        {"type": "clear_marks"},
        {"type": "caption", "text": "Add a third pair: where the visit type is, and the visit type to match."},
        {"type": "type_formula", "cell": "E2", "text": _COUNTIFS_E2},
        {"type": "commit", "cell": "E2"},
        {"type": "fill", "from": "E2", "range": "E2:E9"},
    ]},
    {"step": 2, "kind": "answer", "actions": [
        {"type": "clear_marks"},
        {"type": "select", "range": "F2"},
        {"type": "caption", "text": "The amounts to add are in Billed Amount on the Appointment Log sheet."},
        {"type": "box", "range": "'Appointment Log'!F:F", "color": "amber", "label": "what to add"},
        {"type": "pause", "ms": 600},
        {"type": "caption", "text": "Then each condition: first the department from column A."},
        {"type": "box", "range": "A2:A9", "color": "blue", "label": "department"},
        {"type": "type_formula", "cell": "F2", "text": "=SUMIFS('Appointment Log'!F:F,"},
        {"type": "arrow", "from": "A2", "to": "F2", "color": "blue"},
        {"type": "type_formula", "cell": "F2", "text": "'Appointment Log'!C:C,A2,"},
        {"type": "caption", "text": "Then the status and the visit type, the same way."},
        {"type": "type_formula", "cell": "F2", "text": "'Appointment Log'!E:E,B2,'Appointment Log'!D:D,C2)"},
        {"type": "commit", "cell": "F2"},
        {"type": "fill", "from": "F2", "range": "F2:F9"},
        {"type": "caption", "text": "Tip: SUMIFS starts with what to add, then pairs of where and what."},
    ]},
]}
assert _SUMIFS_F2 == "".join(a["text"] for a in L10_WIDE["slides"][3]["actions"] if a["type"] == "type_formula")


def main(argv):
    rich, wide, l9 = "--rich" in argv, "--wide" in argv, "--l9" in argv
    args = [a for a in argv if a not in ("--rich", "--wide", "--l9")]
    seed_name = args[0]
    seed = json.loads((HERE / "seeds" / seed_name).read_text())
    result = seed["exercise_plan"]
    steps = result["exercise_plan"]["steps"]
    sheets = result["spreadsheet_data"]["sheets"]
    wb = build_univer_multi_sheet_workbook(sheets, workbook_name="Exercise")
    sizes = {wb["sheets"][sid]["name"]: (wb["sheets"][sid]["rowCount"], wb["sheets"][sid]["columnCount"])
             for sid in wb["sheetOrder"]}
    first = next(iter(sizes))
    raw = json.loads(Path(args[1]).read_text()) if len(args) > 1 else wb
    attempt = build_attempt(steps, raw, result.get("expected_values") or {}, [], first)
    out_dir = HERE / "fixtures"
    out_dir.mkdir(exist_ok=True)
    tag = seed_name.replace("seed-", "").replace("-v2.json", "")
    out = []
    if rich:
        errors = validate_script(L2_RICH, attempt, sizes)
        if errors:
            sys.exit("l2-rich script invalid: " + "; ".join(errors)
                     + " | statuses: " + str([a["status"] for a in attempt]))
        path = out_dir / "l2-rich.json"
        path.write_text(json.dumps(player_payload(L2_RICH, attempt, sizes, first)))
        out.append(str(path))
    elif wide:
        errors = validate_script(L10_WIDE, attempt, sizes)
        if errors:
            sys.exit("l10-wide script invalid: " + "; ".join(errors)
                     + " | statuses: " + str([a["status"] for a in attempt]))
        path = out_dir / "l10-wide.json"
        path.write_text(json.dumps(player_payload(L10_WIDE, attempt, sizes, first)))
        out.append(str(path))
    elif l9:
        logged = json.loads((HERE.parent / "fixtures" / "l9_chained_review.json").read_text())["logged_script"]
        errors = validate_script(logged, attempt, sizes)
        script = fallback_script(steps, attempt) if errors else logged
        path = out_dir / "l9-review.json"
        path.write_text(json.dumps(player_payload(script, attempt, sizes, first)))
        out += [str(path), "fallback" if errors else "llm"]
    else:
        path = out_dir / f"{tag}-fallback.json"
        path.write_text(json.dumps(player_payload(fallback_script(steps, attempt), attempt, sizes, first)))
        out.append(str(path))
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
