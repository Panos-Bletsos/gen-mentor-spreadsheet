import json
import math
import time
import copy
import re
import streamlit as st
import streamlit.components.v1 as components
import urllib.parse as urlparse
from components.time_tracking import track_session_learning_start_time
from utils.request_api import draft_knowledge_points, explore_knowledge_points, generate_document_quizzes, integrate_learning_document, update_learner_profile
from utils.format import document_stats, md_text, prepare_markdown_document
from utils.state import get_current_session_uid, initialize_session_state, mark_lesson_done, save_persistent_state
from utils.event_log import collect_quiz_answers, log_event
from components.chatbot import render_chatbot
from components.quiz_form import render_short_answers_and_submit
from config import use_mock_data, use_search
from assets.js.doc_reading import doc_reading_auto_scroll_js
from utils import final_test

# Right after a server (re)start, a browser already on this URL runs this page without main.py
# (Streamlit falls back to the pages/ folder). Load the saved state first, or the saves below overwrite it.
initialize_session_state()

# Lock guard: once the final test is confirmed, lessons are closed for good.
if final_test.is_locked(st.session_state.get("final_test")):
    st.switch_page("pages/final_test.py")
    st.stop()


st.markdown('<style>' + open('./assets/css/main.css').read() + '</style>', unsafe_allow_html=True)


def render_learning_content():
    if 'if_render_qizzes' not in st.session_state:
        st.session_state['if_render_qizzes'] = False
        try:
            save_persistent_state()
        except Exception:
            pass

    goal = st.session_state["goals"][st.session_state["selected_goal_id"]]
    if not goal["learning_path"]:
        st.error("Learning path is still scheduling. Please visit this page later.")
        return

    render_session_details(goal)
    session_uid = get_current_session_uid()
    session_id = st.session_state["selected_session_id"]
    selected_gid = st.session_state["selected_goal_id"]
    is_document_available = st.session_state["document_caches"].get(session_uid, False)
    if not is_document_available and not st.session_state["if_updating_learner_profile"]:
        learning_content = render_content_preparation(goal)
        if learning_content is None:
            st.error("Failed to prepare knowledge content.")
            return
    else:
        track_session_learning_start_time()
        learning_content = st.session_state["document_caches"].get(session_uid, "")
        
        render_type = "by_section"
        document = learning_content["document"]
        if render_type == "by_section":
            render_document_content_by_section(document)
        else:
            render_document_content_by_document(document)

        if st.session_state['if_render_qizzes']:
            quiz_data = learning_content["quizzes"]
            render_questions(quiz_data)
            selected_sid = st.session_state["selected_session_id"]
            complete_button_status = True if goal["learning_path"][st.session_state["selected_session_id"]]["if_learned"] else False
            n_before = (len(quiz_data['single_choice_questions']) + len(quiz_data['multiple_choice_questions'])
                        + len(quiz_data['true_false_questions']))
            # Text lesson done = "Submit quiz" clicked. Short answers share a form with the
            # button so a typed answer is sent with the first click.
            submitted = render_short_answers_and_submit(
                quiz_data, n_before,
                disabled=complete_button_status or st.session_state["if_updating_learner_profile"])
            if submitted:
                # Log on the click run, while the quiz widget values are in session state.
                for a in collect_quiz_answers(quiz_data, st.session_state):
                    log_event("quiz_answered", **a)
                st.session_state["if_updating_learner_profile"] = True
                try:
                    save_persistent_state()
                except Exception:
                    pass
                st.rerun()

            st.divider()
            render_motivataional_triggers()


def render_motivataional_triggers():
    curr_time = time.time()
    session_uid = get_current_session_uid()
    session_learning_times = st.session_state["session_learning_times"][session_uid]
    last_session_trigger_time = session_learning_times["trigger_time_list"][-1]
    last_session_trigger_time_index = len(session_learning_times["trigger_time_list"])
    trigger_interval = 60 * 3
    if curr_time - last_session_trigger_time > trigger_interval:
        if last_session_trigger_time_index % 2 == 0:
            st.toast("🌟 Stay hydrated and keep a healthy posture.")
        else:
            st.toast("🚀 Keep up the good work!")
        session_learning_times["trigger_time_list"].append(curr_time)

