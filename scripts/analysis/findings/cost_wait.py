#!/usr/bin/env python3
"""Cost (tokens, dollars) and waiting time per participant and per lesson. Stdlib only.

Usage: python3 cost_wait.py [REPO_ROOT [ID1,ID2,...]]   (folder names under tester-logs/; all if none)

Sources
- tester-logs/<pid>/backend/traces/*.jsonl: spans with exact token_usage for exercise generation,
  exercise chat and review script. The document pipeline and the floating chat are NOT traced.
- tester-logs/<pid>/backend/http.log: every POST with date, time, body and server time.
- tester-logs/<pid>/console/backend.log: DEBUG "Request options" lines, one per model call, with the
  model name and the full prompt. The k-th "REQUEST POST ... started" line is the k-th POST in http.log
  (the counts must match; the script checks this). A model call belongs to the latest request that is still open.
- events.jsonl for what the student saw (waits).

Untraced calls (document, floating chat) get an ESTIMATE: prompt characters / C_IN and visible reply
characters / C_OUT, where C_IN and C_OUT are characters per token measured on the traced spans
(input_messages vs input_tokens; raw_response vs output_tokens - reasoning_tokens). Reasoning tokens
of untraced calls are unknown; a second figure scales visible output by the reasoning share seen in
traced calls at the same effort (medium for document steps, low for chat). Both are labelled.

Price: OpenAI API standard rates per 1M tokens, read in December 2026 at
https://developers.openai.com/api/docs/pricing : gpt-5.5 (under 272K context) input $5.00, output $30.00;
gpt-5.4-mini input $0.75, output $4.50. Reasoning tokens are counted inside output_tokens in the traces
(output >= reasoning on every span) and are billed as output. Cached-input discount is ignored (the
logs do not show cache hits), so the dollar figures are an upper bound for that reason.
"""
import ast
import json
import re
import statistics
from collections import defaultdict
from datetime import datetime, timezone

from cw_common import PIDS, condition, load_events, med_range, repo_root, table

PRICE = {"gpt-5.5": (5.00, 30.00), "gpt-5.4-mini": (0.75, 4.50)}
MINI_AGENTS = {"OpeningMessageGenerator"}


def usd(model, inp, out):
    pi, po = PRICE[model]
    return inp / 1e6 * pi + out / 1e6 * po


