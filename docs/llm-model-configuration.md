# LLM Model Configuration

Both lesson conditions (Doing and Text) use the same model. This file has the per-step settings.

## Decision

LLM models are defined in **exactly one place**: `backend/config/main.yaml`, as a global `llm` block plus per-step `llm_overrides`.

The frontend never defines or hardcodes a model. Its model-selection controls are read-only (disabled) and only display what the backend reports via `GET /list-llm-models` (the global model). This prevents model drift between frontend and backend, and ensures the app always runs the intended model regardless of UI interaction.

## Current Values

```yaml
# backend/config/main.yaml
llm:                      # global default: every step not listed below
  provider: openai
  model_name: gpt-5.5-2026-04-23
  base_url: null
  reasoning_effort: medium

llm_overrides:
  exercise_planner:        {reasoning_effort: high}
  exercise_data_and_judge: {reasoning_effort: medium}
  exercise_opening:        {model_name: gpt-5.4-mini-2026-03-17, reasoning_effort: low}
  tutor_chat:              {reasoning_effort: low}
  exercise_review:         {reasoning_effort: low}
  text_draft:              {reasoning_effort: medium}
  text_integrate:          {reasoning_effort: medium}
  text_quiz:               {reasoning_effort: low}
```

| Step key | Endpoint / agent | Model | Effort |
|---|---|---|---|
| `exercise_planner` | `/start-exercise`: ExercisePlanner (and its retries) | gpt-5.5-2026-04-23 | high |
| `exercise_data_and_judge` | `/start-exercise`: SyntheticDataGenerator + QualityJudge; `/generate-synthetic-sheet-data` | gpt-5.5-2026-04-23 | medium |
| `exercise_opening` | `/start-exercise`: OpeningMessageGenerator | gpt-5.4-mini-2026-03-17 | low |
| `tutor_chat` | `/chat-with-tutor` (exercise tutor and floating chatbot) | gpt-5.5-2026-04-23 | low |
| `exercise_review` | `/review-script`: ExerciseReviewer (the answer review script) | gpt-5.5-2026-04-23 | low |
| `text_draft` | `/draft-knowledge-point`, `/draft-knowledge-points` | gpt-5.5-2026-04-23 | medium |
| `text_integrate` | `/integrate-learning-document` | gpt-5.5-2026-04-23 | medium |
| `text_quiz` | `/generate-document-quizzes` | gpt-5.5-2026-04-23 | low |
| (none) | every other route | gpt-5.5-2026-04-23 | medium |

Text condition steps use the same flagship as the Doing condition on purpose, so a comparison of the two conditions compares teaching methods, not models.

The Text length limit (about 600 words) keeps the Text steps' model and effort unchanged; it only changes their prompts. A draft that comes back over 135 words costs one more `text_draft` call (one rewrite, never more); drafts run in parallel, so this adds about one drafter call to the wait, not one per point.

Measured once (one call, topic "Use SUM and AVERAGE on a sales table"): `/start-exercise` took 16.3 s in total (ExercisePlanner 9.1 s, SyntheticDataGenerator 4.9 s, OpeningMessageGenerator 2.1 s; the judge did not run). One exercise-mode `/chat-with-tutor` call took 19.6 s, one `/generate-document-quizzes` call (1 question) 2.0 s.

## How to Change the Model

Edit `backend/config/main.yaml` only: change the global `llm` block, or one step under `llm_overrides` (any of `provider`, `model_name`, `base_url`, `reasoning_effort`; missing fields come from `llm`), then restart the backend. No frontend change is required.

```bash
bash ./scripts/start_backend.sh
```

## Reasoning Effort Options

`reasoning_effort` accepts: `low`, `medium`, `high`, or unset/`none` (disables reasoning mode).

When set, the backend automatically uses the OpenAI Responses API (`use_responses_api: true`) with `reasoning: {effort: <value>, summary: "auto"}`, and strips the `temperature` parameter (incompatible with reasoning mode).

## How the Config Flows

```
backend/config/main.yaml
  └─ loaded by config/loader.py (Hydra)
       └─ backend/main.py: get_llm(provider, model, step=...)
            └─ backend/config/llm_steps.py: llm_settings_for()
                 precedence: step override > requested (frontend) > global llm
                 └─ backend/base/llm_factory.py: LLMFactory.create()
                      └─ LangChain init_chat_model() → OpenAI Responses API
```

The override beats the request because the frontend always sends back the global model name it read from `/list-llm-models`; if the request won, no override would apply.

The backend surfaces the active model to the frontend via:

```
GET /list-llm-models
→ {"models": [{"model_name": "gpt-5.5-2026-04-23", "model_provider": "openai"}]}
```

The frontend reads this on startup (`topbar.py: get_available_models()`), stores it in `session_state["available_models"]`, and displays it in the (disabled) topbar selectbox.

## Frontend Behaviour

- `session_state["llm_type"]` is populated from the backend model list, not from any frontend constant.
- `parse_llm_settings()` (`frontend/utils/request_api.py`) returns `(None, None)` when no model is set, causing the backend to use its own config (`get_llm(None, None, step=...)` falls back to the step override, then `app_config.llm.*`).
- The topbar model selectbox and the Settings "Model name" input are both `disabled=True` — visible for transparency, but not editable.
- Provider and API-key configuration in the Settings dialog remains editable (for supplying `OPENAI_API_KEY` etc. at runtime).