def render_session_details(goal):
    selected_sid = st.session_state["selected_session_id"]
    session_uid = get_current_session_uid()
    session_info = goal["learning_path"][selected_sid]

    col1, col2, col3, col4 = st.columns([1, 2, 1, 1])
    with col1:
        if st.button("Back", icon=":material/arrow_back:", key="back-learning-center"):
            st.session_state["current_page"][session_uid] = 0
            save_persistent_state()
            st.switch_page("pages/learning_path.py")

    with col4:
        if st.session_state.get("if_updating_learner_profile"):
            # No learner-profile update during the study; the stub profile stays the same.
            st.session_state["if_updating_learner_profile"] = False
            goal["learning_path"][selected_sid]["if_learned"] = True
            if get_current_session_uid() in st.session_state["session_learning_times"]:
                st.session_state["session_learning_times"][get_current_session_uid()]["end_time"] = time.time()
            mark_lesson_done(st.session_state["current_lesson"]["id"])  # writes the lesson_done line
            st.switch_page("pages/learning_path.py")

    st.write(f"# {md_text(session_info['id'])}")
    st.write(f"# {md_text(session_info['title'])}")

    with st.container(border=True):
        st.info(md_text(session_info["abstract"]))
        associated_skills = session_info["associated_skills"]
        st.write("**Associated Skills:**")
        for i, skill_name in enumerate(associated_skills):
            st.write(f"- {md_text(skill_name)}")

def render_content_preparation(goal):
    selected_sid = st.session_state["selected_session_id"]
    learning_session = goal["learning_path"][selected_sid]
    session_uid = get_current_session_uid()
    if use_mock_data:
        st.warning("Using mock data for knowledge document.")
        file_path = "./assets/data_example/knowledge_document.json"
        learning_content = load_knowledge_point_content(file_path)
        log_event("document_ready", **document_stats((learning_content or {}).get("document")))  # text length, start of text lesson time
        st.session_state["document_caches"][session_uid] = learning_content
        try:
            save_persistent_state()
        except Exception:
            pass
        return learning_content

    # Stage results survive a Streamlit rerun mid-pipeline, so a rerun or a
    # retry after an error resumes at the stage that has not finished yet.
    stages = st.session_state.setdefault("_doc_stages", {}).setdefault(session_uid, {})
    if stages.get("kp") is None:
        with st.spinner("Stage 1/4 - Exploring knowledge Points..."):
            stages["kp"] = explore_knowledge_points(
                goal["learner_profile"],
                goal["learning_path"],
                learning_session,
            )
    knowledge_points = stages["kp"]
    if knowledge_points is None:
        st.error("Failed to explore knowledge points.")
        return
    else:
        st.success("Stage 1/4 🔍 Knowledge points explored successfully.")
        with st.expander("View Explored Knowledge Points", expanded=False):
            for kp in knowledge_points:
                st.write(f"- {kp['name']} (`{kp['type']}`)")
    if stages.get("drafts") is None:
        with st.spinner("Stage 2/4 - Drafting knowledge points..."):
            stages["drafts"] = draft_knowledge_points(
                goal["learner_profile"],
                goal["learning_path"],
                learning_session,
                knowledge_points,
                use_search=use_search,
                allow_parallel=True,
            )
    knowledge_drafts = stages["drafts"]
    if knowledge_drafts is None:
        st.error("Failed to draft knowledge points.")
        return
    st.success("Stage 2/4 📝 Knowledge points drafted successfully.")
    if stages.get("doc") is None:
        with st.spinner("Stage 3/4 - Integrating knowledge document..."):
            document_structure = integrate_learning_document(
                goal["learner_profile"],
                goal["learning_path"],
                learning_session,
                knowledge_points,
                knowledge_drafts,
                output_markdown=False,
            )
            if document_structure is None:
                st.error("Failed to integrate knowledge document.")
                return
            stages["doc"] = prepare_markdown_document(document_structure, knowledge_points, knowledge_drafts)
    learning_document = stages["doc"]
    if learning_document is None:
        st.error("Failed to integrate knowledge document.")
        return
    st.success("Stage 3/4 📚 Knowledge document integrated successfully.")
    learning_content = {"document": learning_document}
    if stages.get("quizzes") is None:
        with st.spinner("Stage 4/4 - Generating document quizzes..."):
            stages["quizzes"] = generate_document_quizzes(
                goal["learner_profile"],
                learning_document,
                single_choice_count=3,
                multiple_choice_count=1,
                true_false_count=1,
                short_answer_count=1,
            )
    quizzes = stages["quizzes"]
    if quizzes is None:
        st.error("Failed to generate quizzes.")
        return
    learning_content["quizzes"] = quizzes
    st.success("Stage 4/4 🎯 Document quizzes generated successfully.")
    # Text lesson time starts when the reading text is ready. Once per lesson:
    # after this line the page always takes the cached branch.
    log_event("document_ready", **document_stats(learning_document))  # text length
    st.session_state["document_caches"][session_uid] = learning_content
    st.session_state["_doc_stages"].pop(session_uid, None)
    try:
        save_persistent_state()
    except Exception:
        pass
    st.rerun()
    return learning_content