def ts_ms(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def http_ms(date, time):
    return int(datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M:%S")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


# ---------------------------------------------------------------- traces
def load_traces(root, pid):
    traces, spans = {}, defaultdict(list)
    for f in sorted((root / "tester-logs" / f"p{pid}" / "backend" / "traces").glob("*.jsonl")):
        for line in open(f):
            d = json.loads(line)
            if d["event"] == "trace_start":
                traces[d["trace_id"]] = {"type": d["trace_type"], "exercise": d.get("exercise_id"),
                                         "start": ts_ms(d["started_at"])}
            elif d["event"] == "trace_end":
                traces.setdefault(d["trace_id"], {}).update(
                    {"dur": d.get("total_duration_seconds"), "ok": d.get("success")})
            elif d["event"] == "span":
                spans[d["trace_id"]].append(d)
    for tid, t in traces.items():
        inp = out = rea = 0
        cost = 0.0
        for s in spans[tid]:
            u = s["token_usage"]
            model = "gpt-5.4-mini" if s["agent_name"] in MINI_AGENTS else "gpt-5.5"
            inp += u["input_tokens"]; out += u["output_tokens"]; rea += u.get("reasoning_tokens", 0)
            cost += usd(model, u["input_tokens"], u["output_tokens"])
        t.update(inp=inp, out=out, rea=rea, total=inp + out, usd=cost, n_spans=len(spans[tid]),
                 agents=[s["agent_name"] for s in spans[tid]])
    return traces, spans


def char_ratios(root):
    """Characters per token on traced spans, and reasoning share of output by agent."""
    ci = ti = co = to = 0
    rea_share = defaultdict(lambda: [0, 0])  # agent -> [reasoning, output]
    for pid in PIDS:
        _, spans = load_traces(root, pid)
        for ss in spans.values():
            for s in ss:
                u = s["token_usage"]
                ci += sum(len(m.get("content") or "") for m in s.get("input_messages") or [])
                ti += u["input_tokens"]
                vis = u["output_tokens"] - u.get("reasoning_tokens", 0)
                if s.get("raw_response") and vis > 0:
                    co += len(s["raw_response"]); to += vis
                rea_share[s["agent_name"]][0] += u.get("reasoning_tokens", 0)
                rea_share[s["agent_name"]][1] += u["output_tokens"]
    return ci / ti, co / to, rea_share


# ---------------------------------------------------------------- http.log + backend.log
RE_HTTP = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) \| (>>>|<<<) (POST|GET) (\S+)(?: \[(\d+)\] \(([\d.]+)s\))?")


def load_http(root, pid):
    """List of POST requests: endpoint, start ms, server seconds, request body text, response body text."""
    reqs, cur, buf = [], None, []
    open_by_ep = defaultdict(list)

    def flush():
        if cur is not None:
            cur[0][cur[1]] = "".join(buf)

    for line in open(root / "tester-logs" / f"p{pid}" / "backend" / "http.log", errors="replace"):
        m = RE_HTTP.match(line)
        if m:
            flush(); buf = []
            date, time, arrow, meth, ep, _code, secs = m.groups()
            if meth != "POST":
                cur = None
                continue
            if arrow == ">>>":
                r = {"ep": ep, "ms": http_ms(date, time), "req": "", "resp": "", "secs": None}
                reqs.append(r); open_by_ep[ep].append(r)
                cur = (r, "req")
            else:
                r = open_by_ep[ep].pop(0)
                r["secs"] = float(secs) if secs else None
                cur = (r, "resp")
        else:
            buf.append(line)
    flush()
    for r in reqs:
        try:
            r["mode"] = json.loads(r["req"]).get("mode")
        except Exception:
            r["mode"] = None
    return reqs


RE_START = re.compile(r"REQUEST\s+POST (\S+) started")
RE_DONE = re.compile(r"REQUEST\s+POST (\S+) completed")


def prompt_chars(line):
    s = line.split("Request options: ", 1)[1]
    model = re.search(r"'model': '([^']+)'", s)
    model = model.group(1) if model else "?"
    i, j = s.find("'input': "), s.find("'model': '")
    chars = None
    if i >= 0 and j > i:
        part = s[i + len("'input': "):j].rstrip().rstrip(",")
        try:
            chars = sum(len(m.get("content") or "") for m in ast.literal_eval(part))
        except Exception:
            chars = len(part)
    return model, chars


def attach_calls(root, pid, reqs):
    """Give each POST request the list of model calls (model, prompt chars) from backend.log."""
    k = 0
    open_reqs = []
    for r in reqs:
        r["calls"] = []
    for line in open(root / "tester-logs" / f"p{pid}" / "console" / "backend.log", errors="replace"):
        m = RE_START.search(line)
        if m:
            r = reqs[k]; k += 1
            assert r["ep"] == m.group(1), (pid, k, r["ep"], m.group(1))
            open_reqs.append(r)
            continue
        m = RE_DONE.search(line)
        if m:
            for r in open_reqs:
                if r["ep"] == m.group(1):
                    open_reqs.remove(r); break
            continue
        if "Request options:" in line and "'/responses'" in line and open_reqs:
            open_reqs[-1]["calls"].append(prompt_chars(line))
    assert k == len(reqs), (pid, k, len(reqs))


DOC_EPS = ("/explore-knowledge-points", "/draft-knowledge-points", "/integrate-learning-document",
           "/generate-document-quizzes")


def main():
    root = repo_root()
    c_in, c_out, rshare = char_ratios(root)
    med_share = sum(rshare[a][0] for a in ("SyntheticDataGenerator", "QualityJudge", "ExerciseReviewer")) / \
        sum(rshare[a][1] for a in ("SyntheticDataGenerator", "QualityJudge", "ExerciseReviewer"))
    low_share = rshare["AITutorChatbot"][0] / rshare["AITutorChatbot"][1]

    out = []
    P = out.append
    P("# cost_wait.py output\n")
    P(f"Characters per token on traced spans: prompt {c_in:.2f}, visible reply {c_out:.2f}.")
    P("Reasoning share of output tokens by agent (traced): " + ", ".join(
        f"{a} {v[0]}/{v[1]} ({round(100 * v[0] / v[1]) if v[1] else 0}%)" for a, v in sorted(rshare.items())))
    P(f"Used for untraced estimates: medium effort {med_share:.2f}, low effort (chat) {low_share:.2f}.\n")

    # per-unit records
    gen_rows, rev_rows, chat_rows, doc_rows, fchat_rows = [], [], [], [], []
    model_calls = defaultdict(int)
    waits = defaultdict(list)  # key -> list of (pid, lesson, cond, seconds)
    lesson_cost = defaultdict(lambda: defaultdict(float))  # (pid, lesson) -> fields

    for pid in PIDS:
        ev = load_events(root, pid)
        traces, _ = load_traces(root, pid)
        reqs = load_http(root, pid)
        attach_calls(root, pid, reqs)
        for r in reqs:
            for mdl, _ in r["calls"]:
                model_calls[(r["ep"], mdl)] += 1
        ex_lesson = {e["exercise"]: e["lesson"] for e in ev if e.get("exercise") and e.get("lesson")}
        ready_ex = {e["exercise"] for e in ev if e["type"] == "exercise_ready"}

        # lesson windows for http attribution: lesson_started .. next lesson_started
        starts = [e for e in ev if e["type"] == "lesson_started"]
        test_start = next((e["t_ms"] for e in ev if e["type"] == "test_started"), None)

        def lesson_at(ms):
            cur = None
            for e in starts:
                if e["t_ms"] <= ms + 2000:
                    cur = e["lesson"]
            return cur

        for tid, t in traces.items():
            if "inp" not in t:
                continue
            L = ex_lesson.get(t["exercise"])
            row = dict(pid=pid, lesson=L, cond=condition(pid, L) if L else "", **t)
            if t["type"] == "exercise_generation":
                row["used"] = t["exercise"] in ready_ex
                gen_rows.append(row)
            elif t["type"] == "review_script":
                rev_rows.append(row)
            elif t["type"] == "exercise_chat":
                chat_rows.append(row)
            if L:
                lc = lesson_cost[(pid, L)]
                lc["tokens"] += t["total"]; lc["usd"] += t["usd"]

        # untraced: documents (group the 4 endpoints per lesson) and floating chat
        docs = defaultdict(lambda: {"calls": 0, "in_tok": 0.0, "vis_out": 0.0, "secs": 0.0, "eps": []})
        for r in reqs:
            if r["ep"] in DOC_EPS:
                L = lesson_at(r["ms"])
                d = docs[L]
                d["eps"].append(r["ep"])
                d["calls"] += len(r["calls"])
                d["in_tok"] += sum((c or 0) for _, c in r["calls"]) / c_in
                d["vis_out"] += len(r["resp"]) / c_out
                d["secs"] += r["secs"] or 0
            elif r["ep"] == "/chat-with-tutor" and r["mode"] != "exercise":
                L = lesson_at(r["ms"])
                inp = sum((c or 0) for _, c in r["calls"]) / c_in
                try:
                    reply = json.loads(r["resp"]).get("response", "")
                    reply = reply if isinstance(reply, str) else json.dumps(reply)
                except Exception:
                    reply = r["resp"]
                vis = len(reply) / c_out
                fchat_rows.append(dict(pid=pid, lesson=L, mode=r["mode"], calls=len(r["calls"]), inp=inp,
                                       vis=vis, secs=r["secs"]))
                lc = lesson_cost[(pid, L)]
                lc["est_tokens"] += inp + vis / (1 - low_share)
                lc["est_usd"] += usd("gpt-5.5", inp, vis / (1 - low_share))
        for L, d in docs.items():
            hi_out = d["vis_out"] / (1 - med_share)
            row = dict(pid=pid, lesson=L, cond=condition(pid, L), n_requests=len(d["eps"]), calls=d["calls"],
                       inp=d["in_tok"], vis=d["vis_out"], out_hi=hi_out, secs=d["secs"],
                       usd_lo=usd("gpt-5.5", d["in_tok"], d["vis_out"]), usd_hi=usd("gpt-5.5", d["in_tok"], hi_out))
            doc_rows.append(row)
            lc = lesson_cost[(pid, L)]
            lc["est_tokens"] += d["in_tok"] + hi_out
            lc["est_usd"] += row["usd_hi"]

        # ---------- waits the student saw
        by_lesson = defaultdict(list)
        for e in ev:
            if e.get("lesson"):
                by_lesson[e["lesson"]].append(e)
        for L, es in by_lesson.items():
            cond = condition(pid, L)
            st = next((e for e in es if e["type"] == "lesson_started"), None)
            if cond == "Doing":
                rd = next((e for e in es if e["type"] == "exercise_ready"), None)
                if st and rd:
                    waits["exercise_ready"].append((pid, L, cond, (rd["t_ms"] - st["t_ms"]) / 1000))
                for e in es:
                    if e["type"] == "review_ready":
                        waits["review_ready"].append((pid, L, cond, e["wait_ms"] / 1000))
            else:
                rd = next((e for e in es if e["type"] == "document_ready"), None)
                if st and rd:
                    waits["document_ready"].append((pid, L, cond, (rd["t_ms"] - st["t_ms"]) / 1000))
        chats = [e for e in ev if e["type"] == "chat_message"]
        for i, e in enumerate(chats):
            if e["role"] != "user":
                continue
            nxt = next((x for x in chats[i + 1:] if x["role"] == "assistant"), None)
            # skip if the student sent another message first (the reply then answers both)
            between = [x for x in chats[i + 1:] if nxt and x["t_ms"] < nxt["t_ms"] and x["role"] == "user"]
            if nxt and not between:
                waits["chat_" + e["where"]].append((pid, e["lesson"], condition(pid, e["lesson"]),
                                                    (nxt["t_ms"] - e["t_ms"]) / 1000))
            elif nxt:
                waits["chat_skipped_double"].append((pid, e["lesson"], "", 0))
            else:
                waits["chat_no_reply"].append((pid, e["lesson"], "", 0))

    # ================================================================ print: tokens
    def tok_summary(rows, key="total"):
        return med_range([r[key] for r in rows], 0)

    P("## Model calls seen in backend.log (endpoint, model): count")
    for (ep, mdl), n in sorted(model_calls.items()):
        P(f"- {ep} {mdl}: {n}")
    P("")
    P("## Exact tokens from traces (input + output; output includes reasoning)")
    used = [r for r in gen_rows if r["used"]]
    unused = [r for r in gen_rows if not r["used"]]
    rows = []
    for name, rs in (("exercise generation, used", used), ("exercise generation, not shown to student", unused),
                     ("review script", rev_rows), ("exercise chat reply", chat_rows)):
        rows.append([name, len(rs), sum(r["total"] for r in rs), sum(r["inp"] for r in rs),
                     sum(r["out"] for r in rs), sum(r["rea"] for r in rs),
                     tok_summary(rs), f"{sum(r['usd'] for r in rs):.2f}",
                     f"{statistics.median([r['usd'] for r in rs]):.3f}" if rs else ""])
    P(table(["unit", "n", "total tok", "input", "output", "of which reasoning", "tokens per unit",
             "USD total", "USD median per unit"], rows))
    P("")
    P("Not used generations: " + "; ".join(f"p{r['pid']} {r['lesson']} {r['exercise']} ok={r.get('ok')} "
                                         f"{r['total']} tok {r.get('dur')} s" for r in unused))
    P("Review scripts per (pid, lesson) with more than one: " + str(
        {k: v for k, v in defaultdict(int, {(r['pid'], r['lesson']): sum(1 for x in rev_rows if (x['pid'], x['lesson']) == (r['pid'], r['lesson'])) for r in rev_rows}).items() if v > 1}))
    gen_agents = defaultdict(lambda: [0, 0, 0])
    for pid in PIDS:
        traces, spans = load_traces(root, pid)
        for tid, t in traces.items():
            if t.get("type") != "exercise_generation":
                continue
            for s in spans[tid]:
                u = s["token_usage"]
                g = gen_agents[s["agent_name"]]
                g[0] += 1; g[1] += u["total_tokens"]; g[2] += u.get("reasoning_tokens", 0)
    P("Exercise generation by agent (spans, tokens, reasoning): " + "; ".join(
        f"{a} {v[0]} spans {v[1]} tok ({v[2]} reasoning)" for a, v in sorted(gen_agents.items())))
    P("")

    P("## ESTIMATED tokens for untraced calls (characters / chars-per-token)")
    rows = []
    for r in sorted(doc_rows, key=lambda r: (r["pid"], int(r["lesson"][1:]))):
        rows.append([r["pid"], r["lesson"], r["n_requests"], r["calls"], round(r["inp"]), round(r["vis"]),
                     round(r["out_hi"]), f"{r['usd_lo']:.3f}", f"{r['usd_hi']:.3f}", round(r["secs"], 1)])
    P(table(["pid", "lesson", "http requests", "model calls", "est input tok", "est visible out tok",
             "est out incl. reasoning", "USD low", "USD high", "server s"], rows))
    P("")
    P(f"Documents: n={len(doc_rows)}; est input per document {med_range([r['inp'] for r in doc_rows], 0)}; "
      f"est total low {med_range([r['inp'] + r['vis'] for r in doc_rows], 0)}; "
      f"est total high {med_range([r['inp'] + r['out_hi'] for r in doc_rows], 0)}; "
      f"USD low sum {sum(r['usd_lo'] for r in doc_rows):.2f}, high sum {sum(r['usd_hi'] for r in doc_rows):.2f}; "
      f"model calls per document {med_range([r['calls'] for r in doc_rows], 0)}")
    P(f"Floating chat replies: n={len(fchat_rows)}; est input {med_range([r['inp'] for r in fchat_rows], 0)}; "
      f"est visible out {med_range([r['vis'] for r in fchat_rows], 0)}; "
      f"USD high sum {sum(usd('gpt-5.5', r['inp'], r['vis'] / (1 - low_share)) for r in fchat_rows):.3f}")
    P(f"Calibration check (exercise chat, traced): median input tokens {statistics.median([r['inp'] for r in chat_rows]):.0f}")
    P("")

    # per lesson condition and per participant
    P("## Per lesson (exact traced tokens; Text lessons use the HIGH estimate)")
    rows = []
    for cond in ("Doing", "Text"):
        ks = [k for k in lesson_cost if k[1] and condition(k[0], k[1]) == cond]
        tok = [lesson_cost[k]["tokens"] + lesson_cost[k]["est_tokens"] for k in ks]
        us = [lesson_cost[k]["usd"] + lesson_cost[k]["est_usd"] for k in ks]
        rows.append([cond, len(ks), med_range(tok, 0), f"{sum(us):.2f}", f"{statistics.median(us):.3f}",
                     f"{min(us):.3f} to {max(us):.3f}"])
    P(table(["condition", "lessons", "tokens per lesson", "USD total", "USD median", "USD range"], rows))
    P("")
    rows = []
    gt = gu = 0.0
    for pid in PIDS:
        ks = [k for k in lesson_cost if k[0] == pid]
        ex = sum(lesson_cost[k]["tokens"] for k in ks)
        es = sum(lesson_cost[k]["est_tokens"] for k in ks)
        u = sum(lesson_cost[k]["usd"] + lesson_cost[k]["est_usd"] for k in ks)
        gt += ex + es; gu += u
        rows.append([pid, round(ex), round(es), round(ex + es), f"{u:.2f}"])
    rows.append(["all", "", "", round(gt), f"{gu:.2f}"])
    P(table(["pid", "exact traced tok", "estimated untraced tok (high)", "total", "USD"], rows))
    exact_total = sum(r["total"] for r in gen_rows + rev_rows + chat_rows)
    exact_usd = sum(r["usd"] for r in gen_rows + rev_rows + chat_rows)
    P(f"\nExact traced total: {exact_total} tokens, USD {exact_usd:.2f}. "
      f"Share of traced tokens: generation {sum(r['total'] for r in gen_rows)}, review {sum(r['total'] for r in rev_rows)}, "
      f"exercise chat {sum(r['total'] for r in chat_rows)}.")
    P("")

    # ================================================================ print: waits
    P("## Waits the student saw (seconds)")
    for k in ("exercise_ready", "document_ready", "review_ready", "chat_exercise", "chat_floating"):
        P(f"- {k}: {med_range([w[3] for w in waits[k]])}")
    for k in ("exercise_ready", "document_ready"):
        xs = [w[3] for w in waits[k] if w[3] < 600]
        P(f"- {k} without the stalls over 10 min ({len(waits[k]) - len(xs)} left out): {med_range(xs)}")
    P(f"- chat user messages skipped because a second user message came before the reply: {len(waits['chat_skipped_double'])}; "
      f"with no reply logged: {len(waits['chat_no_reply'])}")
    P("")
    P("Per lesson (median seconds, n):")
    rows = []
    for L in [f"L{i}" for i in range(1, 11)]:
        r = [L]
        for k in ("exercise_ready", "document_ready", "review_ready", "chat_exercise", "chat_floating"):
            xs = [w[3] for w in waits[k] if w[1] == L]
            r.append(f"{statistics.median(xs):.1f} (n={len(xs)})" if xs else "")
        rows.append(r)
    P(table(["lesson", "exercise gen", "document", "review", "exercise chat", "floating chat"], rows))
    P("")
    P("Per participant (median seconds, n):")
    rows = []
    for pid in PIDS:
        r = [pid]
        for k in ("exercise_ready", "document_ready", "review_ready", "chat_exercise", "chat_floating"):
            xs = [w[3] for w in waits[k] if w[0] == pid]
            r.append(f"{statistics.median(xs):.1f} (n={len(xs)})" if xs else "")
        rows.append(r)
    P(table(["pid", "exercise gen", "document", "review", "exercise chat", "floating chat"], rows))
    P("")
    long_gen = sorted(waits["exercise_ready"], key=lambda w: -w[3])[:5]
    P("Longest exercise waits: " + "; ".join(f"p{w[0]} {w[1]} {w[3]:.0f} s" for w in long_gen))
    long_doc = sorted(waits["document_ready"], key=lambda w: -w[3])[:5]
    P("Longest document waits: " + "; ".join(f"p{w[0]} {w[1]} {w[3]:.0f} s" for w in long_doc))
    over60 = sum(1 for w in waits["chat_exercise"] if w[3] > 60)
    over30 = sum(1 for w in waits["chat_exercise"] if w[3] > 30)
    P(f"Exercise chat waits over 30 s: {over30} of {len(waits['chat_exercise'])}; over 60 s: {over60}")
    # wait per Doing lesson in total (generation + chat + review)
    tot = defaultdict(float)
    for k in ("exercise_ready", "review_ready", "chat_exercise", "document_ready", "chat_floating"):
        for w in waits[k]:
            tot[(w[0], w[1])] += w[3]
    for cond in ("Doing", "Text"):
        xs = [v / 60 for k, v in tot.items() if condition(k[0], k[1]) == cond]
        P(f"Summed machine wait per {cond} lesson (min): {med_range(xs, 2)}; total {sum(xs):.1f} min over {len(xs)} lessons")
        stall = sum(w[3] for k in ("exercise_ready", "document_ready") for w in waits[k]
                    if w[3] >= 600 and condition(w[0], w[1]) == cond) / 60
        P(f"  of which the generation stalls over 10 min: {stall:.1f} min; without them: {sum(xs) - stall:.1f} min")
    for pid in PIDS:
        P(f"  p{pid} summed machine wait: {sum(v for k, v in tot.items() if k[0] == pid) / 60:.1f} min")
    # server time from http.log for comparison
    P("")
    P("Server time per endpoint from http.log (s): ")
    srv = defaultdict(list)
    for pid in PIDS:
        for r in load_http(root, pid):
            if r["secs"] is not None:
                srv[(r["ep"], r.get("mode") or "")].append(r["secs"])
    for k, xs in sorted(srv.items()):
        P(f"- {k[0]} {k[1]}: {med_range(xs)}")

    print("\n".join(out))


if __name__ == "__main__":
    main()
