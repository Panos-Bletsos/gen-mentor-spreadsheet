#!/usr/bin/env python3
"""Measurability checks for an end-to-end run: does the event log hold what the analysis needs. Stdlib only.

Usage: python3 measure.py EVENTS_JSONL START_LINE [TYPED_JSON]
  START_LINE: line count of events.jsonl before the run; the slice is every line after it.
  TYPED_JSON: list of {"sheet", "cell", "content"} the executor typed, in order.
"""
import json
import re
import sys
from collections import Counter, defaultdict

events_path, start = sys.argv[1], int(sys.argv[2])
typed_path = sys.argv[3] if len(sys.argv) > 3 else None

full = []
with open(events_path, encoding="utf-8") as f:
    for n, line in enumerate(f, 1):
        if line.strip():
            e = json.loads(line)
            e["_line"] = n
            full.append(e)
ev = [e for e in full if e["_line"] > start]
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def info(msg):
    print(f"         {msg}")


def key(e):
    return (e.get("lesson"), e.get("exercise"), e.get("step"))


def norm(s):
    return re.sub(r"\s", "", str(s or "")).upper()


A1 = re.compile(r"^([A-Z]{1,3})(\d+)$")


def col2n(c):
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def n2col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def expand(rng):
    """'E2' -> ['E2']; 'E2:E4' -> ['E2', 'E3', 'E4']."""
    rng = str(rng).upper().replace("$", "").split("!")[-1]
    if ":" not in rng:
        return [rng]
    a, b = rng.split(":", 1)
    ma, mb = A1.match(a), A1.match(b)
    if not (ma and mb):
        return [rng]
    c1, c2 = sorted((col2n(ma.group(1)), col2n(mb.group(1))))
    r1, r2 = sorted((int(ma.group(2)), int(mb.group(2))))
    return [n2col(c) + str(r) for c in range(c1, c2 + 1) for r in range(r1, r2 + 1)]


print(f"Slice: {len(ev)} lines after line {start} (file has {len(full)} lines)")
print("Types in slice:", dict(Counter(e["type"] for e in ev)))
print()

# ---- M1 basics -------------------------------------------------------------
base = ["type", "ts", "t_ms", "participant_id", "group", "lesson", "condition"]
bad = [e["_line"] for e in ev if any(e.get(k) is None for k in base)]
check("M1a every line has type, ts, t_ms, participant_id, group, lesson, condition", not bad, f"bad lines {bad[:10]}")
bad = [e["_line"] for e in ev if e.get("condition") == "Doing" and e["type"] != "lesson_started" and not e.get("exercise")]
check("M1b every Doing line (except lesson_started) has an exercise id", not bad, f"bad lines {bad[:10]}")
bad = [e["_line"] for e in ev if e.get("condition") == "Text" and (e.get("exercise") is not None or e.get("step") is not None)]
check("M1c Text lines have exercise null and step null", not bad, f"bad lines {bad[:10]}")
sc = [e for e in ev if e["type"] == "step_checked"]
info(f"step_checked lines: {len(sc)} (button {sum(e.get('trigger') == 'button' for e in sc)}, "
     f"auto {sum(e.get('trigger') == 'auto' for e in sc)}); a check that changes nothing writes no line")

doing = [e for e in ev if e.get("condition") == "Doing"]

# ---- step map (exercise_ready) --------------------------------------
print("\n-- Step map (exercise_ready) --")
ready, ready_n = {}, Counter()
for e in full:
    if e["type"] == "exercise_ready":
        ready_n[e.get("exercise")] += 1
        ready.setdefault(e.get("exercise"), e)
doing_ex = sorted({e["exercise"] for e in doing if e.get("exercise")}, key=str)
if not ready:
    info("NOTE: no exercise_ready lines in this log (an older log). Step cells fall back to "
         "hint_requested.ranges and the step count to solved+answered steps of finished lessons; "
         "M12 and M6e fail for that reason.")
bad = {ex: ready_n[ex] for ex in doing_ex if ready_n[ex] != 1}
check("M12 every Doing exercise in the slice has exactly one exercise_ready line", doing_ex and not bad,
      ", ".join(f"{ex}: {n or 'none (pre-change exercise)'}" for ex, n in bad.items()))