def render_document_content_by_section(document):
    selected_gid = st.session_state["selected_goal_id"]
    session_id = st.session_state["selected_session_id"]
    if "current_page" not in st.session_state or not isinstance(st.session_state["current_page"], dict):
        st.session_state["current_page"] = {}

    titles = re.findall(r'^(#+)\s*(.*)', document, re.MULTILINE)

    section_starts = []
    start_idx = 0
    for title in titles:
        if title[0] == "#":
            continue
        elif title[0] == "##":
            start_idx = document.find(title[1], start_idx)
            section_starts.append(start_idx-3)
    section_documents = []
    for i in range(len(section_starts)):
        start_idx = section_starts[i]
        end_idx = section_starts[i + 1] if i + 1 < len(section_starts) else len(document)
        section_documents.append(document[start_idx:end_idx-1].strip())

    page_key = f"{selected_gid}-{session_id}"
    try:
        params = dict(st.query_params)
    except Exception:
        params = {}

    if 'gm_page' in params:
        try:
            p = int(params['gm_page'])
            p = max(0, min(p, len(section_documents) - 1))
            st.session_state['current_page'][page_key] = p
            try:
                save_persistent_state()
            except Exception:
                pass
        except Exception:
            pass
    if 'gm_anchor' in params and params['gm_anchor']:
        try:
            st.session_state[f"{page_key}__pending_anchor_text"] = urlparse.unquote(params['gm_anchor'])
        except Exception:
            st.session_state[f"{page_key}__pending_anchor_text"] = params['gm_anchor']

    current_page = st.session_state['current_page'].get(page_key, 0)

    prev_page_key = f"{page_key}__prev"
    prev_page = st.session_state.get(prev_page_key, None)
    if prev_page is None or prev_page != current_page or st.session_state.get(f"{page_key}__pending_anchor_text"):
        pending_anchor_text = st.session_state.get(f"{page_key}__pending_anchor_text")
        pending_anchor_js = json.dumps(pending_anchor_text) if pending_anchor_text else 'null'
        components.html(doc_reading_auto_scroll_js.replace("PENDING_ANCHOR_PLACEHOLDER", pending_anchor_js),
            height=1,
        )
        st.session_state[prev_page_key] = current_page
        st.session_state[f"{page_key}__pending_anchor_text"] = None
        try:
            save_persistent_state()
        except Exception:
            pass
    st.markdown(md_text(section_documents[current_page]))

    st.sidebar.header("Document Structure")
    curr_l2 = 0
    curr_l3 = 0
    page_idx_counter = -1
    for m in re.finditer(r'^(#+)\s*(.+)$', document, re.MULTILINE):
        level_marks, title_txt = m.group(1), m.group(2).strip()
        level_len = len(level_marks)
        if level_len == 1:
            continue
        if level_len == 2:
            page_idx_counter += 1
            curr_l2 += 1
            curr_l3 = 0
            if st.sidebar.button(f"{curr_l2}. {md_text(title_txt)}", key=f"toc_l2_{page_idx_counter}", type="primary" if page_idx_counter == current_page else "secondary"):
                st.session_state.setdefault("current_page", {})[page_key] = page_idx_counter
                st.rerun()
            st.sidebar.markdown("")

        elif level_len == 3 and page_idx_counter >= 0:
            curr_l3 += 1
            st.sidebar.markdown(f"&nbsp;&nbsp;&nbsp;[{curr_l2}.{curr_l3}. {md_text(title_txt)}](#{title_txt.lower().replace('$', '').replace(' ', '-').replace('，','').replace('。','')})", unsafe_allow_html=True)

    col_prev, col_center, col_next= st.columns([1, 4, 1])
    if current_page > 0:
        if col_prev.button("Previous Page", icon=":material/arrow_back:", use_container_width=True, key="prev-section-page"):
            new_page = current_page - 1
            st.session_state["current_page"][page_key] = new_page
            try:
                save_persistent_state()
            except Exception:
                pass
            st.rerun()
    if current_page < len(section_documents) - 1:
        if col_next.button("Next Page", icon=":material/arrow_forward:", use_container_width=True, key="next-section-page"):
            new_page = current_page + 1
            st.session_state["current_page"][page_key] = new_page
            try:
                save_persistent_state()
            except Exception:
                pass
            st.rerun()

    st.divider()

    if current_page == len(section_documents) - 1:
        st.session_state["if_render_qizzes"] = True
    else:
        st.session_state["if_render_qizzes"] = False

    
