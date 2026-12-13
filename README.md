# Spreadsheet exercises with an AI tutor (a GenMentor fork)

This repo is a fork of [GenMentor](https://www.tianfuwang.tech/gen-mentor), an LLM-powered multi-agent tutoring system (WWW 2025). On top of GenMentor it adds an interactive environment for practising spreadsheet formulas, with an AI tutor that creates the exercises and guides the student through them.

What the fork adds:

- A fixed course of ten lessons (L1 to L10, from SUM and AVERAGE to INDEX and MATCH), in `frontend/assets/curriculum.json`.
- Two kinds of lesson. A **Doing** lesson is a spreadsheet exercise made by the LLM for that lesson: the student works on a live spreadsheet (Univer) next to a tutor panel, checks each step, can ask for a hint (the hint also marks the cells to use) or chat with the tutor, and at the end watches a review in which the tutor walks through every step on the student's own sheet. A **Text** lesson is a generated reading text with a short quiz. Each participant gets half of the lessons as Doing and half as Text (odd participant ids start with Doing, even ids with Text).
- A final test of spreadsheet items (`frontend/assets/final_test.json`, built by `scripts/build_final_test.py`).
- An event log of everything the student does (`events.jsonl`) and backend traces of every LLM call, plus tools to analyse them (`scripts/analysis/`).

The study with this app ran on OpenAI gpt-5.5 (`gpt-5.5-2026-04-23`, with `gpt-5.4-mini` for the exercise's opening message). The model for each step is set in `backend/config/main.yaml`; see `docs/llm-model-configuration.md`.

## Run it locally

Backend and frontend each have their own virtual environment.

```bash
cd backend
uv venv && source .venv/bin/activate
uv pip install -r requirements.txt
```

```bash
cd frontend
uv venv && source .venv/bin/activate
uv pip install -r requirements.txt
```

Put the OpenAI key in `backend/.env`:

```plaintext
OPENAI_API_KEY="your-openai-api-key"
```

Start and stop with the helper scripts, from the repo root:

```bash
bash ./scripts/start_backend.sh [PORT]    # default 5000
bash ./scripts/start_frontend.sh [PORT]   # default 8501
bash ./scripts/stop_all.sh
```

Then open http://127.0.0.1:8501/. Set `PARTICIPANT_ID` before starting the frontend to choose the lesson order (odd or even, see above). If the backend runs on another host or port, change `backend_endpoint` in `frontend/config.py`.

## Run it with Docker

1. Copy `.env.tester.example` to `.env` in the repo root and fill in `OPENAI_API_KEY` and `PARTICIPANT_ID`.
2. Start Docker Desktop, then run from the repo root:

```bash
docker compose up --build
```

3. Open http://localhost:8501/. Stop with Ctrl+C, then `docker compose down`.

The logs of a session are written to `tester-logs/p<PARTICIPANT_ID>/`: `frontend/events.jsonl` (what the student did), `backend/` (HTTP log and LLM traces) and `console/`. Git ignores `tester-logs`.

## Tests

```bash
(cd frontend && .venv/bin/python -m pytest tests -q)
(cd backend && .venv/bin/python -m pytest --noconftest tests/test_llm_steps.py tests/test_formula_guard.py tests/test_tutor_exercise_mode.py tests/test_expected_values.py tests/test_synthetic_spreadsheet_data.py tests/test_base_agent_retry.py tests/test_backend_hang.py tests/test_exercise_chain_offline.py tests/test_participant_logs.py -q)
frontend/.venv/bin/python -m pytest scripts/analysis -q
```

The backend files listed are the offline tests; the other backend tests call the LLM. Run the frontend tests from `frontend/`: two tests in `test_review_flow.py` depend on the working folder.

## Analyse a logs folder

All analysis scripts use only the Python standard library and are read-only. Run them from the repo root. The reported results were made with the system Python 3.9 (`/usr/bin/python3`).

- `scripts/analysis/analyze.py FOLDER [FOLDER ...]`: per-participant, per-lesson and per-step tables (CSV) and a summary, from folders that hold an `events.jsonl` (for example `tester-logs/p1/frontend`). Output goes to `frontend/user_data/analysis/` (git ignores it) or to `--out DIR`.
- `scripts/analysis/viewer.py FOLDER [FOLDER ...]`: one offline HTML page with an overview grid, a session timeline, a trace explorer and a replay of each exercise on the sheet (`replay.py`).
- `scripts/analysis/measure.py EVENTS_JSONL START_LINE`: checks that an end-to-end run logged everything the analysis needs.
- `scripts/analysis/findings/`: the scripts behind the reported results (participants, exercise quality, tutor help, cost and waiting time, Doing against Text). See `scripts/analysis/findings/README.md` for each command.

For example, for two participants:

```bash
python3 scripts/analysis/analyze.py tester-logs/p1/frontend tester-logs/p2/frontend
python3 scripts/analysis/findings/conditions.py . p1,p2
```

The event logs hold what the students typed. Keep real logs out of the repo.

## Upstream GenMentor

GenMentor is by Tianfu Wang et al.: [website](https://www.tianfuwang.tech/gen-mentor), [paper](https://arxiv.org/pdf/2501.15749). Its agent modules (skill gap identification, learner modelling, learning path scheduling, content generation, chatbot tutor) are still in `backend/modules/`. If you use this code, please cite the original paper:

```bibtex
@inproceedings{wang2025llm,
  title={LLM-powered Multi-agent Framework for Goal-oriented Learning in Intelligent Tutoring System},
  author={Wang, Tianfu and Zhan, Yi and Lian, Jianxun and Hu, Zhengyu and Yuan, Nicholas Jing and Zhang, Qi and Xie, Xing and Xiong, Hui},
  booktitle={Companion Proceedings of the ACM Web Conference},
  year={2025}
}
```

See `LICENSE` for the license.