for ex in doing_ex:
    if ex in ready:
        r = ready[ex]
        info(f"{r.get('lesson')} ex {ex}: {r.get('n_steps')} steps, cells "
             f"{[s.get('cells') for s in r.get('steps') or []]}")


def first_per(t):
    """(exercise, step) -> first event of type t in the full log (analysis keeps the first)."""
    out = {}
    for e in full:
        if e["type"] == t:
            out.setdefault((e.get("exercise"), e.get("step")), e)
    return out


hint1, ans1, solved1 = first_per("hint_requested"), first_per("answer_requested"), first_per("step_solved")


def steps_of(ex, t):
    return {i for (x, i) in t if x == ex}


def n_steps(ex):
    """(n, source): from exercise_ready; else inferred from solved+answered for a finished lesson."""
    if ex in ready:
        return ready[ex].get("n_steps"), "exercise_ready"
    if any(e["type"] == "lesson_done" and e.get("exercise") == ex for e in full):
        return len(steps_of(ex, solved1) | steps_of(ex, ans1)), "inferred (lesson_done, no map)"
    return None, "unknown (no map, lesson not done)"


def started(ex):
    """Steps 0..current (current = first step neither solved nor answered) + any solved out of order."""
    n, _ = n_steps(ex)
    solved = steps_of(ex, solved1)
    if not n:
        return set(solved)
    done = solved | steps_of(ex, ans1)
    cur = next((i for i in range(n) if i not in done), n)
    return set(range(min(cur, n - 1) + 1)) | solved


def cells_of(ex, i):
    """{(sheet, cell)} of a step: from the step map; else from that step's hint_requested.ranges."""
    if ex in ready:
        for s in ready[ex].get("steps") or []:
            if s.get("index") == i:
                return {(s.get("sheet"), c) for cell in s.get("cells") or [] for c in expand(cell)}
        return set()
    return {(g.get("sheet"), c) for h in full if h["type"] == "hint_requested" and (h.get("exercise"), h.get("step")) == (ex, i)
            for g in h.get("ranges") or [] for r in g.get("ranges") or [] for c in expand(r)}


# ---- hint alone -------------------------------------------------------------------
print("\n-- hint alone: per hinted step (first hint / answer / solve per step) --")
alone, asked, still_open, pre = [], [], [], []
for k, h in sorted(hint1.items(), key=lambda kv: str(kv[0])):
    if k[0] not in doing_ex:
        continue
    s, a = solved1.get(k), ans1.get(k)
    if s and s["t_ms"] < h["t_ms"]:
        pre.append(k); out = "already solved before the hint (counts as solved, no hint)"
    elif a:
        asked.append(k); out = "answer requested"
    elif s:
        alone.append(k); out = "solved with hint alone"
    else:
        still_open.append(k); out = "hinted, still open"
    info(f"{h.get('lesson')} ex {k[0]} step {k[1] + 1}: {out}")
hinted = alone + asked + still_open
check("M2a hint-alone outcome known for every hinted step", hinted and not still_open, f"still open: {still_open}")
if hinted:
    info(f"hint alone = solved with hint alone / hinted steps = {len(alone)}/{len(hinted)} = {len(alone) / len(hinted):.2f}")
info(f"M2b (info, not a check) hint-alone outcomes seen: hint alone {len(alone)}, answer requested {len(asked)}")
rep = Counter((e.get("exercise"), e.get("step")) for e in doing if e["type"] == "hint_requested")
rep = {k: n for k, n in rep.items() if n > 1}
check("M13 no repeated hint_requested per (exercise, step)", not rep, f"repeated: {rep}")

print("\n-- Step count and steps started --")
started_total, unknown = 0, []
for ex in doing_ex:
    n, src = n_steps(ex)
    st_ = started(ex)
    started_total += len(st_)
    if n is None:
        unknown.append(ex)
    info(f"ex {ex}: n_steps {n} ({src}); steps started {sorted(i + 1 for i in st_)}")

print("\n-- hint alone context: share of steps solved with no hint (of steps started) --")
for ex in doing_ex:
    no_hint = {i for (x, i), s in solved1.items() if x == ex
               and not ((x, i) in hint1 and hint1[(x, i)]["t_ms"] <= s["t_ms"])
               and (x, i) not in ans1}
    st_ = started(ex)
    info(f"ex {ex}: solved with no hint {len(no_hint)}/{len(st_)} started (steps {sorted(i + 1 for i in no_hint)})")