def render_document_content_by_document(document):
    st.session_state["if_render_qizzes"] = True

    titles = re.findall(r'^(#+)\s*(.*)', document, re.MULTILINE)

    sections = []
    for level, title in titles:
        section = {'level': len(level), 'title': title}
        sections.append(section)

    sidebar_content = ""
    curr_level_1_idx = 0
    curr_level_2_idx = 0
    curr_level_3_idx = 0
    for i, section in enumerate(sections):
        anchor = re.sub(r'[^\w\s]', '-', section["title"].lower()).replace(" ", "-")
        if section["level"] == 1:
            continue
        if section["level"] == 2:
            curr_level_2_idx += 1
            curr_level_3_idx = 0
            sidebar_content += f"[**{curr_level_2_idx}. {md_text(section['title'])}**](#{anchor})\n"
        elif section["level"] == 3:
            curr_level_3_idx += 1
            sidebar_content += f"> [{curr_level_2_idx}.{curr_level_3_idx}. {md_text(section['title'])}](#{anchor})\n\n"

    st.sidebar.header("Document Structure")
    st.sidebar.markdown(sidebar_content)

    st.markdown(md_text(document))

    for section in sections:
        anchor = section["title"].replace(" ", "").replace("，", "").replace("。", "")
        st.markdown(f"<a name='{anchor}'></a>", unsafe_allow_html=True)


