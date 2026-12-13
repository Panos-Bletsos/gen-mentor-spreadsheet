import json
import httpx
import streamlit as st
import config
from config import backend_endpoint, use_mock_data, use_search

API_NAMES = {
    "chat_with_tutor": "chat-with-tutor",
    "refine_goal": "refine-learning-goal",
    "identify_skill_gap": "identify-skill-gap-with-info",
    "create_profile": "create-learner-profile-with-info",
    "update_profile": "update-learner-profile",
    "schedule_path": "schedule-learning-path",
    "reschedule_path": "reschedule-learning-path",
    "explore_knowledge_perspectives": "explore-knowledge-perspectives",
    "draft_knowledge_perspective": "draft-knowledge-perspective",
    "draft_point_perspectives": "draft-point-perspectives",
    "integrate_knowledge_document": "integrate-knowledge-document",
    "tailor_learning_content": "tailor-learning-content",
    "explore_knowledge_points": "explore-knowledge-points",
    "draft_knowledge_point": "draft-knowledge-point",
    "draft_knowledge_points": "draft-knowledge-points",
    "integrate_learning_document": "integrate-learning-document",
    "generate_document_quizzes": "generate-document-quizzes",
    "generate_synthetic_sheet_data": "generate-synthetic-sheet-data",
    "start_exercise": "start-exercise",
    "derive_knowledge_points": "derive-knowledge-points",
    "review_script": "review-script",
}


def participant_headers() -> dict[str, str]:
    """Header that tells the backend whose request this is (per-participant logs; ignored unless the backend opts in)."""
    return {"X-Participant-Id": str(config.participant_id)}


def parse_llm_settings(llm_type=None):
    resolved = llm_type or st.session_state.get("llm_type")
    if not resolved or resolved == "None":
        return None, None
    if "/" in resolved:
        parts = resolved.split("/", 1)
        return parts[0].lower(), parts[1]
    return "openai", resolved


def make_post_request(api_name, data, mock_data_path=None, timeout=600):
    """Send a POST request to the backend API, or return mock data if enabled."""
    if use_mock_data and mock_data_path:
        return json.load(open(mock_data_path))

    backend_url = f"{backend_endpoint}{api_name}"
    try:
        response = httpx.post(backend_url, json=data, timeout=timeout, headers=participant_headers())
        
        if response.status_code == 200:
            return response.json()
        else:
            print(f"[request_api] {api_name} failed: status {response.status_code}", flush=True)
            st.write("Could not reach the server. Please try again.")
            return None
    except Exception as e:
        # Details go to the console only; participants must not see tracebacks or local paths.
        print(f"[request_api] {api_name} failed: {e!r}", flush=True)
        st.write("Could not reach the server. Please try again.")
        return {}

def configure_provider(backend_url, provider, api_key, base_url=None):
    """Save a provider API key to the backend .env."""
    data = {"provider": provider, "api_key": api_key}
    if base_url:
        data["base_url"] = base_url
    url = f"{backend_url}configure-provider"
    try:
        response = httpx.post(url, json=data, timeout=30, headers=participant_headers())
        return response.status_code == 200
    except Exception:
        return False


def get_configured_providers(backend_url):
    """Fetch list of provider names that have keys configured on the backend."""
    url = f"{backend_url}configured-providers"
    try:
        response = httpx.get(url, timeout=30, headers=participant_headers())
        if response.status_code == 200:
            return response.json().get("providers", [])
        return []
    except Exception:
        return []


def get_available_models(backend_endpoint):
    backend_url = f"{backend_endpoint}list-llm-models"
    try:
        response = httpx.get(backend_url, timeout=30, headers=participant_headers())
        if response.status_code == 200:
            return response.json().get("models", [])
        else:
            # st.write("Failed to fetch available models. Status code:", response.status_code)
            return []
    except Exception as e:
        # st.write("Failed to fetch available models. Error:", e)
        return []

