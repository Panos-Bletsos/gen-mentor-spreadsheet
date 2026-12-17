"""95% intervals (Wilson score interval) for the rates the other findings scripts print.

Usage: python3 rate_intervals.py REPO_ROOT ID1,ID2,...   (folder names under tester-logs/)

Read only, stdlib only. Counts nothing itself: it runs the other findings scripts as
subprocesses, once with all ids (pooled) and once per id (per person), and reads their output.
review_pace.py stops with an error when given one person who has no review of one kind, so its
per-person counts are read from the per-participant rows of the pooled run instead.
For each rate it prints the pooled count, its 95% Wilson interval, each person's count, and how
many people are above half; then checks that the per-person counts add up to the pooled count.

Each interval treats every counted item (step, reply, failed check, message, click) as
independent. Items from the same person are not, so the intervals are too narrow.
"""
from __future__ import annotations

import ast
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Step outcomes that analyze.per_steps can give (the `outcome = ...` lines in analyze.py).
OUTCOME_KEYS = frozenset({"answer_requested", "hint_alone", "no_hint_solved", "open_at_review", "open"})


# ---------------------------------------------------------------- interval

def wilson(k, n, conf=0.95):
    """Wilson score interval for k of n, as (low, high) between 0 and 1. None when n is 0."""
    if n == 0:
        return None
    z = statistics.NormalDist().inv_cdf(1 - (1 - conf) / 2)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    low = 0.0 if k == 0 else min(1.0, max(0.0, centre - half))
    high = 1.0 if k == n else min(1.0, max(0.0, centre + half))
    return low, high


# ---------------------------------------------------------------- parsers
# Each takes the full printed output of one script and returns (k, n). A missing line raises.

def _search(pattern, text, what):
    m = re.search(pattern, text, re.M)
    if not m:
        raise ValueError(f"{what}: line not found (pattern {pattern!r})")
    return m


def check_outcomes(total, outcomes):
    """Raise ValueError if an outcome key is unknown or the counts do not add up to the step total."""
    unknown = set(outcomes) - OUTCOME_KEYS
    if unknown:
        raise ValueError(f"student_progress.py: unknown step outcome(s) {sorted(unknown)}")
    if sum(outcomes.values()) != total:
        raise ValueError(f"student_progress.py: outcomes {outcomes} do not add up to {total} steps")


def _step_outcomes(text):
    m = _search(r"^Steps: (\d+), started (\d+), outcomes (\{.*\})$", text, "student_progress.py 'Steps:'")
    total = int(m.group(1))
    outcomes = ast.literal_eval(m.group(3))
    check_outcomes(total, outcomes)
    return total, outcomes


def parse_steps_solved(text):
    total, out = _step_outcomes(text)
    return out.get("no_hint_solved", 0) + out.get("hint_alone", 0), total


def parse_steps_no_hint(text):
    total, out = _step_outcomes(text)
    return out.get("no_hint_solved", 0), total


def parse_replies(text):
    m = _search(r"step solved within 180 s of the reply: (\d+) of (\d+)", text, "general_metrics.py replies")
    return int(m.group(1)), int(m.group(2))


def parse_messages(text):
    m = _search(r"messages that contain a cell reference or a formula: (\d+) of (\d+)", text,
                "general_metrics.py messages")
    return int(m.group(1)), int(m.group(2))


def parse_failed_again(text):
    n = _search(r"^Pooled, of (\d+) failed checks", text, "after_failed_check.py 'Pooled, of'")
    k = _search(r"^- again: (\d+)", text[n.end():], "after_failed_check.py '- again:'")
    return int(k.group(1)), int(n.group(1))


HELP_HEADER = "| who | steps started |"
HELP_COLUMN = "helped steps with 0 failed checks before help"


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_help_before_mistake(text):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(HELP_HEADER) and HELP_COLUMN in line:
            col = _cells(line).index(HELP_COLUMN)
            break
    else:
        raise ValueError(f"student_progress.py: help table header with {HELP_COLUMN!r} not found")
    for line in lines[i + 1:]:
        if line.startswith("| pooled |"):
            cells = _cells(line)
            if col >= len(cells):
                raise ValueError("student_progress.py: help table pooled row is too short")
            m = re.match(r"(\d+) of (\d+)", cells[col])
            if not m:
                raise ValueError(f"student_progress.py: cannot read {cells[col]!r} as 'k of n'")
            return int(m.group(1)), int(m.group(2))
    raise ValueError("student_progress.py: pooled row of the help table not found")


def parse_next_clicks(text):
    m = _search(r"^\s*ALL\s+\d+\s*\|.*\|\s*(\d+) of (\d+)", text, "review_pace.py 'ALL' row")
    return int(m.group(1)), int(m.group(2))