def render_questions(quiz_data):
    st.subheader("💡 Test Your Knowledge")
    for i, q in enumerate(quiz_data['single_choice_questions']):
        st.write(f"**{i+1}. {md_text(q['question'])}**")
        selected_option = st.radio("Options", q['options'], format_func=md_text, key=f"single_{i}", index=None, label_visibility="hidden")
        if selected_option is not None:
            correct_option_idx = q['correct_option']
            correct_option = q['options'][correct_option_idx]
            if selected_option == correct_option:
                st.success("Correct!")
            else:
                st.error("Incorrect.")
            with st.expander("Explanation", expanded=True, icon=":material/info:"):
                st.write(md_text(q['explanation']))

    for i, q in enumerate(quiz_data['multiple_choice_questions']):
        st.write(f"**{len(quiz_data['single_choice_questions']) + i + 1}. {md_text(q['question'])}**")
        
        selected_options = []
        for j, option in enumerate(q['options']):
            if st.checkbox(md_text(option), key=f"multi_{i}_option_{j}"):
                selected_options.append(option)

        if st.button("Submit", key=f"multi_submit_{i}"):
            correct_options = set(q['options'][correct_option_idx] for correct_option_idx in q['correct_options'])
            if set(selected_options) == set(correct_options):
                st.success("Correct!")
            else:
                st.error("Some options are incorrect.")
            with st.expander("Explanation", expanded=False):
                st.write(md_text(q['explanation']))

    for i, q in enumerate(quiz_data['true_false_questions']):
        st.write(f"**{len(quiz_data['single_choice_questions']) + len(quiz_data['multiple_choice_questions']) + i + 1}. {md_text(q['question'])}**")
        selected_answer = st.radio("True or False?", ["True", "False"], key=f"tf_{i}", label_visibility="hidden", index=None)
        correct_answer = "True" if q['correct_answer'] else "False"
        if selected_answer:
            if selected_answer == correct_answer:
                st.success("Correct!")
            else:
                st.error("Incorrect.")
            with st.expander("Explanation", expanded=False):
                st.write(md_text(q['explanation']))

def render_content_feedback_form(goal):
    st.header("🌟 Value Your Feedback!") 
    with st.form("feedback_form"):
        st.info("Your feedback helps us improve the learning experience.\nPlease take a moment to share your thoughts.")

        col1, col2 = st.columns([1, 3])
        col1.write("Clarity of Content")
        clarity = col2.feedback("stars", key="clarity")

        col1, col2 = st.columns([1, 3])
        col1.write("Relevance to Goals")
        relevance = col2.feedback("stars", key="relevance")

        col1, col2 = st.columns([1, 3])
        col1.write("Depth of Content")
        depth = col2.feedback("stars", key="depth")

        col1, col2 = st.columns([1, 3])
        col1.write("Engagement Level")
        engagement = col2.feedback("faces", key="engagement")

        additional_comments = st.text_area("Additional Comments", max_chars=500)
        feedback_data = {
            "clarity": clarity,
            "relevance": relevance,
            "depth": depth,
            "engagement": engagement,
            "additional_comments": additional_comments
        }
        submitted = st.form_submit_button("Submit Feedback", on_click=update_learner_profile_with_feedback, kwargs={"feedback_data": feedback_data, "goal": goal})
        if submitted:
            st.success("Thank you for your feedback!")

def update_learner_profile_with_feedback(goal, feedback_data, session_information=""):
    st.toast("Updating your profile...")
    if session_information != "":
        session_information = copy.deepcopy(session_information)
        session_information["if_learned"] = True
    new_learner_profile = update_learner_profile(goal["learner_profile"], feedback_data, session_information=session_information)
    if new_learner_profile is None:
        st.error("Failed to update learner profile. Please try again.")
        return False
    else:
        goal["learner_profile"] = new_learner_profile
        st.toast("🎉 Your profile has been updated!")
        return True

def load_knowledge_point_content(file_path):
    try:
        knowledge_document = json.load(open(file_path))
        return knowledge_document
    except FileNotFoundError:
        st.error("Knowledge document not found. Please make sure `knowledge_document.md` is in the correct directory.")
        return None

_lesson = st.session_state.get("current_lesson")
if not _lesson or _lesson.get("condition") != "Text":
    st.switch_page("pages/learning_path.py")

render_chatbot()
render_learning_content()