check("M3 share solved with no hint computable (step count known for every Doing exercise)", doing_ex and not unknown,
      f"unknown for {unknown}")

bad = []
for s in [e for e in doing if e["type"] == "step_solved"]:
    had = any(h["type"] == "hint_requested" and key(h) == key(s) and h["t_ms"] <= s["t_ms"] for h in doing)
    if bool(s.get("hinted")) != had:
        bad.append(s["_line"])
check("M4 step_solved.hinted matches an earlier hint_requested (chat is not a hint)", not bad, f"lines {bad}")


# ---- answer without trying -------------------------------------------------------------------
def no_try_cases(events):
    """Per first answer_requested of a step: its cells, and formulas typed there earlier in the same exercise."""
    rows = []
    for a in [e for e in events if e["type"] == "answer_requested"]:
        if ans1.get((a.get("exercise"), a.get("step"))) is not a:
            continue
        cells = cells_of(a.get("exercise"), a.get("step"))
        # Old rule (formula only): same as analyze.typed_before_answer (column tried_formula, no_try_rate_old_rule). The time half
        # of the tried rule is checked by the 'time on step' lines below.
        tried = [c for c in events if c["type"] == "cell_edit" and c.get("is_formula")
                 and c.get("exercise") == a.get("exercise")
                 and (c.get("sheet"), str(c.get("cell")).upper()) in cells
                 and c["t_ms"] < a["t_ms"]]
        rows.append((a, cells, tried))
    return rows


print("\n-- answer without trying on the slice --")
rows = no_try_cases(ev)
for a, cells, tried in rows:
    v = "NOT COMPUTABLE (no step cells in log)" if not cells else ("tried first" if tried else "answer WITHOUT trying")
    info(f"line {a['_line']} {a['lesson']} step {a['step'] + 1}: {v}; cells {sorted(c for _, c in cells)}; "
         f"formulas before: {[t['cell'] + ' ' + str(t['content']) for t in tried][:3]}")
    for t in tried:
        if t["_line"] > a["_line"]:
            info(f"  note: edit {t['cell']} is on line {t['_line']}, after the answer line {a['_line']}, "
                 f"but its t_ms is earlier: match by t_ms, not by line order")
no_cells = [a["_line"] for a, cells, _ in rows if not cells]
src = "exercise_ready" if ready else "hint_requested.ranges (no map in this log)"
check(f"M5a step cells for every answer_requested found in the log ({src})", rows and not no_cells, f"missing for lines {no_cells}")
wt = [r for r in rows if r[1] and not r[2]]
tf = [r for r in rows if r[1] and r[2]]
info(f"M5b (info, not a check) answer-without-trying cases seen: without trying {len(wt)}, tried first {len(tf)}")
if started_total:
    info(f"answer-without-trying rate (old rule, formula only) = {len(wt)}/{started_total} steps started = {len(wt) / started_total:.2f}")
check("M5c answer-without-trying denominator (steps started) known for every Doing exercise", started_total > 0 and not unknown,
      f"unknown for {unknown}" if unknown else "")

print("\n-- answer without trying on the full log, answers in the slice only (info) --")
for a, cells, tried in no_try_cases(full):
    if a["_line"] <= start:
        continue
    v = "tried first" if tried else ("answer WITHOUT trying" if cells else "NOT COMPUTABLE")
    old = [t for t in tried if t["_line"] <= start]
    info(f"line {a['_line']} step {a['step'] + 1}: {v}" + (f"  (because of {len(old)} edit(s) logged before the run, e.g. "
                                                          f"{old[0]['cell']} {old[0]['content']})" if old else ""))