def chat_with_tutor(chat_messages, learner_profile, llm_type=None, method_name="genmentor", lesson=None):
    model_provider, model_name = parse_llm_settings(llm_type)
    # The panel's "step" label on chat messages is for the page and the log only.
    chat_messages = [{k: v for k, v in m.items() if k != "step"} if isinstance(m, dict) else m
                     for m in (chat_messages or [])]
    data = {
        "messages": str(chat_messages),
        "learner_profile": str(learner_profile),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    if lesson:  # general mode: reuse the existing exercise_context field for the current lesson
        data["exercise_context"] = {"topic": lesson.get("topic", ""), "scope_note": lesson.get("scope_note", "")}
    response = make_post_request(API_NAMES["chat_with_tutor"], data, "./assets/data_example/ai)tutor_chat.json")
    if not response:
        return None
    # Handle both dict and string responses
    if isinstance(response, str):
        return response
    return response.get("response") if response else None

def refine_learning_goal(learning_goal, learner_information, llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learning_goal": str(learning_goal),
        "learner_information": str(learner_information),
        "llm_type": str(llm_type),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["refine_goal"], data)
    return response.get("refined_goal") if response else "Refined learning goal"

@st.cache_resource
def identify_skill_gap(learning_goal, learner_information, llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learning_goal": str(learning_goal),
        "learner_information": str(learner_information),
        "llm_type": str(llm_type),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["identify_skill_gap"], data, "./assets/data_example/skill_gap.json")
    return response.get("skill_gaps") if response else None

@st.cache_resource
def create_learner_profile(learning_goal, learner_information, skill_gaps, llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learning_goal": str(learning_goal),
        "learner_information": str(learner_information),
        "skill_gaps": str(skill_gaps),
        "llm_type": str(llm_type),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["create_profile"], data, "./assets/data_example/learner_profile.json")
    return response.get("learner_profile") if response else None

def update_learner_profile(learner_profile, learner_interactions, learner_information="", session_information="", llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learner_profile": str(learner_profile),
        "learner_interactions": str(learner_interactions),
        "learner_information": str(learner_information),
        "session_information": str(session_information),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["update_profile"], data, "./assets/data_example/learner_profile.json")
    return response.get("learner_profile") if response else None

# @st.cache_resource
def schedule_learning_path(learner_profile, session_count, llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learner_profile": str(learner_profile),
        "session_count": session_count,
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["schedule_path"], data, "./assets/data_example/learning_path.json")
    return response.get("learning_path") if response else None

def reschedule_learning_path(learning_path, learner_profile, session_count, other_feedback="", llm_type=None, method_name="genmentor"):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "learning_path": str(learning_path),
        "learner_profile": str(learner_profile),
        "session_count": int(session_count),
        "other_feedback": str(other_feedback),
        "method_name": str(method_name),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    response = make_post_request(API_NAMES["reschedule_path"], data, "./assets/data_example/learning_path.json")
    return response.get("rescheduled_learning_path") if response else None

# @st.cache_resource
def generate_document_quizzes(learner_profile, learning_document, single_choice_count, multiple_choice_count, true_false_count, short_answer_count, llm_type=None, method_name="genmentor"):
    data = {
        "learner_profile": str(learner_profile),
        "learning_document": str(learning_document),
        "single_choice_count": single_choice_count,
        "multiple_choice_count": multiple_choice_count,
        "true_false_count": true_false_count,
        "short_answer_count": short_answer_count,
        "llm_type": str(llm_type),
        "method_name": str(method_name),
    }
    response = make_post_request("generate-document-quizzes", data, "./assets/data_example/document_quiz.json")
    return response.get("document_quiz") if response else None

# @st.cache_resource
def explore_knowledge_points(learner_profile, learning_path, learning_session, llm_type=None, method_name="genmentor"):
    data = {
        "learner_profile": str(learner_profile),
        "learning_path": str(learning_path),
        "learning_session": str(learning_session),
    }
    response = make_post_request("explore-knowledge-points", data, "./assets/data_example/knowledge_points.json")
    return response.get("knowledge_points") if response else None

# @st.cache_resource
def draft_knowledge_point(learner_profile, learning_path, learning_session, knowledge_points, knowledge_point, use_search, llm_type=None, method_name="genmentor"):
    data = {
        "learner_profile": str(learner_profile),
        "learning_path": str(learning_path),
        "learning_session": str(learning_session),
        "knowledge_points": str(knowledge_points),
        "knowledge_point": str(knowledge_point),
        "use_search": use_search,
        "llm_type": str(llm_type),
        "method_name": str(method_name),
    }
    response = make_post_request("draft-knowledge-point", data, "./assets/data_example/knowledge_point.json")
    return response.get("knowledge_draft") if response else None

# @st.cache_resource
def draft_knowledge_points(learner_profile, learning_path, learning_session, knowledge_points, allow_parallel, use_search, llm_type=None, method_name="genmentor"):
    data = {
        "learner_profile": str(learner_profile),
        "learning_path": str(learning_path),
        "learning_session": str(learning_session),
        "knowledge_points": str(knowledge_points),
        "allow_parallel": allow_parallel,
        "use_search": use_search,
        "llm_type": str(llm_type),
        "method_name": str(method_name),
    }
    response = make_post_request("draft-knowledge-points", data, "./assets/data_example/knowledge_points.json")
    return response.get("knowledge_drafts") if response else None

# @st.cache_resource
def integrate_learning_document(learner_profile, learning_path, learning_session, knowledge_points, knowledge_drafts, output_markdown=False, llm_type=None, method_name="genmentor"):
    data = {
        "learner_profile": str(learner_profile),
        "learning_path": str(learning_path),
        "learning_session": str(learning_session),
        "knowledge_points": str(knowledge_points),
        "knowledge_drafts": str(knowledge_drafts),
        "output_markdown": output_markdown,
        "llm_type": str(llm_type),
        "method_name": str(method_name),
    }
    response = make_post_request("integrate-learning-document", data, "./assets/data_example/learning_document.json")
    if output_markdown:
        return response.get("learning_document") if response else None
    else:
        return response.get("learning_document") if response else None


def generate_synthetic_sheet_data(
    user_request,
    row_count=20,
    columns=None,
    constraints="",
    llm_type=None,
):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "user_request": str(user_request),
        "row_count": int(row_count),
        "columns": columns if columns else None,
        "constraints": str(constraints),
        "model_provider": model_provider,
        "model_name": model_name,
    }
    return make_post_request(API_NAMES["generate_synthetic_sheet_data"], data)


