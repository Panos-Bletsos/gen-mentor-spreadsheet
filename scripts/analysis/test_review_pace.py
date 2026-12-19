"""Tests for findings/review_pace.py: the pace of the Next clicks (wait, draw time, caption words).
The clicks and slides are made up."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "findings"))
# The findings scripts read the repo root and the ids from sys.argv when imported.
_argv = sys.argv
sys.argv = ["review_pace.py", str(HERE.parents[1]), "p1"]
try:
    import review_pace as rp  # noqa: E402
finally:
    sys.argv = _argv


def cap(text):
    return {"type": "caption", "text": text}


SLIDES = [
    {"actions": [{"type": "select", "range": "B2"}, cap("Start with the price in B2"), {"type": "box", "label": "price"},
                 cap("Then multiply by the rate")]},
    {"actions": [cap("Done")]},
]


def nxt(slide, beat, ready_ms, wait_ms):
    return {"type": "next_clicked", "slide": slide, "beat": beat, "ready_ms": ready_ms, "wait_ms": wait_ms}


def test_caption_words_per_beat():
    assert rp.caption_words(SLIDES, 0, 0) == 6
    assert rp.caption_words(SLIDES, 0, 1) == 5
    assert rp.caption_words(SLIDES, 1, 0) == 1
    assert rp.caption_words(SLIDES, 1, 1) is None      # no such caption


def test_clicks_in_seconds():
    clicks = rp.clicks_of([nxt(0, 0, 2000, 500), nxt(0, 1, 1500, 4000)], SLIDES)
    assert clicks == [{"wait": 0.5, "draw": 2.0, "words": 6}, {"wait": 4.0, "draw": 1.5, "words": 5}]


def test_dist_gives_count_median_quartiles_min_max():
    assert rp.dist([5, 1, 3, 2, 4]) == "  5 | 3.0 | 2.0 | 4.0 | 1.0 | 5.0"
    assert rp.dist([1, 2, 3, 4]) == "  4 | 2.5 | 1.8 | 3.2 | 1.0 | 4.0"
    assert rp.dist([7]) == "  1 | 7.0 | 7.0 | 7.0 | 7.0 | 7.0"
    assert rp.dist([]) == "0 | n/a"


def test_pace_rows_per_participant_add_up_to_all_clicks():
    a = rp.clicks_of([nxt(0, 0, 2000, 500), nxt(0, 1, 1000, 1500), nxt(1, 0, 600, 100)], SLIDES)
    b = rp.clicks_of([nxt(0, 0, 3000, 9000), nxt(1, 0, 1000, 7000)], SLIDES)
    lines = rp.pace([("p1", a), ("p2", b), ("ALL", a + b)])
    assert lines[1].startswith("wait before Next")
    assert lines[3:6] == ["  p1      3 | 0.5 | 0.3 | 1.0 | 0.1 | 1.5",
                          "  p2      2 | 8.0 | 7.5 | 8.5 | 7.0 | 9.0",
                          "  ALL     5 | 1.5 | 0.5 | 7.0 | 0.1 | 9.0"]
    counts = [[int(re.match(r"\s+\S+\s+(\d+) \|", row).group(1)) for row in lines[k:k + 3]] for k in (3, 8, 13)]
    assert counts == [[3, 2, 5]] * 3
    assert lines[13 + 2] == "  ALL     5 | 2.5 | 2.5 | 8.0 | 0.7 | 12.0"      # draw plus wait
    assert lines[-1] == "words per caption (one caption per click): median 5, range 1 to 6 (n=5)"


def test_pace_with_no_clicks():
    lines = rp.pace([("p1", []), ("ALL", [])])
    assert lines[3] == "  p1    0 | n/a"
    assert lines[-1].endswith("n=0")
