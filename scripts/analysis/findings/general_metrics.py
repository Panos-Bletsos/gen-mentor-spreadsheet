"""General, rule-based metrics over tester-logs/<pid>/frontend/events.jsonl.

Every metric here is defined without reference to a particular lesson, function, phrase or
participant, so the same script can be run on any other cohort. No keyword lists, no hand codes.
The only tunable numbers are the constants below; they were fixed before looking at the results.

  A  generated exercises   A1 step text names the literals its formula needs
                           A2 exercises of the same lesson agree (functions, step count)
  B  checker               B1 how an accepted formula differs from the expected one
  C  chat                  C1 shape of student messages
                           C2 replies that arrive after the student already changed the cells
                           C3 what happens after a reply
                           C4 steps with a reply, by what followed the first reply
  D  behaviour             D1 first kind of help per exercise, and how stable it is per person
                           D2 several cells filled before the first check
                           D3 how references are locked in typed formulas
                           D4 sittings

Usage: python3 general_metrics.py REPO_ROOT ID1,ID2,...   (folder names under tester-logs/)
"""
import json, re, statistics as st, sys
from collections import Counter, defaultdict

SITTING_GAP_MIN = 30          # a gap longer than this starts a new sitting
AFTER_REPLY_S = (60, 180)     # windows for "solved soon after a reply"

root, keep = sys.argv[1], sys.argv[2].split(",")
FUNC = re.compile(r"\b([A-Z][A-Z0-9\.]{1,})\s*\(")
REF = re.compile(r"(\$?)([A-Z]{1,3})(\$?)(\d+)")
STR = re.compile(r'"([^"]*)"')
REPLY_STEP_GROUPS = ("solved, no more help", "solved after more help", "not solved")


def pct(a, b):
    return f"{a} of {b} ({a / b:.0%})" if b else f"{a} of 0"


def squash(f, keep_dollar=True):
    f = re.sub(r"\s", "", f.upper()).lstrip("=")
    return f if keep_dollar else f.replace("$", "")


def literals(formula):
    """quoted strings and bare numbers of a formula (cell references removed)"""
    strings = [s for s in STR.findall(formula) if s.strip()]
    rest = REF.sub(" ", STR.sub(" ", formula.upper()).replace("{ROW}", " "))
    numbers = re.findall(r"(?<![A-Z\d.])\d+(?:\.\d+)?", rest)
    return strings, numbers


def expand(cells):
    out = set()
    for c in cells:
        m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", c)
        if m and m.group(1) == m.group(3):
            out |= {f"{m.group(1)}{r}" for r in range(int(m.group(2)), int(m.group(4)) + 1)}
        else:
            out.add(c)
    return out


def after_first_reply(reply_ms, solved_ms, help_ms):
    """Group of a step that had a tutor reply while it was open (one of REPLY_STEP_GROUPS).

    reply_ms: time of the first tutor reply sent while the step was open.
    solved_ms: time of the step's first step_solved, None when it was never solved.
    help_ms: times of the student's requests for help in that exercise, on any step: chat
    messages the student sent in the exercise chat, and hint requests.
    - "not solved": the step was never solved.
    - "solved after more help": solved, with a request for help later than the reply and earlier
      than the solve.
    - "solved, no more help": solved, with no such request.
    Every step gets exactly one group. A second chat message on the step, after the first reply,
    is "more help" even when the tutor answered it before the solve.
    """
    if solved_ms is None:
        return REPLY_STEP_GROUPS[2]
    if any(reply_ms < t < solved_ms for t in help_ms):
        return REPLY_STEP_GROUPS[1]
    return REPLY_STEP_GROUPS[0]


steps = {}                      # (p, lesson, idx) -> step dict from exercise_ready
events = {}
for p in keep:
    ev = [json.loads(l) for l in open(f"{root}/tester-logs/{p}/frontend/events.jsonl")]
    events[p] = ev
    for e in ev:
        if e["type"] == "exercise_ready":
            for k in [k for k in steps if k[0] == p and k[1] == e["lesson"]]:
                del steps[k]    # a regenerated exercise replaces the earlier one
            for s in e["steps"]:
                steps[(p, e["lesson"], s["index"])] = s
N = len(steps)
print(f"participants {len(keep)}, steps {N}\n")

# ---- A1 ----
has_lit = all_named = 0
miss = Counter(); total = Counter()
for s in steps.values():
    strings, numbers = literals(s["formula"])
    goal = s["goal"].lower()
    ok_s = [x.lower() in goal for x in strings]
    ok_n = [re.search(rf"(?<![\d.]){re.escape(x)}(?![\d])", goal) is not None for x in numbers]
    total["text"] += len(strings); miss["text"] += ok_s.count(False)
    total["number"] += len(numbers); miss["number"] += ok_n.count(False)
    if strings or numbers:
        has_lit += 1
        all_named += all(ok_s + ok_n)
