#!/usr/bin/env python3
"""Doing vs Text, described (no statistical tests), and the Text lessons in detail. Stdlib only.

Usage: python3 conditions.py [REPO_ROOT [ID1,ID2,...]] [--lessons PATH] [--steps PATH] [--final PATH]
Defaults for the CSVs: the analyze.py output in frontend/user_data/analysis/ (run first:
python3 scripts/analysis/analyze.py tester-logs/<id>/frontend ...). Only the listed
participants are used (all folders under tester-logs/ if none are listed). Events with try >= 2 are dropped.

Part A: minutes per lesson by condition (lessons.csv, checked against events).
Part B: Text quiz right rate vs Doing first-check-correct step rate (different measures).
Part C: final test, 24 item results, by the condition the item's lesson had for that person.
Part D: Text lessons: words, points, tables, generation wait, reading-time proxy, quiz, floating chat.
"""
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from cw_common import PIDS, condition, load_events, med_range, pct, repo_root, table

AN = Path(__file__).resolve().parents[3] / "frontend" / "user_data" / "analysis"
SKIM_WPM = 400


def arg(name, default):
    if name in sys.argv:
        return Path(sys.argv[sys.argv.index(name) + 1])
    return default


def per_person(vals):
    """vals: {pid: (num, den)} -> 'mean x%, median y% of the per-person rates'."""
    rs = [100 * n / d for n, d in vals.values() if d]
    return f"per person: mean {statistics.mean(rs):.0f}%, median {statistics.median(rs):.0f}% (n={len(rs)} people)"


