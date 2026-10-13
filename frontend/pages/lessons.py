"""Lessons page: fixed L1-L10 list with condition, lock and done state (D-02, D-13)."""
import copy

import streamlit as st

import config
from utils.curriculum import CURRICULUM_GOAL_NAME, condition_for, curriculum_goal, group_for, is_unlocked, load_curriculum
from utils.event_log import log_event
from utils.format import md_text
from utils.state import EXERCISE_RESET, save_persistent_state

curriculum = load_curriculum()
goals = st.session_state.get("goals") or []
if not goals or goals[0].get("learning_goal") != CURRICULUM_GOAL_NAME:
    st.session_state["goals"] = [curriculum_goal(curriculum)]
    st.session_state["selected_goal_id"] = 0
st.session_state["learner_profile"] = st.session_state["goals"][0]["learner_profile"]
save_persistent_state()

pid = config.participant_id
group = group_for(pid)
done = st.session_state.get("lessons_done") or {}

st.title("Lessons")
st.caption(f"Participant {pid} (group {group})")


def _open_lesson(n: int, lesson: dict, cond: str):
    st.session_state["current_lesson"] = {
        "id": lesson["id"], "number": n, "topic": lesson["topic"],
        "scope_note": lesson["scope_note"], "condition": cond, "band": lesson.get("band", ""),
    }
    if cond == "Doing" and st.session_state.get("exercise_origin_session_id") != lesson["id"]:
        st.session_state.update(copy.deepcopy(EXERCISE_RESET))
        st.session_state["exercise_origin_session_id"] = lesson["id"]
        st.session_state["exercise_phase"] = "loading"
    # Logged after the reset, so the line does not carry the previous lesson's exercise id.
    started = st.session_state.setdefault("_lessons_started", [])
    if lesson["id"] not in started:
        started.append(lesson["id"])
        log_event("lesson_started")
    if cond == "Doing":
        save_persistent_state()
        st.switch_page("pages/exercise.py")
    else:
        st.session_state["selected_session_id"] = n - 1
        save_persistent_state()
        st.switch_page("pages/knowledge_document.py")


for n, lesson in enumerate(curriculum, 1):
    cond = condition_for(n, group)
    unlocked = is_unlocked(n, done)
    is_done = bool(done.get(lesson["id"]))
    status = "Done" if is_done else ("Open" if unlocked else "Locked")
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([4, 1, 1, 1])
        c1.markdown(f"**L{n}: {md_text(lesson['topic'])}**")
        c2.write(cond)
        c3.write(status)
        # A done lesson cannot be opened again (re-opening a Doing lesson would regenerate its exercise).
        label = "Done" if is_done else "Start"
        if c4.button(label, key=f"open_{lesson['id']}", disabled=is_done or not unlocked):
            _open_lesson(n, lesson, cond)

if done.get("L10"):
    st.success("You have finished the course. Please tell the researcher.")
