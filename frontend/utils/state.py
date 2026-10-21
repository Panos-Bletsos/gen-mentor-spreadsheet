import copy
import streamlit as st
from collections import defaultdict
import config
import json
from pathlib import Path

PERSIST_KEYS = [
    "backend_endpoint",
    "available_models",
    "if_complete_onboarding",
    "sample_number",
    "logged_in",
    "show_chatbot",
    "llm_type",
    "tutor_messages",
    "goals",
    "learner_information",
    "learner_information_pdf",
    "learner_information_text",
    "learner_occupation",
    "if_refining_learning_goal",
    "if_rescheduling_learning_path",
    "if_updating_learner_profile",
    "selected_goal_id",
    "selected_session_id",
    "selected_point_id",
    "to_add_goal",
    "learned_skills_history",
    "userId",
    "document_caches",
    "session_learning_times",
    "exercise_messages",
    "exercise_phase",
    "exercise_plan",
    "exercise_id",
    "exercise_topic",
    "exercise_origin_session_id",
    "exercise_extra_context",
    "exercise_skill_gaps",
    "lessons_done",
    "current_lesson",
    "_lessons_started",
    "current_step_index",
    "cell_results",
    "answered_steps",
    "hinted_steps",
    "solved_steps",
    "check_history",
    "exercise_finished",
    "active_highlights",
    "exercise_regenerated_from",
    "review",
    "exercise_try",
    "shown_step",
]

# Per-exercise step state (D-07..D-09). Persisted, so a reload keeps hints, answers and ticks;
# reset whenever a new exercise starts (learning_path._open_lesson, exercise.render_loading).
STEP_STATE_RESET = {
    "current_step_index": 0, "cell_results": {}, "answered_steps": [], "hinted_steps": [],
    "solved_steps": [], "active_highlights": None,
    "check_history": [], "exercise_finished": False,  # plan 12: step_checked history, closed after Finish
    "shown_step": None,  # panel redesign: the step shown in the card (None = first open step)
}

# Exercise keys cleared when a new Doing lesson starts (one exercise per lesson, D-07)
# or when "Get a new exercise" replaces one that failed the quality check (plan 05).
EXERCISE_RESET = {
    "exercise_messages": [], "exercise_plan": None, "exercise_id": None, "exercise_topic": None,
    "_snapshot_nonce": 0, "_last_snapshot_nonce": -1, "_last_sheet_snapshot": {},
    "_pending_tutor_action": None, "_snapshot_wait_count": 0,
    "_last_selection": None, "_check_feedback": None, "exercise_regenerated_from": None,
    "review": None, "exercise_try": None,  # interactive answer review (Task 6)
    "fold_scenario": False, "fold_step": False,  # panel folds: session only, not persisted
    "_review_mounts": [],  # the old exercise's player calls must not run on the new sheet
    **STEP_STATE_RESET,
}


def _get_data_store_path():
    return Path(__file__).resolve().parents[1] / "user_data" / "data_store.json"


def load_persistent_state():
    """Load persisted keys from a local JSON file into st.session_state.

    Only keys listed in PERSIST_KEYS will be restored.
    """
    path = _get_data_store_path()
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    for k, v in data.items():
        if k in PERSIST_KEYS and k not in st.session_state:
            st.session_state[k] = v
    return True


def save_persistent_state():
    """Save whitelisted st.session_state keys to a local JSON file."""
    path = _get_data_store_path()
    data = {}
    for k in PERSIST_KEYS:
        if k in st.session_state:
            try:
                data[k] = st.session_state[k]
            except Exception:
                pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def initialize_session_state():
    # Load persisted state FIRST, before setting defaults
    # This ensures user data is loaded before defaults are applied
    try:
        load_persistent_state()
    except Exception:
        pass

    for key in ["if_complete_onboarding", "is_learner_profile_ready", "is_learning_path_ready", "is_skill_gap_ready", "is_knowledge_document_ready"]:
        if key not in st.session_state:
            st.session_state[key] = False

    if "backend_endpoint" not in st.session_state:
        st.session_state["backend_endpoint"] = config.backend_endpoint

    if "available_models" not in st.session_state:
        st.session_state["available_models"] = []

    if "llm_type" not in st.session_state:
        if len(st.session_state["available_models"]) > 0:
            st.session_state["llm_type"] = st.session_state["available_models"][0]
        else:
            st.session_state["llm_type"] = "None"

    if "userId" not in st.session_state:
        st.session_state["userId"] = "TestUser"

    if "sample_number" not in st.session_state:
        st.session_state["sample_number"] = 2

    if "logged_in" not in st.session_state:
        st.session_state["logged_in"] = False

    if "show_chatbot" not in st.session_state:
        st.session_state["show_chatbot"] = False

    if "tutor_messages" not in st.session_state:
        st.session_state["tutor_messages"] = []

    if "exercise_messages" not in st.session_state:
        st.session_state["exercise_messages"] = []

    if "exercise_phase" not in st.session_state:
        st.session_state["exercise_phase"] = None
    if "exercise_plan" not in st.session_state:
        st.session_state["exercise_plan"] = None
    if "exercise_id" not in st.session_state:
        st.session_state["exercise_id"] = None
    if "exercise_topic" not in st.session_state:
        st.session_state["exercise_topic"] = None
    if "exercise_origin_session_id" not in st.session_state:
        st.session_state["exercise_origin_session_id"] = None
    if "exercise_extra_context" not in st.session_state:
        st.session_state["exercise_extra_context"] = ""

    if "exercise_skill_gaps" not in st.session_state:
        st.session_state["exercise_skill_gaps"] = []

    st.session_state.setdefault("lessons_done", {})
    st.session_state.setdefault("current_lesson", None)

    # Step state: persisted (PERSIST_KEYS), defaults only when nothing was saved.
    for k, v in STEP_STATE_RESET.items():
        if k not in st.session_state:
            st.session_state[k] = copy.deepcopy(v)
    if "_last_selection" not in st.session_state:
        st.session_state["_last_selection"] = None

    if "selected_page" not in st.session_state:
        st.session_state["selected_page"] = "Onboarding"

    if "goals" not in st.session_state:
        st.session_state["goals"] = []

    if "current_page" not in st.session_state:
        st.session_state["current_page"] = {}

    if "document_caches" not in st.session_state:
        st.session_state["document_caches"] = {}

    if "session_learning_times" not in st.session_state:
        st.session_state["session_learning_times"] = {}

    for key in ["learner_information", "learner_information_pdf", "learner_information_text", "learner_occupation"]:
        if key not in st.session_state:
            st.session_state[key] = ""

    if "if_refining_learning_goal" not in st.session_state:
        st.session_state["if_refining_learning_goal"] = False

    if "if_rescheduling_learning_path" not in st.session_state:
        st.session_state["if_rescheduling_learning_path"] = False

    if "if_updating_learner_profile" not in st.session_state:
        st.session_state["if_updating_learner_profile"] = False

    for key in ["selected_goal_id", "selected_session_id", "selected_point_id"]:
        if key not in st.session_state:
            st.session_state[key] = 0

    if "to_add_goal" not in st.session_state:
        reset_to_add_goal()

    if 'learned_skills_history' not in st.session_state:
        st.session_state['learned_skills_history'] = {}

    # Ensure to_add_goal has all keys, migrating old state if necessary
    if "to_add_goal" in st.session_state and isinstance(st.session_state["to_add_goal"], dict):
        defaults = {
            "learning_goal": "",
            "skill_gaps": [],
            "learner_profile": {},
            "learning_path": [],
            "is_completed": False,
            "is_deleted": False
        }
        for k, v in defaults.items():
            if k not in st.session_state["to_add_goal"]:
                st.session_state["to_add_goal"][k] = v

