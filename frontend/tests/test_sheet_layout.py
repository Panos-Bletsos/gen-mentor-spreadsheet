import copy
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils import sheet_data_parser  # noqa: E402
from utils.sheet_data_parser import MAX_W, build_univer_multi_sheet_workbook  # noqa: E402
from utils.step_check import snapshot_cells  # noqa: E402

SHEETS = [
    {"name": "Log", "cells": {"A1": "Date", "B1": "Billed Amount", "C1": "Note",
                              "A2": "2026-03-02", "B2": 185, "C2": "ok",
                              "A3": "2026-03-03", "B3": 95.5, "C3": "=B2+B3"}},
    {"name": "Summary", "cells": {"A1": "Department", "B1": "Dept/Status/Type Appointment Count Billed Total",
                                  "A2": "Primary Care", "B2": "=COUNTIFS(Log!B:B,A2)"}},
]


def _plain(monkeypatch):
    monkeypatch.setattr(sheet_data_parser, "_sheet_layout", lambda cell_data: {})
    return build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS))


def _strip_styles(wb):
    wb = copy.deepcopy(wb)
    for sheet in wb["sheets"].values():
        for row in sheet["cellData"].values():
            for cell in row.values():
                cell.pop("s", None)
    return wb


def test_layout_is_deterministic():
    a = json.dumps(build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS)))
    b = json.dumps(build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS)))
    assert a == b


def test_layout_keeps_values_and_formulas(monkeypatch):
    styled = build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS))
    plain = _plain(monkeypatch)
    for sid, sheet in plain["sheets"].items():
        assert _strip_styles(styled)["sheets"][sid]["cellData"] == sheet["cellData"]
    assert snapshot_cells(styled) == snapshot_cells(plain)


def test_header_frozen_and_bold():
    wb = build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS))
    for sheet in wb["sheets"].values():
        assert sheet["freeze"]["ySplit"] == 1
        assert all(c["s"]["bl"] == 1 for c in sheet["cellData"]["0"].values())


def test_long_header_capped_and_wrapped():
    summary = build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS))["sheets"]["sheet2"]
    assert summary["columnData"]["1"]["w"] <= MAX_W
    assert summary["cellData"]["0"]["1"]["s"]["tb"] == 3
    assert summary["rowData"]["0"]["h"] == 40


def test_money_column_number_format():
    log = build_univer_multi_sheet_workbook(copy.deepcopy(SHEETS))["sheets"]["sheet1"]
    assert log["cellData"]["1"]["1"]["s"] == {"n": {"pattern": "#,##0.00"}}
    assert "s" not in log["cellData"]["1"]["2"]  # text column untouched


def _wb(n_rows):
    cells = {f"A{r}": f"x{r}" for r in range(1, n_rows + 1)}
    return build_univer_multi_sheet_workbook([{"name": "S", "cells": cells}])


def test_frame_height_deterministic_and_grows():
    from utils.sheet_data_parser import frame_height
    assert frame_height(_wb(13), []) == frame_height(_wb(13), [])
    assert frame_height(_wb(14), []) > frame_height(_wb(13), [])


def test_frame_height_clamped():
    from utils.sheet_data_parser import FRAME_MAX, FRAME_MIN, frame_height
    assert frame_height(_wb(1), []) == FRAME_MIN
    assert frame_height(_wb(10), []) == FRAME_MIN == 480  # short sheets still leave the tutor panel room
    assert frame_height(_wb(200), []) == FRAME_MAX


def test_frame_height_counts_step_cell_below_data():
    from utils.sheet_data_parser import frame_height
    steps = [{"cells": ["E14"]}]
    assert frame_height(_wb(8), steps) == frame_height(_wb(14), [])
    assert frame_height(_wb(8), [{"cells": ["S!B14"]}]) == frame_height(_wb(14), [])


def test_frame_height_tall_header_on_first_sheet_only():
    from utils.sheet_data_parser import frame_height
    long_header = "Dept/Status/Type Appointment Count Billed Total"
    rows = {f"A{r}": "x" for r in range(2, 15)}
    tall = build_univer_multi_sheet_workbook([{"name": "S", "cells": {"A1": long_header, **rows}}])
    short = build_univer_multi_sheet_workbook([{"name": "S", "cells": {"A1": "Date", **rows}}])
    assert frame_height(tall, []) == frame_height(short, []) + 16
    both = build_univer_multi_sheet_workbook([{"name": "S", "cells": {"A1": "Date", **rows}},
                                              {"name": "T", "cells": {"A1": long_header}}])
    assert frame_height(both, []) == frame_height(short, [])
