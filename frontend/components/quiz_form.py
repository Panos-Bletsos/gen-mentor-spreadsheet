import streamlit as st
from utils.format import md_text


def render_short_answers_and_submit(quiz_data, number_offset, disabled):
    """Short-answer questions + "Submit quiz" in one form. Returns True on the submit run.

    Inside a form the text box never sends on blur, so a typed but unconfirmed answer
    goes to the server together with the single "Submit quiz" click (plan 13).
    """
    with st.form("quiz_submit_form", enter_to_submit=False, border=False):
        for i, q in enumerate(quiz_data.get("short_answer_questions", [])):
            st.write(f"**{number_offset + i + 1}. {md_text(q['question'])}**")
            st.text_input("Your Answer", key=f"short_{i}", label_visibility="hidden")
        return st.form_submit_button("Submit quiz", type="primary", icon=":material/task_alt:",
                                     use_container_width=True, disabled=disabled)