print("\n-- answer without trying: time on step (info) --")
times = sorted(e["t_ms"] for e in full)
for a in [e for e in ev if e["type"] == "answer_requested"]:
    ex, k = a.get("exercise"), a.get("step")
    if ans1.get((ex, k)) is not a:
        continue
    if k == 0:
        r = ready.get(ex)
        st, why = (r["t_ms"], "exercise_ready") if r else (None, None)
    else:
        prev = [(e["t_ms"], w) for e, w in ((solved1.get((ex, k - 1)), f"step {k} solved"),
                                           (ans1.get((ex, k - 1)), f"step {k} answer")) if e]
        st, why = min(prev) if prev else (None, None)
    if st is None:
        info(f"line {a['_line']} {a.get('lesson')} step {k + 1}: start unknown")
        continue
    pts = [st] + [t for t in times if st < t < a["t_ms"]] + [a["t_ms"]]
    on = sum(q - p for p, q in zip(pts, pts[1:]) if q - p <= 300000) if a["t_ms"] > st else 0
    info(f"line {a['_line']} {a.get('lesson')} step {k + 1}: start {why}, time on step {on / 1000:.1f} s")

# ---- typed vs logged edits --------------------------------------------------
print("\n-- Cell-edit log vs what was typed --")
edits = [e for e in ev if e["type"] == "cell_edit"]
bad = [e["_line"] for e in edits if bool(e.get("is_formula")) != str(e.get("content") or "").startswith("=")]
check("M6a is_formula matches content", not bad, f"lines {bad}")
bad = [e["_line"] for e in edits if e.get("lesson") is None]
check("M6b every cell_edit carries its lesson (window.__LESSON_ID__)", not bad, f"lines {bad}")
bad = [e["_line"] for e in edits if not e.get("exercise") or e.get("exercise") not in ready]
check("M6e every cell_edit has an exercise id with an exercise_ready line (window.__EXERCISE_ID__)", not bad,
      f"lines {bad}")
if typed_path:
    typed = json.load(open(typed_path, encoding="utf-8"))
    logged = [(str(e.get("cell")).upper(), norm(e.get("content"))) for e in edits]
    want = [(t["cell"].upper(), norm(t["content"])) for t in typed]
    missing = [w for w in want if w not in logged]
    extra = [l for l in logged if l not in want]
    check("M6c every typed edit has a cell_edit line", not missing, f"missing {missing}")
    check("M6d no cell_edit the executor did not type (e.g. from the hint reload)", not extra, f"extra {extra}")

# ---- also recorded ----------------------------------------------------------
print("\n-- Time on lesson and completion --")


def lesson_n(L):
    return int(str(L)[1:]) if re.fullmatch(r"L\d+", str(L or "")) else 99


def cond_of(L):
    """Condition logged on the lesson's lines; else the assignment rule (odd participant = group A; A: odd lessons Doing)."""
    for e in full:
        if e.get("lesson") == L and e.get("condition"):
            return e["condition"]
    e = next((e for e in full if e.get("group") or e.get("participant_id") is not None), {})
    group = e.get("group") or ("A" if int(e.get("participant_id") or 1) % 2 == 1 else "B")
    return "Doing" if (lesson_n(L) % 2 == 1) == (group == "A") else "Text"


# Lessons in the run: a lesson_started line, or a lesson_done in the slice (resumed lesson started before it).
lessons = sorted({e.get("lesson") for e in full if e["type"] == "lesson_started"}
                 | {e.get("lesson") for e in ev if e["type"] == "lesson_done"}, key=lesson_n)
conds = {L: cond_of(L) for L in lessons}
text_lessons = [L for L in lessons if conds[L] == "Text"]
info("lessons: " + ", ".join(f"{L} {conds[L]}" for L in lessons))
ok = bool(lessons)


def finish_wait(L, done_ms):
    """Same as analyze.finish_wait: last finish_requested at or before lesson_done, to lesson_done; 0 if none."""
    req = [e for e in full if e["type"] == "finish_requested" and e.get("lesson") == L and e["t_ms"] <= done_ms]
    return done_ms - req[-1]["t_ms"] if req else 0


def from_ready(L, cond, done_ms):
    """Same rule as analyze.lesson_start: first exercise_ready / document_ready, minus click-to-next-ready waits."""
    if cond == "Text":
        r = [e for e in full if e["type"] == "document_ready" and e.get("lesson") == L]
        start, wait = (r[0]["t_ms"], 0) if r else (None, None)
    else:
        r = [e for e in full if e["type"] == "exercise_ready" and e.get("lesson") == L]
        clicks = [e for e in full if e["type"] == "new_exercise_requested" and e.get("lesson") == L]
        start, wait = (r[0]["t_ms"], 0) if r and len(clicks) >= len({e.get("exercise") for e in r}) - 1 else (None, None)
        for c in clicks if start is not None else []:
            nxt = next((e for e in r if e["t_ms"] >= c["t_ms"]), None)
            if nxt is None:
                start = None
                break
            wait += nxt["t_ms"] - c["t_ms"]
        if start is not None:
            wait += finish_wait(L, done_ms)
    if start is None:
        return "from ready: no start event"
    return f"from ready {(done_ms - start - wait) / 60000:.1f} min"