def parse_next_clicks_person(text, pid):
    """One participant's row of the review_pace.py table; the row label is 'p' + the id without a leading 'p'."""
    label = "p" + (pid[1:] if pid.startswith("p") else pid)
    m = _search(rf"^\s*{re.escape(label)}\s+\d+\s*\|.*\|\s*(\d+) of (\d+)", text,
                f"review_pace.py row {label!r}")
    return int(m.group(1)), int(m.group(2))


# ---------------------------------------------------------------- rates

# (label, one item is, script, parser, show "people above half", per-person parser or None).
# With None the script is run once per id and read with the same parser; otherwise the per-person
# parser reads each id's row from the pooled run.
RATES = [
    ("steps solved", "a step", "student_progress.py", parse_steps_solved, True, None),
    ("steps solved without a hint", "a step", "student_progress.py", parse_steps_no_hint, True, None),
    ("replies followed by a solve within 180 s", "a tutor reply on an open step", "general_metrics.py",
     parse_replies, True, None),
    ("failed checks followed by checking again without help", "a failed check started with Check my work",
     "after_failed_check.py", parse_failed_again, True, None),
    ("helped steps with no failed check before the help", "a step with help (hint or chat)",
     "student_progress.py", parse_help_before_mistake, True, None),
    ("messages with a cell reference or formula", "a student message", "general_metrics.py", parse_messages,
     False, None),
    ("Next clicks within 2 s", "a Next click in the answer review", "review_pace.py", parse_next_clicks, True,
     parse_next_clicks_person),
]


# ---------------------------------------------------------------- formatting and checks

def pct(x):
    return f"{100 * x:.1f}%"


def people_above_half(per_person):
    above = sum(1 for k, n in per_person if n and k / n > 0.5)
    return f"{above} of {len(per_person)}"


def format_row(label, item, pooled, per_person, show_above_half):
    k, n = pooled
    iv = wilson(k, n)
    share = f"{k} of {n} ({pct(k / n)})" if n else f"{k} of 0"
    interval = f"{pct(iv[0])} to {pct(iv[1])}" if iv else "-"
    people = ", ".join(f"{a}/{b}" for a, b in per_person)
    above = people_above_half(per_person) if show_above_half else "-"
    return f"| {label} | {item} | {share} | {interval} | {people} | {above} |"


def add_up_problem(pooled, per_person):
    """None if the per-person counts add up to the pooled count, else a message with the numbers."""
    k = sum(a for a, _ in per_person)
    n = sum(b for _, b in per_person)
    if (k, n) == tuple(pooled):
        return None
    return f"per person {k} of {n}, pooled {pooled[0]} of {pooled[1]}"


# ---------------------------------------------------------------- running the scripts

def run_script(name, root, ids):
    """Run one findings script with the given ids and return its stdout. Raise on a non-zero exit."""
    cmd = [sys.executable, str(HERE / name), root, ",".join(ids)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{name} {root} {','.join(ids)} exited with {r.returncode}:\n{r.stderr}")
    return r.stdout


def main(argv):
    if len(argv) < 3 or not argv[2].strip():
        print("Usage: python3 rate_intervals.py REPO_ROOT ID1,ID2,...", file=sys.stderr)
        return 2
    root = argv[1]
    ids = [x.strip() for x in argv[2].split(",") if x.strip()]

    scripts = sorted({r[2] for r in RATES})
    per_id_scripts = sorted({r[2] for r in RATES if r[5] is None})
    pooled_out = {s: run_script(s, root, ids) for s in scripts}
    person_out = {(s, i): run_script(s, root, [i]) for s in per_id_scripts for i in ids}

    print("Rates with a 95% interval (Wilson score interval)")
    print()
    print("Each interval treats every counted item (step, reply, failed check, message, click) as independent.")
    print("Items from the same person are not independent, so the true uncertainty is larger than shown.")
    print("Whether 50% lies inside a 95% interval is the same as a two-sided 5% test against half.")
    print(f"Per-person counts are given next to each pooled rate, in the order the ids were given ({len(ids)} people).")
    print()
    print("| rate | one item is | pooled | 95% interval | per person | people above half |")
    print("|---|---|---|---|---|---|")
    problems = []
    for label, item, script, parser, show, person_parser in RATES:
        try:
            pooled = parser(pooled_out[script])
            if person_parser is None:
                per_person = [parser(person_out[(script, i)]) for i in ids]
            else:
                per_person = [person_parser(pooled_out[script], i) for i in ids]
        except ValueError as e:
            raise ValueError(f"{script}: {e}") from e
        print(format_row(label, item, pooled, per_person, show))
        p = add_up_problem(pooled, per_person)
        if p:
            problems.append(f"{label}: {p}")
    print()
    if problems:
        print("per-person counts add up to the pooled count: NO")
        for p in problems:
            print(f"- {p}")
        return 1
    print("per-person counts add up to the pooled count: yes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