print("A1 step text names the literals its formula needs")
print(f"  steps whose formula has a text or number literal: {pct(has_lit, N)}")
print(f"  of those, every literal appears in the step text: {pct(all_named, has_lit)}")
print(f"  text literals missing from the step text: {pct(miss['text'], total['text'])}")
print(f"  number literals missing from the step text: {pct(miss['number'], total['number'])}")

# ---- A2 ----
by_lesson = defaultdict(lambda: defaultdict(list))
for (p, lesson, i), s in steps.items():
    by_lesson[lesson][p].append(s)
same_funcs = same_n = 0
for lesson, ex in by_lesson.items():
    fsets = {frozenset(f for s in ss for f in FUNC.findall(s["formula"].upper())) for ss in ex.values()}
    same_funcs += len(fsets) == 1
    same_n += len({len(ss) for ss in ex.values()}) == 1
L = len(by_lesson)
print("\nA2 exercises of the same lesson agree")
print(f"  lessons where every exercise uses the same set of functions: {pct(same_funcs, L)}")
print(f"  lessons where every exercise has the same number of steps: {pct(same_n, L)}")

# ---- B1 ----
cat = Counter()
for p in keep:
    last = {}
    for e in events[p]:
        if e["type"] == "attempt_snapshot":
            for s in e["steps"]:
                last[(e["lesson"], s["step"])] = s
    for s in last.values():
        for cell, got in s["cells"].items():
            exp = (s.get("correct") or {}).get(cell)
            if got.get("status") != "correct" or not exp or not got.get("formula"):
                continue
            g, x = str(got["formula"]), str(exp)
            if squash(g) == squash(x): cat["identical"] += 1
            elif squash(g, False) == squash(x, False): cat["differs only in $"] += 1
            elif sorted(FUNC.findall(g.upper())) == sorted(FUNC.findall(x.upper())): cat["same functions, other arguments"] += 1
            else: cat["other functions"] += 1
tot = sum(cat.values())
print("\nB1 accepted cells: how the accepted formula differs from the expected one")
for k in ["identical", "differs only in $", "same functions, other arguments", "other functions"]:
    print(f"  {k}: {pct(cat[k], tot)}")

# ---- C ----
words, with_ref, n_user = [], 0, 0
replies = stale = 0
after = Counter()
first_reply = {}                # (p, lesson, idx) -> time of the first reply sent while the step was open
solved_ms = {}                  # (p, lesson, idx) -> time of the first step_solved
help_ms = defaultdict(list)     # (p, lesson) -> times of the student's chat messages and hint requests
for p in keep:
    ev = events[p]
    review_at, solved_at = {}, {}
    for e in ev:
        if e["type"] == "review_requested": review_at.setdefault(e["lesson"], e["t_ms"])
        if e["type"] == "step_solved":
            solved_at.setdefault((e["lesson"], e["step"]), e["t_ms"])
            solved_ms.setdefault((p, e["lesson"], e["step"]), e["t_ms"])
        if e["type"] == "hint_requested" or (e["type"] == "chat_message" and e.get("where") == "exercise"
                                             and e["role"] == "user"):
            help_ms[(p, e["lesson"])].append(e["t_ms"])
    last_user = None
    for i, e in enumerate(ev):
        if e["type"] != "chat_message" or e.get("where") != "exercise":
            continue
        if e["lesson"] in review_at and e["t_ms"] >= review_at[e["lesson"]]:
            continue
        if e["role"] == "user":
            last_user = e; n_user += 1
            words.append(len(e["text"].split()))
            with_ref += bool(REF.search(e["text"].upper()) or "=" in e["text"])
            continue
        sidx = e.get("shown_step"); sidx = e["step"] if sidx is None else sidx
        s = steps.get((p, e["lesson"], sidx))
        if s is None or last_user is None:
            continue
        replies += 1
        target = expand(s["cells"])
        stale += any(x["type"] == "cell_edit" and x["lesson"] == e["lesson"] and x.get("cell") in target
                     and last_user["t_ms"] < x["t_ms"] < e["t_ms"] for x in ev)
        nxt = next((x for x in ev[i + 1:] if x["type"] == "step_checked" and x["lesson"] == e["lesson"]
                    and x["step"] == sidx), None)
        solved = solved_at.get((e["lesson"], sidx))
        if solved is not None and solved <= e["t_ms"]:
            after["step already solved"] += 1
            continue
        after["open"] += 1
        first_reply[(p, e["lesson"], sidx)] = min(e["t_ms"], first_reply.get((p, e["lesson"], sidx), e["t_ms"]))
        after["next check correct"] += bool(nxt and nxt["status"] == "correct")
        for w in AFTER_REPLY_S:
            after[f"solved within {w} s"] += bool(solved and solved - e["t_ms"] <= w * 1000)
print("\nC1 student messages in the exercise chat")
print(f"  messages: {n_user}; words per message: median {st.median(words):.0f}, range {min(words)} to {max(words)}")
print(f"  messages that contain a cell reference or a formula: {pct(with_ref, n_user)}")
print("C2 replies that arrived after the student had already changed the step's cells")
print(f"  {pct(stale, replies)}")
print("C3 after a reply (replies sent while the step was still open)")
o = after["open"]
print(f"  replies on an open step: {pct(o, replies)}")
print(f"  next check on that step was correct: {pct(after['next check correct'], o)}")
for w in AFTER_REPLY_S:
    print(f"  step solved within {w} s of the reply: {pct(after[f'solved within {w} s'], o)}")

