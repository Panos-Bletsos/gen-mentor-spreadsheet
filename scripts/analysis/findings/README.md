# Findings scripts

Rule-based counts over the app's logs. The scripts use only the Python standard library. The reported output was made with the system Python 3.9 (`/usr/bin/python3`), run from the repo root; another Python version can round a total differently. Each script reads the logs of the participants you list, from `tester-logs/<id>/` (the folder layout that `docker-compose.yml` writes).

The id list is required: pass the folder names as a comma-separated list (for example `p1,p2,p3`) as the second argument, after the repo root `.`. Without it the scripts do not give usable output.

Run `analyze.py` first. It writes the CSV files in `frontend/user_data/analysis/` that `conditions.py` reads. Give it the participant folders by name, so test runs stay out of the CSV files:

```bash
/usr/bin/python3 scripts/analysis/analyze.py tester-logs/<id1>/frontend tester-logs/<id2>/frontend ...
```

Then, with `IDS=<id1>,<id2>,...`:

| Script | Command | What it measures |
|---|---|---|
| `general_metrics.py` | `/usr/bin/python3 scripts/analysis/findings/general_metrics.py . $IDS` | Number of participants and exercise steps; whether exercises of the same lesson have the same number of steps; words per student chat message and how many messages name a cell or a formula; how many tutor replies on an open step are followed by a solve within 60 s and 180 s; the steps that had such a reply, split into solved with no more help after the first reply, solved after asking for help again, and not solved, pooled and per participant. |
| `cost_wait.py` | `/usr/bin/python3 scripts/analysis/findings/cost_wait.py . $IDS` | Number of exercises generated and shown; tokens and US dollars per exercise, per lesson and per participant (exact from the backend traces, estimated for untraced calls); seconds the student waited for an exercise, a document, a review and a chat reply. |
| `conditions.py` | `/usr/bin/python3 scripts/analysis/findings/conditions.py . $IDS` | Doing lessons against Text lessons: minutes per lesson, final-test items right by the condition of the item's lesson, quiz results, first-check results, steps solved without a hint. Reads the CSV files from `analyze.py`. |
| `student_progress.py` | `/usr/bin/python3 scripts/analysis/findings/student_progress.py . $IDS` | Step outcomes (solved without a hint, solved after a hint, open at the review); mistakes by type; when students asked for help (hint or chat), including how many asked before any failed check; steps solved with no help, solved after help and not solved, and failed checks by status (all, and those started with Check my work), pooled and per participant. |
| `after_failed_check.py` | `/usr/bin/python3 scripts/analysis/findings/after_failed_check.py . $IDS` | What the student did next after each failed check they started with Check my work: asked for help (a chat message or a hint), checked again with no help in between, or left for the review or the end of the lesson (these three outcomes are also printed per participant). Events of the same check are not taken as the next move. Also prints how many failed checks the app started itself, and how many of the failed checks followed by help have a cell edit before the help (where an unlogged press of Check my work could hide). Pooled and per participant. |
| `conversations.py` | `/usr/bin/python3 scripts/analysis/findings/conversations.py . $IDS` | Messages a student sends to the tutor in an exercise before the next press of Check my work (one conversation): number of conversations, messages, median, longest, how many have one message, and the distribution. Pooled and per participant, plus a variant in which a cell edit or a hint also ends a conversation. |
| `review_pace.py` | `/usr/bin/python3 scripts/analysis/findings/review_pace.py . $IDS` | How students moved through the answer review: slides viewed, watch time, and how many Next clicks came within 2 s of the step being ready; the wait before Next, the draw time and their sum as a distribution (median, quartiles, min, max), pooled and per participant; words per caption. |
| `rate_intervals.py` | `/usr/bin/python3 scripts/analysis/findings/rate_intervals.py . $IDS` | 95% intervals (Wilson score interval) for the rates the other scripts print, pooled and per participant, with a check that the per-person counts add up to the pooled count. Runs the other findings scripts and reads their output. |

`cw_common.py` holds the helpers the scripts share: repo root and participant list from the command line, event loading, and each participant's condition per lesson, read from the `group` field of their events.

All scripts are read-only. They print to the terminal; redirect the output to a file if you want to keep it, outside the repo or in an `out/` folder under `scripts/analysis/` (git ignores it).