def start_exercise(topic, learner_profile="", brainstorming_history=None, extra_context="", skill_gaps=None, llm_type=None):
    model_provider, model_name = parse_llm_settings(llm_type)
    data = {
        "topic": topic,
        "learner_profile": str(learner_profile),
        "brainstorming_history": brainstorming_history or [],
        "extra_context": extra_context,
        "skill_gaps": skill_gaps or [],
        "model_provider": model_provider,
        "model_name": model_name,
    }
    return make_post_request(API_NAMES["start_exercise"], data, timeout=600)


def derive_knowledge_points(learner_profile, learning_path, learning_session):
    """Calls POST /derive-knowledge-points; returns List[KnowledgePoint] dicts."""
    data = {
        "learner_profile": str(learner_profile),
        "learning_path": str(learning_path),
        "learning_session": str(learning_session),
    }
    response = make_post_request(API_NAMES["derive_knowledge_points"], data)
    if not response:
        return []
    return response.get("knowledge_points", [])


def chat_with_tutor_exercise(chat_messages, learner_profile, mode="general", exercise_context=None, llm_type=None, exercise_id=None, lifecycle=None):
    model_provider, model_name = parse_llm_settings(llm_type)
    # The panel's "step" label on chat messages is for the page and the log only.
    chat_messages = [{k: v for k, v in m.items() if k != "step"} if isinstance(m, dict) else m
                     for m in (chat_messages or [])]
    data = {
        "messages": str(chat_messages),
        "learner_profile": str(learner_profile),
        "mode": mode,
        "exercise_context": exercise_context,
        "model_provider": model_provider,
        "model_name": model_name,
        "exercise_id": exercise_id,
        "lifecycle": lifecycle,
    }
    print(f"== learner_profile=${learner_profile} ")
    response = make_post_request(API_NAMES["chat_with_tutor"], data)
    if not response:
        return None
    # Handle both dict and string responses
    if isinstance(response, str):
        return {"response": response, "tool_calls": []}
    return {"response": response.get("response", ""), "tool_calls": response.get("tool_calls", [])}


def request_review_script(exercise_plan: dict, attempt: list, sheet_preview: dict,
                          exercise_id: str | None, timeout: float = 60) -> tuple[dict | None, str | None]:
    """POST /review-script. (script, None) on success, (None, "timeout" | "error") on failure.

    Calls httpx directly and never writes to the page: on failure the page plays the plain script.
    """
    model_provider, model_name = parse_llm_settings()
    data = {"exercise_plan": exercise_plan, "attempt": attempt, "sheet_preview": sheet_preview,
            "exercise_id": exercise_id, "model_provider": model_provider, "model_name": model_name}
    try:
        response = httpx.post(f"{backend_endpoint}{API_NAMES['review_script']}", json=data, timeout=timeout, headers=participant_headers())
    except httpx.TimeoutException as e:
        print(f"[request_api] review-script timed out: {e!r}", flush=True)
        return None, "timeout"
    except Exception as e:
        print(f"[request_api] review-script failed: {e!r}", flush=True)
        return None, "error"
    if response.status_code != 200:
        print(f"[request_api] review-script failed: status {response.status_code}", flush=True)
        return None, "error"
    try:
        script = response.json().get("script")
    except Exception as e:
        print(f"[request_api] review-script bad body: {e!r}", flush=True)
        return None, "error"
    if not isinstance(script, dict):
        return None, "error"
    return script, None
