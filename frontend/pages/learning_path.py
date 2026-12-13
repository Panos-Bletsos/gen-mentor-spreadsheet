"""
Learning Path page for the GenMentor frontend: the study's start page.

User flow
---------
1. Install the fixed L1-L10 curriculum goal (no onboarding, no scheduling) and copy
   ``lessons_done`` into each session's ``if_learned``.
2. Overall information: goal text and completion progress bar.
3. Session grid (2-column card layout, one card per lesson) with its condition
   (Doing or Text) for this participant's group.
4. Per-session actions, no locks (any lesson, any order):
   - "Learning" button (not done): ``_open_lesson`` routes per lesson condition:
     Doing → exercise.py, Text → knowledge_document.py.
   - "Completed" button (done): disabled; a done lesson cannot be reopened.
   - Completion toggle (read-only).
"""

import copy
import math
import time
import streamlit as st
import config
from utils import final_test
from utils.curriculum import CURRICULUM_GOAL_NAME, condition_for, curriculum_goal, group_for, load_curriculum
from utils.event_log import log_event
from utils.format import md_text
from utils.state import EXERCISE_RESET, initialize_session_state, save_persistent_state

TEST_PAGE = "pages/final_test.py"

# Right after a server (re)start, a browser already on this URL runs this page without main.py
# (Streamlit falls back to the pages/ folder). Load the saved state first, or the saves below overwrite it.
initialize_session_state()

# Lock guard: once the final test is confirmed, lessons are closed for good.
if final_test.is_locked(st.session_state.get("final_test")):
    st.switch_page(TEST_PAGE)
    st.stop()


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


def render_learning_path():
    """
    Entry point for the Learning Path page.

    Installs the fixed curriculum goal, then delegates to the two sub-render
    functions that build the UI.
    """
    curriculum = load_curriculum()
    goals = st.session_state.get("goals") or []
    if not goals or goals[0].get("learning_goal") != CURRICULUM_GOAL_NAME:
        st.session_state["goals"] = [curriculum_goal(curriculum)]
        st.session_state["selected_goal_id"] = 0
    st.session_state["learner_profile"] = st.session_state["goals"][0]["learner_profile"]
    goal = st.session_state["goals"][0]
    done = st.session_state.get("lessons_done") or {}
    for s in goal["learning_path"]:  # a Doing lesson is done only in lessons_done (exercise.py Finish)
        if done.get(s["id"]):
            s["if_learned"] = True
    save_persistent_state()

    pid = config.participant_id
    group = group_for(pid)

    st.title("Learning Path")
    st.write("Track your learning progress through the sessions below.")
    st.caption(f"Participant {pid}")  # no group: participants are not told the study design

    st.markdown("""
        <style>
        .card-header {
            color: #333;
            font-weight: bold;
            margin-bottom: 10px;
        }
        </style>
    """, unsafe_allow_html=True)
    render_overall_information(goal)
    render_learning_sessions(goal, curriculum, group)


def render_overall_information(goal):
    """
    Render the top summary card: goal text and progress bar.

    Args:
        goal: The currently selected goal dict from session state.  Expected
              keys: ``learning_goal``, ``learning_path`` (list of session
              dicts with an ``if_learned`` bool), ``learner_profile``.
    """
    with st.container(border=True):
        st.write("#### 🎯 Current Goal")
        st.text_area("In-progress Goal", value=goal["learning_goal"], disabled=True)
        learned_sessions = sum(1 for s in goal["learning_path"] if s["if_learned"])
        total_sessions = len(goal["learning_path"])
        if total_sessions == 0:
            st.warning("No learning sessions found.")
            progress = 0
        else:
            progress = int((learned_sessions / total_sessions) * 100)
        st.write("#### 📊 Overall Progress")
        with st.container():
            st.progress(progress)
            st.write(f"{learned_sessions}/{total_sessions} sessions completed ({progress}%)")

            if learned_sessions == total_sessions:
                st.success("You have finished the course. Press **Start final test** at the bottom of the page.")
                st.balloons()
            else:
                st.info("🚀 Keep going! You’re making great progress.")