def main():
    root = repo_root()
    lessons = [r for r in csv.DictReader(open(arg("--lessons", AN / "lessons.csv"))) if r["participant_id"] in PIDS]
    steps = [r for r in csv.DictReader(open(arg("--steps", AN / "steps.csv"))) if r["participant_id"] in PIDS]
    finals = [r for r in csv.DictReader(open(arg("--final", AN / "final_items.csv"))) if r["participant_id"] in PIDS]
    ev = {p: load_events(root, p) for p in PIDS}
    out = []
    P = out.append
    P("# conditions.py output\n")

    # ------------------------------------------------------------ A: minutes
    P("## A. Minutes per lesson (lessons.csv)")
    P(f"Lessons: {len(lessons)}; completed: {sum(r['completed'] == 'yes' for r in lessons)}")
    # check lesson_minutes against events: (lesson_done - first ready) - wait_subtracted
    diffs = []
    for r in lessons:
        es = ev[r["participant_id"]]
        rdy = next((e for e in es if e.get("lesson") == r["lesson"]
                    and e["type"] in ("exercise_ready", "document_ready")), None)
        dn = next((e for e in es if e.get("lesson") == r["lesson"] and e["type"] == "lesson_done"), None)
        if rdy and dn and r["lesson_minutes"]:
            mine = (dn["t_ms"] - rdy["t_ms"]) / 60000 - float(r["wait_subtracted_minutes"] or 0)
            diffs.append(abs(mine - float(r["lesson_minutes"])))
    P(f"Check: |events (lesson_done - first ready - wait_subtracted) - lesson_minutes| max {max(diffs):.2f} min "
      f"over {len(diffs)} lessons")
    rows = []
    for cond in ("Doing", "Text"):
        rs = [r for r in lessons if r["condition"] == cond]
        for col in ("lesson_minutes", "lesson_minutes_no_breaks", "minutes_with_wait"):
            xs = [float(r[col]) for r in rs if r[col] != ""]
            rows.append([cond, col, med_range(xs), f"{statistics.mean(xs):.1f}", f"{sum(xs):.0f}"])
        brk = [r for r in rs if r["breaks"] not in ("", "0")]
        P(f"{cond}: lessons with a 'break' (gap > 5 min with no logged event): {len(brk)}: "
          + ", ".join(f"p{r['participant_id']} {r['lesson']} ({r['lesson_minutes']} -> {r['lesson_minutes_no_breaks']})"
                      for r in brk))
    P(table(["condition", "column", "minutes per lesson", "mean", "sum"], rows))
    P("")
    rows = []
    for p in PIDS:
        r = [p]
        for cond in ("Doing", "Text"):
            xs = [float(x["lesson_minutes"]) for x in lessons if x["participant_id"] == p and x["condition"] == cond]
            r.append(f"{statistics.median(xs):.1f} (sum {sum(xs):.0f})")
        rows.append(r)
    P("Per participant, lesson_minutes median (sum):")
    P(table(["pid", "Doing", "Text"], rows))
    P("")
    rows = []
    for L in [f"L{i}" for i in range(1, 11)]:
        r = [L]
        for cond in ("Doing", "Text"):
            xs = [float(x["lesson_minutes"]) for x in lessons if x["lesson"] == L and x["condition"] == cond]
            r.append(f"{statistics.median(xs):.1f} ({', '.join(str(x) for x in xs)})")
        rows.append(r)
    P("Per lesson, lesson_minutes median (the three values):")
    P(table(["lesson", "Doing", "Text"], rows))
    P("")

    # ------------------------------------------------------------ B: quiz vs first check
    P("## B. Text quiz right rate vs Doing first-check-correct rate (different measures)")
    qr = qw = qb = 0
    qpp = {}
    for p in PIDS:
        rs = [r for r in lessons if r["participant_id"] == p and r["condition"] == "Text"]
        a = sum(int(r["quiz_right"] or 0) for r in rs)
        w = sum(int(r["quiz_wrong"] or 0) for r in rs)
        b = sum(int(r["quiz_blank"] or 0) for r in rs)
        qr += a; qw += w; qb += b
        qpp[p] = (a, a + w + b)
    n = qr + qw + qb
    P(f"Quiz questions in Text lessons: {n}; right {pct(qr, n)}, wrong {pct(qw, n)}, blank {pct(qb, n)}. "
      + per_person(qpp))
    P("Per person quiz right: " + ", ".join(f"p{p} {pct(*qpp[p])}" for p in PIDS))
    for kind in ("choice", "short"):
        tot = defaultdict(lambda: [0, 0, 0])
        for p in PIDS:
            for e in ev[p]:
                if e["type"] == "quiz_answered" and (e["q_type"] == "short") == (kind == "short"):
                    for k in (p, "all"):
                        tot[k][0] += e.get("correct") is True
                        tot[k][1] += e.get("answer") is None
                        tot[k][2] += 1
        P(f"Quiz {kind} questions: right {pct(tot['all'][0], tot['all'][2])}, blank {tot['all'][1]}; per person "
          + ", ".join(f"p{p} {tot[p][0]}/{tot[p][2]} (blank {tot[p][1]})" for p in PIDS))
    # first check per step from events
    first = {}
    helped_before = {}
    for p in PIDS:
        help_t = defaultdict(lambda: None)
        for e in ev[p]:
            if e["type"] in ("hint_requested",) or (e["type"] == "chat_message" and e["role"] == "user"
                                                    and e.get("where") == "exercise"):
                k = (e["exercise"], e.get("shown_step", e.get("step")))
                if help_t[k] is None:
                    help_t[k] = e["t_ms"]
            if e["type"] == "step_checked":
                k = (p, e["exercise"], e["step"])
                if k not in first:
                    first[k] = e
                    h = help_t[(e["exercise"], e["step"])]
                    helped_before[k] = h is not None and h <= e["t_ms"]
    fc = fc_clean = checked = 0
    fpp, fpp2 = {}, {}
    status_first = defaultdict(int)
    for p in PIDS:
        ss = [s for s in steps if s["participant_id"] == p]
        a = a2 = c = 0
        for s in ss:
            k = (p, s["exercise"], int(s["step"]) - 1)
            f = first.get(k)
            if f is None:
                status_first["never checked"] += 1
                continue
            c += 1
            status_first[f["status"] + (" (auto)" if f["trigger"] == "auto" else "")] += 1
            if f["status"] == "correct":
                a += 1
                if not helped_before[k]:
                    a2 += 1
        fpp[p] = (a, len(ss)); fpp2[p] = (a2, len(ss))
        fc += a; fc_clean += a2; checked += c
    P(f"Doing steps: {len(steps)}; checked at least once: {checked}; first check correct: {pct(fc, len(steps))}. "
      + per_person(fpp))
    P(f"First check correct with no hint and no exercise chat on that step before it: {pct(fc_clean, len(steps))}. "
      + per_person(fpp2))
    P("Status of the first check: " + ", ".join(f"{k} {v}" for k, v in sorted(status_first.items())))
    P("Per person first check correct: " + ", ".join(f"p{p} {pct(*fpp[p])}" for p in PIDS))
    nh = sum(s["outcome"] == "no_hint_solved" for s in steps)
    P(f"For reference, solved without a hint (steps.csv outcome): {pct(nh, len(steps))}")
    # per lesson
    rows = []
    for L in [f"L{i}" for i in range(1, 11)]:
        tl = [r for r in lessons if r["lesson"] == L and r["condition"] == "Text"]
        a = sum(int(r["quiz_right"] or 0) for r in tl)
        t = sum(int(r["quiz_right"] or 0) + int(r["quiz_wrong"] or 0) + int(r["quiz_blank"] or 0) for r in tl)
        ss = [s for s in steps if s["lesson"] == L]
        b = sum(1 for s in ss if (first.get((s["participant_id"], s["exercise"], int(s["step"]) - 1)) or {}).get("status") == "correct")
        rows.append([L, pct(a, t), pct(b, len(ss))])
    P(table(["lesson", "Text quiz right", "Doing first check correct"], rows))
    P("")

    # ------------------------------------------------------------ C: final test
    P("## C. Final test items by the condition of the item's lesson")
    items = []
    for p in PIDS:
        for e in ev[p]:
            if e["type"] == "test_item_result":
                items.append(e)
    P(f"test_item_result events: {len(items)}")
    fmap = {(r["participant_id"], r["item"]): r for r in finals}
    mism = 0
    rows = []
    for e in sorted(items, key=lambda e: (e["participant_id"], e["item_order"])):
        p = str(e["participant_id"])
        f = fmap.get((p, e["item"]))
        cond = condition(p, e["lesson"])
        if e["condition"] != cond or (f and (f["right"] == "yes") != e["right"]):
            mism += 1
        rows.append([p, e["item"], e["lesson"], cond, "right" if e["right"] else "wrong",
                     "yes" if e["attempted"] else "no", e.get("status", ""),
                     f"{e['time_on_item_ms'] / 1000:.0f}" if e.get("time_on_item_ms") is not None else "",
                     "yes" if e["lesson_done"] else "no", (e.get("content") or "").replace("|", "\\|")[:60]])
    P(f"Mismatches with final_items.csv or with the group plan: {mism}")
    P(table(["pid", "item", "lesson", "lesson condition", "result", "attempted", "status", "time on item (s)",
             "lesson done", "what was in the cell"], rows))
    P("")
    for cond in ("Doing", "Text"):
        xs = [e for e in items if condition(str(e["participant_id"]), e["lesson"]) == cond]
        r = sum(e["right"] for e in xs)
        att = sum(e["attempted"] for e in xs)
        pp = {}
        for p in PIDS:
            ys = [e for e in xs if str(e["participant_id"]) == p]
            pp[p] = (sum(e["right"] for e in ys), len(ys))
        P(f"{cond}: right {pct(r, len(xs))}; attempted {att} of {len(xs)}; "
          f"time on item {med_range([e['time_on_item_ms'] / 1000 for e in xs], 0)} s; "
          + "per person " + ", ".join(f"p{p} {pp[p][0]}/{pp[p][1]}" for p in PIDS))
    rows = []
    for it in sorted({e["item"] for e in items}):
        xs = [e for e in items if e["item"] == it]
        d = [e for e in xs if condition(str(e["participant_id"]), e["lesson"]) == "Doing"]
        t = [e for e in xs if condition(str(e["participant_id"]), e["lesson"]) == "Text"]
        rows.append([it, xs[0]["lesson"], f"{sum(e['right'] for e in d)} of {len(d)}",
                     f"{sum(e['right'] for e in t)} of {len(t)}"])
    P(table(["item", "lesson", "right when lesson was Doing", "right when lesson was Text"], rows))
    rows = []
    for p in PIDS:
        ys = [e for e in items if str(e["participant_id"]) == p]
        rows.append([p, f"{sum(e['right'] for e in ys)} of {len(ys)}"])
    P(table(["pid", "final test right"], rows))
    P("")

    # ------------------------------------------------------------ D: Text lessons
    P("## D. Text lessons")
    trows = []
    for p in PIDS:
        es = ev[p]
        for r in [x for x in lessons if x["participant_id"] == p and x["condition"] == "Text"]:
            L = r["lesson"]
            le = [e for e in es if e.get("lesson") == L]
            st = next((e for e in le if e["type"] == "lesson_started"), None)
            dr = next((e for e in le if e["type"] == "document_ready"), None)
            qs = [e for e in le if e["type"] == "quiz_answered"]
            dn = next((e for e in le if e["type"] == "lesson_done"), None)
            fq = min((e["t_ms"] for e in qs), default=None)
            fl = [e for e in le if e["type"] == "chat_message" and e["role"] == "user" and e.get("where") == "floating"]
            read_min = (fq - dr["t_ms"]) / 60000 if fq and dr else None
            wpm = dr["words"] / read_min if read_min else None
            quiz_span = (max(e["t_ms"] for e in qs) - fq) / 60000 if qs else None
            trows.append(dict(pid=p, lesson=L, words=dr["words"], budget=dr["word_budget"], points=dr["n_points"],
                              tables=dr["n_tables"], gen_s=(dr["t_ms"] - st["t_ms"]) / 1000,
                              read_min=read_min, wpm=wpm, quiz_span=quiz_span,
                              done_after_last_quiz=(dn["t_ms"] - max(e["t_ms"] for e in qs)) / 60000 if dn and qs else None,
                              right=int(r["quiz_right"] or 0), wrong=int(r["quiz_wrong"] or 0),
                              blank=int(r["quiz_blank"] or 0), chat=len(fl), minutes=float(r["lesson_minutes"])))
    rows = [[t["pid"], t["lesson"], t["words"], t["budget"], t["points"], t["tables"], f"{t['gen_s']:.0f}",
             f"{t['read_min']:.1f}", f"{t['wpm']:.0f}", "skim" if t["wpm"] > SKIM_WPM else "",
             f"{t['quiz_span']:.1f}", f"{t['right']}/{t['wrong']}/{t['blank']}", t["chat"], t["minutes"]]
            for t in trows]
    P(table(["pid", "lesson", "words", "budget", "points", "tables", "doc wait s", "ready to 1st quiz answer (min)",
             "words/min", f"> {SKIM_WPM} wpm", "1st to last quiz answer (min)", "quiz right/wrong/blank",
             "floating chat msgs", "lesson_minutes"], rows))
    P("")
    P(f"Words: {med_range([t['words'] for t in trows], 0)}; over budget: "
      f"{sum(t['words'] > t['budget'] for t in trows)} of {len(trows)}; budget values {sorted({t['budget'] for t in trows})}")
    P(f"Points: {med_range([t['points'] for t in trows], 0)}; tables: {med_range([t['tables'] for t in trows], 0)}, "
      f"documents with a table {sum(t['tables'] > 0 for t in trows)} of {len(trows)}")
    P(f"Document wait (s): {med_range([t['gen_s'] for t in trows])}")
    P(f"Ready to first quiz answer (min): {med_range([t['read_min'] for t in trows], 2)}")
    P(f"Words per minute: {med_range([t['wpm'] for t in trows], 0)}; read faster than {SKIM_WPM} wpm: "
      f"{pct(sum(t['wpm'] > SKIM_WPM for t in trows), len(trows))}")
    sk = [t for t in trows if t["wpm"] > SKIM_WPM]
    nsk = [t for t in trows if t["wpm"] <= SKIM_WPM]
    for name, g in (("skimmed", sk), ("not skimmed", nsk)):
        a = sum(t["right"] for t in g); n = sum(t["right"] + t["wrong"] + t["blank"] for t in g)
        P(f"Quiz right in {name} lessons: {pct(a, n)} over {len(g)} lessons; blanks {sum(t['blank'] for t in g)}")
    P(f"Floating chat: {sum(t['chat'] for t in trows)} user messages in "
      f"{sum(t['chat'] > 0 for t in trows)} of {len(trows)} Text lessons")
    rows = []
    for p in PIDS:
        g = [t for t in trows if t["pid"] == p]
        a = sum(t["right"] for t in g); n = sum(t["right"] + t["wrong"] + t["blank"] for t in g)
        rows.append([p, f"{statistics.median([t['read_min'] for t in g]):.1f}",
                     f"{statistics.median([t['wpm'] for t in g]):.0f}",
                     f"{sum(t['wpm'] > SKIM_WPM for t in g)} of {len(g)}", pct(a, n),
                     sum(t["blank"] for t in g), sum(t["chat"] for t in g)])
    P(table(["pid", "median read min", "median wpm", "skimmed", "quiz right", "blanks", "floating chat"], rows))
    rows = []
    for L in [f"L{i}" for i in range(1, 11)]:
        g = [t for t in trows if t["lesson"] == L]
        rows.append([L, f"{statistics.median([t['words'] for t in g]):.0f}",
                     f"{statistics.median([t['read_min'] for t in g]):.1f}",
                     f"{statistics.median([t['wpm'] for t in g]):.0f}",
                     f"{sum(t['right'] for t in g)} of {sum(t['right'] + t['wrong'] + t['blank'] for t in g)}"])
    P(table(["lesson", "median words", "median read min", "median wpm", "quiz right"], rows))
    print("\n".join(out))


if __name__ == "__main__":
    main()