for L in lessons:
    st_ = [e for e in full if e["type"] == "lesson_started" and e.get("lesson") == L]
    dn = [e for e in ev if e["type"] == "lesson_done" and e.get("lesson") == L]
    if st_ and dn:
        mins = (dn[0]["t_ms"] - st_[0]["t_ms"]) / 60000
        where = "in slice" if st_[0]["_line"] > start else "BEFORE the slice (resumed lesson; time includes the gap)"
        info(f"{L}: started line {st_[0]['_line']} ({where}), done line {dn[0]['_line']}: {mins:.1f} min, completed; "
             + from_ready(L, conds[L], dn[0]["t_ms"]))
    else:
        info(f"{L}: lesson_started found={bool(st_)} lesson_done in slice={bool(dn)}")
        ok = False
check("M7 time on lesson and completion computable for every lesson in the log", ok)
cnt = Counter(e.get("lesson") for e in ev if e["type"] == "lesson_done")
check("M8 exactly one lesson_done for every lesson in the log", lessons and all(cnt.get(L) == 1 for L in lessons)
      and set(cnt) <= set(lessons), dict(cnt))
bad = []
for L in text_lessons:
    ls = [e for e in full if e["type"] == "lesson_started" and e.get("lesson") == L]
    if not (len(ls) == 1 and ls[0].get("condition") == "Text" and ls[0].get("exercise") is None and ls[0].get("step") is None):
        bad.append(f"{L}: {len(ls)} lesson_started")
check("M9 one lesson_started per Text lesson (Text, exercise null, step null)", text_lessons and not bad,
      f"Text lessons {text_lessons}" + (f"; bad {bad}" if bad else ""))
if not any(e["type"] == "document_ready" for e in full):
    info("NOTE: no document_ready lines in this log (an older log); M14 skipped.")
else:
    done_text = [L for L in text_lessons if any(e["type"] == "lesson_done" and e.get("lesson") == L for e in ev)]
    bad = []
    for L in done_text:
        dr = [e for e in full if e["type"] == "document_ready" and e.get("lesson") == L]
        if not (len(dr) == 1 and dr[0].get("condition") == "Text" and dr[0].get("exercise") is None
                and dr[0].get("step") is None):
            bad.append(f"{L}: {len(dr)} document_ready")
    check("M14 one document_ready per Text lesson (Text, exercise null, step null)", done_text and not bad,
          f"Text lessons done {done_text}" + (f"; bad {bad}" if bad else ""))
    for L in text_lessons:  # text length, info only (no check, so old archives keep their counts)
        dr = next((e for e in full if e["type"] == "document_ready" and e.get("lesson") == L), None)
        if dr and "words" in dr:
            info(f"Text length {L}: {dr['words']} words, {dr.get('n_points')} points, {dr.get('n_tables')} tables "
                 f"(budget {dr.get('word_budget')})")
        else:
            info(f"Text length {L}: no length (an older log)")