def render_learning_sessions(goal, curriculum, group):
    """
    Render the session grid: one card per lesson with its condition, an
    expandable scope note, a read-only completion toggle and an action button.

    "Learning" (not done) opens the lesson through ``_open_lesson``; any lesson
    can be started in any order. "Completed" (done) is disabled, since
    reopening a Doing lesson would regenerate its exercise.

    Args:
        goal: The curriculum goal dict (``learning_path`` of session dicts).
        curriculum: The L1-L10 lessons from ``load_curriculum()``.
        group: The participant's group ("A" or "B").
    """
    st.write("#### 📖 Learning Sessions")
    save_persistent_state()
    # Build the full grid upfront so Streamlit registers all column contexts
    # before any card content is written.  Each element of columns_list is a
    # tuple of `columns_spec` st.delta_generator objects (one per column).
    columns_spec = 2
    num_columns = math.ceil(len(goal["learning_path"]) / columns_spec)
    columns_list = [st.columns(columns_spec, gap="large") for _ in range(num_columns)]
    for sid, session in enumerate(goal["learning_path"]):
        # Row index = sid // columns_spec; column index within that row = sid % columns_spec
        session_column = columns_list[sid // columns_spec]
        with session_column[sid % columns_spec]:
            with st.container(border=True):
                text_color = "#5ecc6b" if session["if_learned"] else "#fc7474"

                st.markdown(f"<div class='card'><div class='card-header' style='color: {text_color};'>{sid+1}: {session['title']}</div>", unsafe_allow_html=True)
                cond = condition_for(sid + 1, group)
                st.caption(f"Lesson type: {cond}")

                with st.expander("View Session Details", expanded=False):
                    st.info(md_text(session["abstract"]))

                col1, col2 = st.columns([5, 3])
                with col1:
                    if_learned_key = f"if_learned_{session['id']}"
                    old_if_learned = session["if_learned"]
                    session_status_hint = "Keep Learning" if not session["if_learned"] else "Completed"
                    session_if_learned = st.toggle(session_status_hint, value=session["if_learned"], key=if_learned_key, disabled=True)
                    goal["learning_path"][sid]["if_learned"] = session_if_learned
                    save_persistent_state()
                    if session_if_learned != old_if_learned:
                        st.rerun()

                with col2:
                    if not session["if_learned"]:
                        start_key = f"start_{session['id']}_{session['if_learned']}"
                        if st.button("Learning", key=start_key, use_container_width=True, type="primary", icon=":material/local_library:"):
                            _open_lesson(sid + 1, curriculum[sid], cond)
                    else:
                        start_key = f"start_{session['id']}_{session['if_learned']}"
                        st.button("Completed", key=start_key, use_container_width=True, type="secondary", icon=":material/done_outline:", disabled=True)


@st.dialog("Start the final test?")
def _confirm_final_test(curriculum):
    """Confirm dialog for the final test. Cancel changes nothing; confirm locks every lesson."""
    done = st.session_state.get("lessons_done") or {}
    not_done = [l for l in curriculum if not done.get(l["id"])]
    if not_done:
        st.write("You have not finished these lessons:")
        st.markdown("\n".join(f"- {l['id']}: {l['topic']}" for l in not_done))
    else:
        st.write("You have finished every lesson.")
    st.warning(f"The test runs only once and lasts {final_test.duration_s() // 60} minutes. "
               "Once you start it, every lesson closes for good.")
    col_confirm, _space, col_cancel = st.columns([1, 2, 0.7])
    with col_confirm:
        if st.button("Start test", type="primary"):
            log_event("test_confirmed", state={}, lessons_not_done=[l["id"] for l in not_done])
            lessons_done = [l["id"] for l in curriculum if done.get(l["id"])]
            st.session_state["final_test"] = final_test.create(
                config.participant_id, lessons_done, final_test.load_items(), time.time())
            st.session_state["current_lesson"] = None
            save_persistent_state()
            st.switch_page(TEST_PAGE)
    with col_cancel:
        if st.button("Cancel"):
            st.rerun()


def render_final_test_button():
    """Always shown at the bottom of the learning path, even with no lesson done."""
    st.divider()
    st.write("#### 📝 Final Test")
    st.write("Start the final test after your last lesson.")
    if st.button("Start final test", type="primary", icon=":material/quiz:", key="start_final_test"):
        _confirm_final_test(load_curriculum())


render_learning_path()
render_final_test_button()