def mark_lesson_done(lesson_id: str, via: str | None = None) -> None:
    """Mark a lesson done and write its lesson_done line. Idempotent: logs once per lesson.

    via: "review" / "leave" for Doing lessons (how the lesson ended); left out when not given.
    """
    from utils.event_log import log_event
    done = st.session_state.setdefault("lessons_done", {})
    if done.get(lesson_id):
        return
    done[lesson_id] = True
    if via:
        log_event("lesson_done", lesson=lesson_id, via=via)
    else:
        log_event("lesson_done", lesson=lesson_id)
    save_persistent_state()


def get_new_goal_uid():
    return max(goal["id"] for goal in st.session_state.goals) + 1 if st.session_state.goals else 0

def reset_to_add_goal():
    st.session_state["to_add_goal"] = {
        "learning_goal": "",
        "skill_gaps": [],
        "learner_profile": {},
        "learning_path": [],
        "is_completed": False,
        "is_deleted": False
    }
    return st.session_state["to_add_goal"]


def index_goal_by_id(goal_id):
    goal_id_list = [goal["id"] for goal in st.session_state["goals"]]
    try:
        return goal_id_list.index(goal_id)
    except ValueError:
        return None

def change_selected_goal_id(new_goal_id):
    if new_goal_id == st.session_state["selected_goal_id"]:
        return
    goals = st.session_state["goals"]
    st.session_state["selected_goal_id"] = new_goal_id
    goal_id_list = [goal["id"] for goal in goals]
    goal_id_idx = goal_id_list.index(new_goal_id)
    st.session_state["learning_goal"] = goals[goal_id_idx]["learning_goal"]
    st.session_state["learner_profile"] = goals[goal_id_idx]["learner_profile"]
    st.session_state["skill_gaps"] = goals[goal_id_idx]["skill_gaps"]
    st.session_state["learning_path"] = goals[goal_id_idx]["learning_path"]
    st.session_state["selected_session_id"] = 0
    st.session_state["selected_point_id"] = 0
    # status
    st.session_state["is_learner_profile_ready"] = True if st.session_state["learner_profile"] else False
    st.session_state["is_learning_path_ready"] = True if st.session_state["learning_path"] else False
    st.session_state["is_skill_gap_ready"] = True if st.session_state["skill_gaps"] else False
    # persist change
    try:
        save_persistent_state()
    except Exception:
        pass

def get_existing_goal_id_list():
    return [goal["id"] for goal in st.session_state["goals"]]

def add_new_goal(learning_goal="", skill_gaps=[], learner_profile={}, learning_path=[], is_completed=False, is_deleted=False):
    goal_uid = get_new_goal_uid()
    goal_info = {
        "id": goal_uid,
        "learning_goal": learning_goal,
        "skill_gaps": skill_gaps,
        "learner_profile": learner_profile,
        "learning_path": learning_path,
        "is_completed": is_completed,
        "is_deleted": is_deleted
    }
    st.session_state.goals.append(goal_info)
    goal_idx = index_goal_by_id(goal_uid)
    reset_to_add_goal()
    # persist after adding a goal
    try:
        save_persistent_state()
    except Exception:
        pass
    return goal_idx

def get_current_knowledge_point_uid():
    selected_gid = st.session_state["selected_goal_id"]
    selected_sid = st.session_state["selected_session_id"]
    selected_pid = st.session_state["selected_point_id"]
    return f"{selected_gid}-{selected_sid}-{selected_pid}"

def get_current_session_uid():
    selected_gid = st.session_state["selected_goal_id"]
    selected_sid = st.session_state["selected_session_id"]
    return f"{selected_gid}-{selected_sid}"