def check_step_checked():
    """M15: step_checked lines and the Finish lines of each exercise."""
    if not any(e["type"] == "step_checked" for e in full):
        info("NOTE: no step_checked lines in this log (an older log); M15 skipped.")
        return
    bad = []
    for e in ev:
        if e["type"] == "step_checked" and not (e.get("status") and isinstance(e.get("cells"), dict)
                                                and e.get("trigger") in ("button", "auto")):
            bad.append(f"line {e['_line']}: fields")
    last, solved_at, fin_at = {}, {}, {}
    for e in full:
        k = (e.get("exercise"), e.get("step"))
        if e["type"] == "step_solved":
            solved_at.setdefault(k, e["_line"])
        if e["type"] == "chat_message" and e.get("where") == "exercise_finish":
            fin_at.setdefault(e.get("exercise"), e["_line"])
    for e in full:
        if e["type"] != "step_checked":
            continue
        k = (e.get("exercise"), e.get("step"))
        if e["_line"] > start and last.get(k) == e.get("cells"):
            bad.append(f"line {e['_line']}: repeats the previous cells of step {e.get('step')}")
        last[k] = e.get("cells")
        if e["_line"] > start and k in solved_at and e["_line"] > solved_at[k]:
            bad.append(f"line {e['_line']}: after step {e.get('step')} was solved")
    for ex in doing_ex:
        mine = [e for e in full if e.get("exercise") == ex]
        fins = [e for e in mine if e["type"] == "chat_message" and e.get("where") == "exercise_finish"]
        if len(fins) > 1:
            bad.append(f"{ex}: {len(fins)} exercise_finish lines")
        if not fins:
            continue
        f = fins[0]
        if not any(e["type"] == "finish_requested" and e["_line"] < f["_line"] for e in mine):
            bad.append(f"{ex}: no finish_requested before exercise_finish")
        nxt = next((e for e in full if e["_line"] > f["_line"]
                    and e["type"] != "cell_edit"), None)
        if not (nxt and nxt["type"] == "lesson_done" and nxt.get("lesson") == f.get("lesson")):
            bad.append(f"{ex}: lesson_done does not come right after exercise_finish")
        late = [e["_line"] for e in mine if e["type"] in ("step_checked", "step_solved") and e["_line"] > f["_line"]]
        if late:
            bad.append(f"{ex}: step_checked/step_solved after Finish on lines {late}")
        n, src = n_steps(ex)
        done = steps_of(ex, solved1) | steps_of(ex, ans1)
        info(f"{f.get('lesson')} ex {ex}: steps open at Finish {len([i for i in range(n or 0) if i not in done])} "
             f"(step count: {src})")
    check("M15 step_checked lines well formed, change-only, none after a step is solved; one Finish per exercise "
          "(finish_requested before, lesson_done right after, no checks after)", not bad, "; ".join(bad[:10]))


check_step_checked()
for L in lessons:
    n = sum(1 for e in ev if e["type"] == "lesson_started" and e.get("lesson") == L)
    if not n:
        info(f"lesson_started {L} in slice: 0 (expected when resuming)")

def has_chat(where, role, cond):
    return any(e["type"] == "chat_message" and e.get("where") == where and e.get("role") == role
               and e.get("condition") == cond for e in ev)


check("M10a exercise chat logged (Doing, user + assistant)", has_chat("exercise", "user", "Doing") and has_chat("exercise", "assistant", "Doing"))
check("M10b floating chat logged (Text, user + assistant)", has_chat("floating", "user", "Text") and has_chat("floating", "assistant", "Text"))
empty = [e["_line"] for e in ev if e["type"] == "chat_message" and not (e.get("text") or "").strip()]
check("M10c every chat line carries its text", not empty, f"lines {empty}")

q = [e for e in ev if e["type"] == "quiz_answered"]
bad = [f"line {e['_line']} {e.get('lesson')}/{e.get('condition')}" for e in q
       if e.get("lesson") not in text_lessons or e.get("condition") != "Text"]
for L in text_lessons:
    ql = [e for e in q if e.get("lesson") == L]
    fields_ok = all(all(k in e for k in ("q_index", "q_type", "question", "answer", "correct"))
                    and isinstance(e["correct"], bool) for e in ql)
    blank_ok = all(e["correct"] is False for e in ql if e.get("answer") is None)
    if not (ql and sorted(e.get("q_index") for e in ql) == list(range(len(ql))) and fields_ok and blank_ok):
        bad.append(f"{L}: {len(ql)} lines")
    for e in ql:
        info(f"{L} q{e.get('q_index') + 1} {e.get('q_type')}: answer={e.get('answer')!r} correct={e.get('correct')}")
    if ql:
        info(f"{L} quiz score {sum(e['correct'] is True for e in ql)}/{len(ql)}")
check("M11 quiz_answered per Text lesson: one line per question (q_index 0..n-1), fields present, blank = wrong, condition Text",
      text_lessons and not bad, f"{len(q)} lines" + (f"; bad {bad}" if bad else ""))

n_fail = sum(1 for _, ok in results if not ok)
print(f"\n{len(results) - n_fail} PASS, {n_fail} FAIL")
sys.exit(1 if n_fail else 0)