# ---- C4 ----
by_group = defaultdict(Counter)     # participant -> group -> steps
to_solve = []                       # seconds from the first reply to the solve, "solved, no more help" only
for (p, lesson, idx), t in first_reply.items():
    g = after_first_reply(t, solved_ms.get((p, lesson, idx)), help_ms[(p, lesson)])
    by_group[p][g] += 1
    if g == REPLY_STEP_GROUPS[0]:
        to_solve.append((solved_ms[(p, lesson, idx)] - t) / 1000)
n_rs = len(first_reply)
print("C4 steps with a reply sent while the step was open, by what followed the first such reply")
print(f"  steps: {n_rs} (they hold the {o} replies on an open step)")
labels = ("solved with no more help asked (no chat message, no hint) between that reply and the solve",
          "solved after asking for help again (a chat message or a hint between that reply and the solve)",
          "not solved")
for g, label in zip(REPLY_STEP_GROUPS, labels):
    print(f"  {label}: {pct(sum(c[g] for c in by_group.values()), n_rs)}")
print("  seconds from that reply to the solve, steps solved with no more help: "
      + (f"median {st.median(to_solve):.0f} (n={len(to_solve)})" if to_solve else "n=0"))
print("  per participant: steps | " + " | ".join(REPLY_STEP_GROUPS))
for p in keep:
    c = by_group[p]
    print(f"  {p}: {sum(c.values())} | " + " | ".join(str(c[g]) for g in REPLY_STEP_GROUPS))
print(f"  all: {n_rs} | " + " | ".join(str(sum(c[g] for c in by_group.values())) for g in REPLY_STEP_GROUPS))

# ---- D1 ----
print("\nD1 first kind of help per exercise (hint or chat)")
stable_all = help_all = 0
for p in keep:
    first = {}
    for e in events[p]:
        kind = "hint" if e["type"] == "hint_requested" else \
               "chat" if e["type"] == "chat_message" and e.get("where") == "exercise" and e["role"] == "user" else None
        if kind:
            first.setdefault(e["lesson"], kind)
    c = Counter(first.values())
    if not c:
        print(f"  {p}: no help"); continue
    mode, n = c.most_common(1)[0]
    stable_all += n; help_all += len(first)
    print(f"  {p}: hint first {c['hint']}, chat first {c['chat']}; usual kind in {pct(n, len(first))}")
print(f"  all: first help was the person's usual kind in {pct(stable_all, help_all)}")

# ---- D2, D3 ----
multi = filled_first = 0
lock = Counter(); formulas_typed = 0
for p in keep:
    ev = events[p]
    for (pp, lesson, idx), s in steps.items():
        if pp != p: continue
        target = expand(s["cells"])
        if len(target) < 2: continue
        check = next((e["t_ms"] for e in ev if e["type"] == "step_checked" and e["lesson"] == lesson
                      and e["step"] == idx), None)
        if check is None: continue
        multi += 1
        cells = {e["cell"] for e in ev if e["type"] == "cell_edit" and e["lesson"] == lesson
                 and e.get("is_formula") and e.get("cell") in target and e["t_ms"] < check}
        filled_first += len(cells) >= 2
    for e in ev:
        if e["type"] == "cell_edit" and e.get("is_formula"):
            formulas_typed += 1
            kinds = set()
            for c_d, _, r_d, _ in REF.findall(str(e["content"]).upper()):
                if c_d and r_d: kinds.add("$A$1")
                elif c_d: kinds.add("$A1")
                elif r_d: kinds.add("A$1")
            for k in kinds: lock[k] += 1
print("\nD2 steps with several answer cells: two or more cells had a formula before the first check")
print(f"  {pct(filled_first, multi)}")
print("D3 locked references in typed formulas (a formula can count in more than one row)")
print(f"  formula edits: {formulas_typed}")
for k, label in [("$A$1", "column and row locked"), ("$A1", "column only"), ("A$1", "row only")]:
    print(f"  {label} ({k}): {pct(lock[k], formulas_typed)}")

# ---- D4 ----
print(f"\nD4 sittings (a gap over {SITTING_GAP_MIN} min starts a new one; lessons only, final test left out)")
for p in keep:
    ts = sorted(e["t_ms"] for e in events[p] if e.get("lesson") and not e["type"].startswith("test_"))
    sittings = 1 + sum(b - a > SITTING_GAP_MIN * 60000 for a, b in zip(ts, ts[1:]))
    days = len({json.dumps(e["ts"][:10]) for e in events[p] if e.get("lesson") and not e["type"].startswith("test_")})
    print(f"  {p}: {sittings} sittings on {days} calendar days (UTC), first to last {(ts[-1] - ts[0]) / 3600000:.1f} h")
