#!/usr/bin/env python3
"""Descriptive analyses of the participants' Doing lessons.

1. Learning over the lessons: per Doing lesson, by the order the student did it (1st..5th, by lesson_started)
   and by lesson number.
2. Mistake rates by type: failed step_checked events by status, and by cell-level kind.
3. Help-seeking style: per started step, time to first help, failed checks before help, help before any
   formula, fast repeated checks.
4. Steps by outcome and help, and failed checks by status, each pooled and per participant, with
   rows that add up to the steps or the failed checks.

Stdlib only. Reuses scripts/analysis/analyze.py (per_steps, active_ms, expand, first_try) so step rows,
"started", "solved" and "solved without hint" match steps.csv. Events with try >= 2 are dropped.

Definitions
- Kept exercise: the one per lesson that analyze.per_steps keeps.
- Step start S (as analyze.py): exercise_ready for step 1; else the first step_solved (or
  answer_requested) of the step before. Unknown when the step before was never solved.
- Step end: first step_solved of the step; else the exercise's first review_requested (step open at review).
- Time on a step: active_ms(S, end) from analyze.py, gaps of more than 5 min with no event count 0.
- Failed check: a step_checked whose status is wrong_function, wrong_value, wrong_range, no_formula or partly.
  "empty" (all cells cleared) is not counted as a check result.
- Solved on first check: the step's first non-empty step_checked has status correct.
- Hint for step i: hint_requested with step == i. Chat for step i: user chat_message, where=exercise,
  with step == i (the step that was open when the message was sent).
- First help: earliest hint or chat for step i at or after S.
- Fast repeated check: a step_checked with trigger=button that comes less than 10 s after a failed
  step_checked of the same step.
- Step with help (part 4): a step with a first help. Solved with no help: solved, no first help.
  Solved after help: solved, with a first help. Not solved: no step_solved (open at the review, or
  never started). Help before any failed check: no failed check of the step is earlier than its first
  help; otherwise the help came after a failed check.

Usage: python3 student_progress.py [REPO_ROOT [ID1,ID2,...]]   (folder names under tester-logs/; all if none)
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
import analyze  # noqa: E402
from cw_common import PIDS as _IDS  # noqa: E402

PIDS = ["p" + p for p in _IDS]
FAILED = ("wrong_function", "wrong_value", "wrong_range", "no_formula", "partly")
CELL_KINDS = ("wrong_function", "wrong_value", "wrong_range", "no_formula")
FAST_S = 10
BURST_MS = 2000


def pct(n, d):
    return f"{n} of {d} ({100 * n / d:.0f}%)" if d else f"{n} of 0"


def per(n, d, nd=2):
    return f"{n}/{d} = {n / d:.{nd}f}" if d else f"{n}/0"


def mm(xs, nd=2):
    xs = [x for x in xs if x is not None]
    if not xs:
        return "n/a"
    return f"mean {statistics.mean(xs):.{nd}f}, median {statistics.median(xs):.{nd}f} (n={len(xs)})"


def load(pid, bands):
    events = analyze.first_try(analyze.load(ROOT / "tester-logs" / pid))
    rows = analyze.per_steps(events, bands)
    times = sorted(e["t_ms"] for e in events)
    kept = {r["exercise"] for r in rows}
    ready = {e["exercise"]: e for e in events if e["type"] == "exercise_ready" and e.get("exercise") in kept}
    started = {e["lesson"]: e["t_ms"] for e in events if e["type"] == "lesson_started"}
    doing = sorted({r["lesson"] for r in rows}, key=lambda L: started.get(L, 0))
    order = {L: k + 1 for k, L in enumerate(doing)}
    all_order = [L for L, _ in sorted(started.items(), key=lambda x: x[1])]
    steps = []
    for r in rows:
        ex, i = r["exercise"], r["step"] - 1
        mine = [e for e in events if e.get("exercise") == ex]
        rd = ready[ex]
        spec = {s.get("index"): s for s in rd.get("steps") or []}.get(i, {})
        cells = {(spec.get("sheet"), c) for cell in spec.get("cells") or [] for c in analyze.expand(cell)}
        solved_t = {}
        for e in mine:
            if e["type"] in ("step_solved", "answer_requested"):
                solved_t.setdefault(e.get("step"), e["t_ms"])
        S = rd["t_ms"] if i == 0 else solved_t.get(i - 1)
        rev = next((e["t_ms"] for e in mine if e["type"] == "review_requested"), None)
        sol = next((e["t_ms"] for e in mine if e["type"] == "step_solved" and e.get("step") == i), None)
        end = sol if sol is not None else rev
        checks = [e for e in mine if e["type"] == "step_checked" and e.get("step") == i]
        nonempty = [c for c in checks if c.get("status") != "empty"]
        failed = [c for c in checks if c.get("status") in FAILED]
        hints = [e for e in mine if e["type"] == "hint_requested" and e.get("step") == i]
        chats = [e for e in mine if e["type"] == "chat_message" and e.get("role") == "user"
                 and e.get("where") == "exercise" and e.get("step") == i]
        helps = sorted([("hint", e["t_ms"]) for e in hints] + [("chat", e["t_ms"]) for e in chats], key=lambda x: x[1])
        first_help = next((h for h in helps if S is not None and h[1] >= S), None) if S is not None else (helps[0] if helps else None)
        formulas = [e for e in mine if e["type"] == "cell_edit" and e.get("is_formula")
                    and (e.get("sheet"), str(e.get("cell")).upper()) in cells]
        fast = 0
        for a, b in zip(checks, checks[1:]):
            if a.get("status") in FAILED and b.get("trigger") == "button" and b["t_ms"] - a["t_ms"] < FAST_S * 1000:
                fast += 1
        btn_gaps = [(b["t_ms"] - a["t_ms"]) / 1000 for a, b in zip(checks, checks[1:])
                    if a.get("status") in FAILED and b.get("trigger") == "button"]
        # formula-edit bursts in the step's cells between S and end (a fill-down = one burst; new burst after > 2 s)
        win = [f["t_ms"] for f in formulas if S is not None and f["t_ms"] >= S and (end is None or f["t_ms"] <= end)]
        bursts = []
        for t in win:
            if not bursts or t - bursts[-1][1] > BURST_MS:
                bursts.append([t, t])
            else:
                bursts[-1][1] = t
        last_by_cell, reedits = {}, []
        for f in formulas:
            if S is None or f["t_ms"] < S or (end is not None and f["t_ms"] > end):
                continue
            k = (f.get("sheet"), str(f.get("cell")).upper())
            if k in last_by_cell and last_by_cell[k]["content"] != f.get("content"):
                reedits.append((f["t_ms"] - last_by_cell[k]["t_ms"]) / 1000)
            last_by_cell[k] = {"t_ms": f["t_ms"], "content": f.get("content")}
        burst_gaps = [(b[0] - a[1]) / 1000 for a, b in zip(bursts, bursts[1:])]
        steps.append({
            "pid": pid, "lesson": r["lesson"], "band": r["band"], "order": order[r["lesson"]], "step": i,
            "started": r["started"] == "yes", "solved": r["solved"] == "yes", "no_hint": r["solved_no_hint"] == "yes",
            "outcome": r["outcome"], "mistakes_col": r["mistakes"].split(),
            "first_check_ok": bool(nonempty) and nonempty[0].get("status") == "correct",
            "n_checks": len(nonempty), "n_failed": len(failed), "n_hints": len(hints), "n_chats": len(chats),
            "S": S, "end": end,
            "active_s": (analyze.active_ms(times, S, end)[0] / 1000) if S is not None and end is not None else None,
            "first_help": first_help,
            "help_s": (analyze.active_ms(times, S, first_help[1])[0] / 1000) if first_help and S is not None else None,
            "failed_before_help": sum(1 for c in failed if first_help and c["t_ms"] < first_help[1]),
            "formula_before_help": any(f["t_ms"] < first_help[1] for f in formulas) if first_help else None,
            "fast": fast, "btn_gaps": btn_gaps,
            "checks": checks, "bursts": len(bursts), "reedits": reedits, "burst_gaps": burst_gaps,
        })
    chats_all = sum(1 for e in events if e["type"] == "chat_message" and e.get("role") == "user"
                    and e.get("where") == "exercise" and e.get("exercise") in kept)
    return steps, doing, all_order, chats_all


def measures(ss):
    """Totals over a list of step dicts (all steps of the lessons, started or not)."""
    st = [s for s in ss if s["started"]]
    timed = [s for s in st if s["active_s"] is not None]
    return {
        "steps": len(ss), "started": len(st),
        "first_ok": sum(s["first_check_ok"] for s in st), "no_hint": sum(s["no_hint"] for s in st),
        "solved": sum(s["solved"] for s in st),
        "hints": sum(s["n_hints"] for s in ss), "chats": sum(s["n_chats"] for s in ss),
        "failed": sum(s["n_failed"] for s in ss),
        "secs": sum(s["active_s"] for s in timed), "timed": len(timed),
    }


def mrow(label, m):
    mins = f"{m['secs'] / 60 / m['timed']:.1f} (n={m['timed']})" if m["timed"] else "n/a"
    return (f"| {label} | {m['started']} | {pct(m['first_ok'], m['started'])} | {pct(m['no_hint'], m['started'])} | "
            f"{per(m['hints'], m['started'])} | {per(m['chats'], m['started'])} | {per(m['failed'], m['started'])} | "
            f"{mins} |")


HEAD = ("| {} | steps started | solved on first check | solved, no hint | hints/step | chat msgs/step | "
        "failed checks/step | active min/step |\n|---|---|---|---|---|---|---|---|")


def part1(all_steps, orders, all_orders, chats_all):
    out = ["## 1. Learning over the lessons", ""]
    out.append("Doing-lesson order (by lesson_started) and full lesson order:")
    for pid in PIDS:
        out.append(f"- {pid}: Doing {' '.join(orders[pid])}; all lessons {' '.join(all_orders[pid])}")
    out.append("")
    n_attr = sum(s["n_chats"] for s in all_steps)
    out.append(f"Exercise chat messages from students: {sum(chats_all.values())}; tied to a step by the step "
               f"field: {n_attr} (the rest were sent after the last step was solved).")
    out.append("")
    out.append("### Pooled, by order position")
    out.append(HEAD.format("order"))
    for k in range(1, 6):
        out.append(mrow(str(k), measures([s for s in all_steps if s["order"] == k])))
    out.append(mrow("all", measures(all_steps)))
    out.append("")
    out.append("### Pooled, by lesson number")
    out.append(HEAD.format("lesson"))
    for L in [f"L{n}" for n in range(1, 11)]:
        out.append(mrow(L, measures([s for s in all_steps if s["lesson"] == L])))
    out.append("")
    out.append("### Pooled, by band")
    out.append(HEAD.format("band"))
    for b in ("Foundational", "Intermediate", "Advanced"):
        out.append(mrow(b, measures([s for s in all_steps if s["band"] == b])))
    out.append("")
    out.append("### Per participant, by order position (lesson in brackets)")
    for pid in PIDS:
        out.append(f"\n{pid}")
        out.append(HEAD.format("order"))
        for k, L in enumerate(orders[pid], 1):
            out.append(mrow(f"{k} ({L})", measures([s for s in all_steps if s["pid"] == pid and s["order"] == k])))
    out.append("")
    out.append("### First two vs last two Doing lessons, per participant (rate per started step)")
    out.append("| pid | first-check 1-2 | first-check 4-5 | no-hint 1-2 | no-hint 4-5 | help(h+c)/step 1-2 | help/step 4-5 |")
    out.append("|---|---|---|---|---|---|---|")
    deltas = defaultdict(list)
    for pid in PIDS:
        a = measures([s for s in all_steps if s["pid"] == pid and s["order"] in (1, 2)])
        b = measures([s for s in all_steps if s["pid"] == pid and s["order"] in (4, 5)])
        out.append(f"| {pid} | {pct(a['first_ok'], a['started'])} | {pct(b['first_ok'], b['started'])} | "
                   f"{pct(a['no_hint'], a['started'])} | {pct(b['no_hint'], b['started'])} | "
                   f"{per(a['hints'] + a['chats'], a['started'])} | {per(b['hints'] + b['chats'], b['started'])} |")
        deltas["first"].append(b["first_ok"] / b["started"] - a["first_ok"] / a["started"])
        deltas["nohint"].append(b["no_hint"] / b["started"] - a["no_hint"] / a["started"])
        deltas["help"].append((b["hints"] + b["chats"]) / b["started"] - (a["hints"] + a["chats"]) / a["started"])
    out.append("")
    for k, lab in (("first", "solved on first check"), ("nohint", "solved without hint"), ("help", "hints+chats per step")):
        ups = sum(d > 0 for d in deltas[k]); downs = sum(d < 0 for d in deltas[k])
        out.append(f"- Change in {lab} (4-5 minus 1-2): up for {ups}, down for {downs}, same for {len(PIDS) - ups - downs}; "
                   f"{mm(deltas[k])}")
    out.append("")
    out.append("### Per-person rates by order position (mean and median over participants)")
    out.append("| order | solved on first check | solved, no hint | hints/step | chats/step | failed/step |")
    out.append("|---|---|---|---|---|---|")
    for k in range(1, 6):
        vals = defaultdict(list)
        for pid in PIDS:
            m = measures([s for s in all_steps if s["pid"] == pid and s["order"] == k])
            if not m["started"]:
                continue
            for key in ("first_ok", "no_hint", "hints", "chats", "failed"):
                vals[key].append(m[key] / m["started"])
        out.append(f"| {k} | " + " | ".join(mm(vals[key]) for key in ("first_ok", "no_hint", "hints", "chats", "failed")) + " |")
    return out


def part2(all_steps):
    out = ["## 2. Mistake rates by type", ""]
    checks = [(s, c) for s in all_steps for c in s["checks"]]
    st = Counter(c.get("status") for _, c in checks)
    trig = Counter((c.get("trigger"), c.get("status") in FAILED) for _, c in checks)
    out.append(f"All step_checked events (kept exercises, try < 2): {len(checks)}. By status: "
               + ", ".join(f"{k} {v}" for k, v in st.most_common()) + ".")
    out.append(f"By trigger: button {trig[('button', True)] + trig[('button', False)]} "
               f"(failed {trig[('button', True)]}), auto {trig[('auto', True)] + trig[('auto', False)]} "
               f"(failed {trig[('auto', True)]}).")
    failed = [(s, c) for s, c in checks if c.get("status") in FAILED]
    out.append("")

    def table(label, keyf, keys):
        rows = [f"| {label} | failed checks | " + " | ".join(FAILED) + " | cells wrong_range in a check whose status is not wrong_range |",
                "|---" * (3 + len(FAILED)) + "|"]
        for k in keys:
            sub = [c for s, c in failed if keyf(s) == k]
            cnt = Counter(c.get("status") for c in sub)
            hidden = sum(1 for c in sub if c.get("status") != "wrong_range" and "wrong_range" in (c.get("cells") or {}).values())
            rows.append(f"| {k} | {len(sub)} | " + " | ".join(pct(cnt[f], len(sub)) for f in FAILED) + f" | {hidden} |")
        return rows

    out.append("### Status of failed checks (step level; status = first of wrong_function, wrong_value, wrong_range, no_formula found in the step's cells)")
    out += table("pooled", lambda s: "all", ["all"])
    out.append("")
    out += table("lesson", lambda s: s["lesson"], [f"L{n}" for n in range(1, 11)])
    out.append("")
    out += table("band", lambda s: s["band"], ["Foundational", "Intermediate", "Advanced"])
    out.append("")
    out += table("pid", lambda s: s["pid"], PIDS)
    out.append("")
    # cell level: every wrong cell in a failed check
    cell = Counter(v for _, c in failed for v in (c.get("cells") or {}).values() if v in CELL_KINDS)
    tot = sum(cell.values())
    out.append(f"Cell level: wrong cells over all failed checks: {tot}. "
               + ", ".join(f"{k} {pct(cell[k], tot)}" for k in CELL_KINDS) + ".")
    with_kind = Counter()
    for s, c in failed:
        for k in set(v for v in (c.get("cells") or {}).values() if v in CELL_KINDS):
            with_kind[k] += 1
    out.append(f"Failed checks with at least one cell of each kind (a check can have more than one): "
               + ", ".join(f"{k} {pct(with_kind[k], len(failed))}" for k in CELL_KINDS) + ".")
    out.append("")
    # steps.csv mistakes column
    st_started = [s for s in all_steps if s["started"]]
    any_m = [s for s in st_started if s["mistakes_col"]]
    out.append(f"Steps (mistakes column, as steps.csv): started steps with any mistake {pct(len(any_m), len(st_started))}. "
               "Started steps with each kind: "
               + ", ".join(f"{k} {pct(sum(k in s['mistakes_col'] for s in st_started), len(st_started))}" for k in CELL_KINDS) + ".")
    for band in ("Foundational", "Intermediate", "Advanced"):
        b = [s for s in st_started if s["band"] == band]
        out.append(f"- {band}: any mistake {pct(sum(bool(s['mistakes_col']) for s in b), len(b))}; "
                   + ", ".join(f"{k} {sum(k in s['mistakes_col'] for s in b)}" for k in CELL_KINDS))
    out.append("")
    out.append("Per-person share of failed checks that are wrong_value (mean and median over participants): "
               + mm([Counter(c.get("status") for s, c in failed if s["pid"] == p)["wrong_value"]
                     / max(1, sum(1 for s, _ in failed if s["pid"] == p)) for p in PIDS]))
    # steps that solved with failed checks
    solved = [s for s in st_started if s["solved"]]
    out.append(f"Solved steps with at least one logged failed check: {pct(sum(s['n_failed'] > 0 for s in solved), len(solved))}; "
               f"open steps with at least one: {pct(sum(s['n_failed'] > 0 for s in st_started if not s['solved']), sum(not s['solved'] for s in st_started))}.")
    return out


def part3(all_steps):
    out = ["## 3. Help-seeking style", ""]
    st = [s for s in all_steps if s["started"]]
    nos = [s for s in st if s["S"] is None]
    out.append(f"Started steps: {len(st)}. Step start unknown (step before never solved): {len(nos)}.")
    hs = [s for s in st if s["first_help"]]
    out.append(f"Started steps with help (hint or exercise chat) at or after the step start: {pct(len(hs), len(st))}. "
               f"First help was a hint on {sum(s['first_help'][0] == 'hint' for s in hs)}, a chat message on "
               f"{sum(s['first_help'][0] == 'chat' for s in hs)}.")
    out.append("")
    hdr = ("| who | steps started | steps with help | median s to first help | failed checks before first help (per helped step) "
           "| helped steps with 0 failed checks before help | help before any formula in the step's cells | "
           "steps with a fast repeated check | fast repeated checks / button checks after a fail |")
    out += [hdr, "|---" * 9 + "|"]
    pp = defaultdict(list)

    def row(label, ss):
        h = [s for s in ss if s["first_help"]]
        secs = [s["help_s"] for s in h if s["help_s"] is not None]
        fb = sum(s["failed_before_help"] for s in h)
        zero = sum(s["failed_before_help"] == 0 for s in h)
        nf = sum(s["formula_before_help"] is False for s in h)
        fast_steps = sum(s["fast"] > 0 for s in ss)
        fast = sum(s["fast"] for s in ss)
        after_fail = sum(len(s["btn_gaps"]) for s in ss)
        med = f"{statistics.median(secs):.0f} (n={len(secs)})" if secs else "n/a"
        return (f"| {label} | {len(ss)} | {pct(len(h), len(ss))} | {med} | {per(fb, len(h))} | {pct(zero, len(h))} | "
                f"{pct(nf, len(h))} | {pct(fast_steps, len(ss))} | {per(fast, after_fail)} |"), h, secs, fb, zero, nf, fast_steps, fast, after_fail

    for pid in PIDS:
        ss = [s for s in st if s["pid"] == pid]
        line, h, secs, fb, zero, nf, fsteps, fast, af = row(pid, ss)
        out.append(line)
        pp["help_share"].append(len(h) / len(ss))
        pp["med_s"].append(statistics.median(secs) if secs else None)
        pp["fb"].append(fb / len(h) if h else None)
        pp["nf"].append(nf / len(h) if h else None)
        pp["fast_steps"].append(fsteps / len(ss))
    out.append(row("pooled", st)[0])
    out.append("")
    out.append("Mean and median of the per-person values:")
    out.append(f"- share of started steps with help: {mm(pp['help_share'])}")
    out.append(f"- per-person median seconds from step start to first help: {mm(pp['med_s'], 0)}")
    out.append(f"- failed checks before first help, per helped step: {mm(pp['fb'])}")
    out.append(f"- share of helped steps where help came before any formula: {mm(pp['nf'])}")
    out.append(f"- share of started steps with a fast repeated check: {mm(pp['fast_steps'])}")
    out.append("")
    secs = sorted(s["help_s"] for s in st if s["help_s"] is not None)
    out.append("Pooled seconds from step start to first help: "
               + (f"n={len(secs)}, quartiles {[round(x) for x in statistics.quantiles(secs, n=4, method='inclusive')]}, "
                  f"min {secs[0]:.0f}, max {secs[-1]:.0f}" if len(secs) > 1 else "n/a"))
    gaps = sorted(g for s in st for g in s["btn_gaps"])
    out.append(f"Gaps from a failed check to the next button check on the same step: n={len(gaps)}, "
               f"under 10 s {sum(g < 10 for g in gaps)}, 10-30 s {sum(10 <= g < 30 for g in gaps)}, "
               f"30 s or more {sum(g >= 30 for g in gaps)}"
               + (f", median {statistics.median(gaps):.0f} s" if gaps else ""))
    bt = sum(s["bursts"] for s in st)
    btn = sum(1 for s in st for c in s["checks"] if c.get("trigger") == "button")
    bg = sorted(g for s in st for g in s["burst_gaps"])
    out.append(f"Proxy for unlogged tries: formula-edit bursts in the step's own cells from step start to step end "
               f"(edits less than 2 s apart = one burst): {bt} on {len(st)} started steps ({bt / len(st):.2f} per step), "
               f"against {btn} logged button checks on these steps. Gaps between bursts on the same step: n={len(bg)}, "
               f"under 10 s {sum(g < 10 for g in bg)}, 10-30 s {sum(10 <= g < 30 for g in bg)}, 30 s or more {sum(g >= 30 for g in bg)}"
               + (f", median {statistics.median(bg):.0f} s" if bg else ""))
    for pid in PIDS:
        ps = [s for s in st if s["pid"] == pid]
        g = [x for s in ps for x in s["burst_gaps"]]
        out.append(f"- {pid}: bursts {sum(s['bursts'] for s in ps)} on {len(ps)} steps; burst gaps under 10 s "
                   f"{sum(x < 10 for x in g)} of {len(g)}; steps with 3 or more bursts {sum(s['bursts'] >= 3 for s in ps)}")
    re_all = [g for s in st for g in s["reedits"]]
    out.append(f"Same-cell rewrites (a formula cell in the step changed to a different formula, from step start to step end): "
               f"{len(re_all)}; under 10 s after the cell's previous formula {sum(g < 10 for g in re_all)}; "
               f"steps with at least one rewrite under 10 s {pct(sum(any(g < 10 for g in s['reedits']) for s in st), len(st))}")
    for pid in PIDS:
        ps = [s for s in st if s["pid"] == pid]
        g = [x for s in ps for x in s["reedits"]]
        out.append(f"- {pid}: rewrites {len(g)}, under 10 s {sum(x < 10 for x in g)}; steps with a rewrite under 10 s "
                   f"{pct(sum(any(x < 10 for x in s['reedits']) for s in ps), len(ps))}")
    fast_list = [(s["pid"], s["lesson"], s["step"], s["fast"]) for s in st if s["fast"]]
    out.append(f"Steps with a fast repeated check (pid, lesson, step index 0-based, count): {fast_list}")
    out.append("")
    out.append("Help before any formula, by order position (pooled):")
    for k in range(1, 6):
        h = [s for s in st if s["order"] == k and s["first_help"]]
        out.append(f"- order {k}: {pct(sum(s['formula_before_help'] is False for s in h), len(h))} of helped steps; "
                   f"helped steps {pct(len(h), sum(1 for s in st if s['order'] == k))} of started")
    out.append("")
    out.append("Help before any formula, first help kind, per participant:")
    for pid in PIDS:
        h = [s for s in st if s["pid"] == pid and s["first_help"] and s["formula_before_help"] is False]
        out.append(f"- {pid}: {len(h)} steps; via hint {sum(s['first_help'][0] == 'hint' for s in h)}, "
                   f"via chat {sum(s['first_help'][0] == 'chat' for s in h)}")
    return out


def help_split(ss):
    """Counts over a list of step dicts (started or not). The three outcomes add up to "steps";
    "help before a failed check" and "help after a failed check" add up to "with help"."""
    helped = [s for s in ss if s["first_help"]]
    before = sum(s["failed_before_help"] == 0 for s in helped)
    return {
        "steps": len(ss),
        "solved, no help": sum(s["solved"] and not s["first_help"] for s in ss),
        "solved after help": sum(s["solved"] and bool(s["first_help"]) for s in ss),
        "not solved": sum(not s["solved"] for s in ss),
        "with help": len(helped),
        "help before a failed check": before,
        "help after a failed check": len(helped) - before,
    }


def failed_by_status(ss, trigger=None):
    """(failed checks, Counter by status) over the steps' checks; only checks with the given
    trigger when one is given. The counts by status add up to the failed checks."""
    failed = [c for s in ss for c in s["checks"]
              if c.get("status") in FAILED and (trigger is None or c.get("trigger") == trigger)]
    return len(failed), Counter(c.get("status") for c in failed)


def part4(all_steps):
    out = ["## 4. Steps by outcome and help, failed checks by status", ""]
    groups = [(pid, [s for s in all_steps if s["pid"] == pid]) for pid in PIDS] + [("all", all_steps)]
    out.append("Help is a hint or a chat message in the exercise, tied to the step as in part 3. "
               "All steps of the kept exercises, started or not.")
    out.append("")
    out.append("### Steps by outcome")
    out += ["| who | steps | solved with no help | solved after help | not solved |", "|---" * 5 + "|"]
    for name, ss in groups:
        h = help_split(ss)
        out.append(f"| {name} | {h['steps']} | {h['solved, no help']} | {h['solved after help']} | {h['not solved']} |")
    out.append("")
    out.append("### Steps with help, by whether the first help came before any failed check of the step")
    out += ["| who | steps with help | help before any failed check | help after a failed check |", "|---" * 4 + "|"]
    for name, ss in groups:
        h = help_split(ss)
        out.append(f"| {name} | {h['with help']} | {h['help before a failed check']} | {h['help after a failed check']} |")
    for title, trigger in (("### Failed checks by status, any trigger", None),
                           ("### Failed checks by status, checks started with Check my work (trigger button)", "button")):
        out.append("")
        out.append(title)
        out += ["| who | failed checks | " + " | ".join(FAILED) + " |", "|---" * (2 + len(FAILED)) + "|"]
        for name, ss in groups:
            n, cnt = failed_by_status(ss, trigger)
            out.append(f"| {name} | {n} | " + " | ".join(str(cnt[f]) for f in FAILED) + " |")
    return out


def main():
    bands = analyze.load_bands(ROOT / "frontend" / "assets" / "curriculum.json")
    all_steps, orders, all_orders, chats_all = [], {}, {}, {}
    for pid in PIDS:
        ss, doing, allo, ca = load(pid, bands)
        all_steps += ss
        orders[pid], all_orders[pid], chats_all[pid] = doing, allo, ca
    print(f"Steps: {len(all_steps)}, started {sum(s['started'] for s in all_steps)}, "
          f"outcomes {dict(Counter(s['outcome'] for s in all_steps))}")
    print()
    for block in (part1(all_steps, orders, all_orders, chats_all), part2(all_steps), part3(all_steps),
                  part4(all_steps)):
        print("\n".join(block))
        print()


if __name__ == "__main__":
    main()
