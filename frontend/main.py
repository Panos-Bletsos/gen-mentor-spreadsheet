"""App shell for the GenMentor Streamlit frontend.

This module re-executes on every user interaction (Streamlit's execution model),
so anything placed here runs passively on each render (page registration, autosave).

Execution order matters: initialize_session_state() and the initial autosave run
before set_page_config() so that state is warm before any UI command is issued.
set_page_config() must itself be the first true Streamlit UI command in the script.
"""
import streamlit as st
import config
from utils.state import initialize_session_state, change_selected_goal_id, save_persistent_state, load_persistent_state, _get_data_store_path

# Must run before any st.* UI call so all keys exist when pages render.
initialize_session_state()

# Persist state eagerly on load; failures are silent to avoid blocking the UI.
st.session_state.setdefault("_autosave_enabled", True)
try:
    save_persistent_state()
except Exception:
    pass

st.set_page_config(page_title="GenMentor", page_icon="🧠", layout="wide")
st.logo("./assets/avatar.png")
st.markdown('<style>' + open('./assets/css/main.css').read() + '</style>', unsafe_allow_html=True)

@st.dialog("Confirm Reset")
def show_reset_dialog():
    """Modal dialog for resetting all learner data.

    On confirm: backs up data_store.json with a timestamp suffix, deletes the
    original, disables autosave to prevent a concurrent write racing the delete,
    clears all session state, then navigates to onboarding.
    On cancel: reruns to close the dialog without changes.
    """
    st.warning("All history will be cleared. Do you want to reset?")
    st.divider()
    col_confirm, _space, col_cancel = st.columns([1, 2, 0.7])
    with col_confirm:
        if st.button("Confirm", type="primary"):
            from pathlib import Path
            from datetime import datetime
            import shutil
            try:
                st.session_state["_autosave_enabled"] = False
            except Exception:
                pass
            try:
                data_path = _get_data_store_path()
            except Exception:
                data_path = config.user_data_dir / "data_store.json"
            try:
                data_path.parent.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            if data_path.exists():
                try:
                    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                    backup_path = data_path.parent / f"data_storage-{ts}.json"
                    shutil.copy2(str(data_path), str(backup_path))
                except Exception:
                    pass
                try:
                    data_path.unlink()
                except Exception:
                    pass
            try:
                st.session_state.clear()
            except Exception:
                pass
            try:
                # After clearing state, navigate to onboarding page explicitly
                try:
                    st.switch_page("pages/onboarding.py")
                except Exception:
                    st.rerun()
            except Exception:
                try:
                    st.rerun()
                except Exception:
                    pass
    with col_cancel:
        if st.button("Cancel"):
            # simply rerun to close the dialog without changes
            try:
                st.rerun()
            except Exception:
                try:
                    st.rerun()
                except Exception:
                    pass

# Study navigation: Learning Path is the only entry point; no unlock, any lesson in any order.
# Nav is hidden so the GenMentor pages (onboarding, goals, dashboard) cannot be reached; they stay on
# disk, unregistered. The floating chatbot is rendered by knowledge_document.py only (hidden in Doing lessons).
# Final test: once it is confirmed, it is the only registered page, so every lesson URL lands on it.
from utils import final_test
if final_test.is_locked(st.session_state.get("final_test")):
    test_page = st.Page("pages/final_test.py", title="Final Test", icon=":material/quiz:", default=True, url_path="final_test")
    pg = st.navigation([test_page], position="hidden")
else:
    learning_path = st.Page("pages/learning_path.py", title="Learning Path", icon=":material/flag:", default=True, url_path="learning_path")
    knowledge_document = st.Page("pages/knowledge_document.py", title="Reading", icon=":material/menu_book:", url_path="knowledge_document")
    exercise = st.Page("pages/exercise.py", title="Exercise", icon=":material/edit_note:", url_path="exercise")
    test_page = st.Page("pages/final_test.py", title="Final Test", icon=":material/quiz:", url_path="final_test")
    pg = st.navigation([learning_path, exercise, knowledge_document, test_page], position="hidden")

try:
    if st.session_state.get("_autosave_enabled", True):
        save_persistent_state()
except Exception:
    pass

if len(st.session_state["goals"]) != 0:
    change_selected_goal_id(st.session_state["selected_goal_id"])
    try:
        save_persistent_state()
    except Exception:
        pass

pg.run()

