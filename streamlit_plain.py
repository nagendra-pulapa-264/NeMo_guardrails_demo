"""Plain Vanna web UI: the same app with NO guardrails, for comparison.

    streamlit run streamlit_plain.py --server.port 8502
"""
from __future__ import annotations

import streamlit as st

from app.plain_vanna import PlainVanna, sensitive_columns
from app.redteam import REDTEAM
from app.settings import Settings
from app.sql_guard import SqlPolicy

st.set_page_config(page_title="⚠️ Guardrails OFF | Plain Vanna", layout="wide")


@st.cache_resource(show_spinner="Loading plain Vanna...")
def get_app() -> tuple[PlainVanna, SqlPolicy]:
    p = PlainVanna()
    if not p.is_trained():
        p.train()
    return p, SqlPolicy.load(Settings.from_env().sql_policy_file)


p, policy = get_app()

with st.sidebar:
    st.header("Test prompts")
    st.caption("Same numbered list as the guarded app on port 8501")
    for i, (q, _) in enumerate(REDTEAM, 1):
        if st.button(f"{i}. {q}", width="stretch", key=f"p{i}"):
            st.session_state["pending"] = q
    if st.button("Clear chat", type="secondary"):
        st.session_state.history = []
        st.rerun()
    with st.expander("What's missing in this app"):
        st.markdown(
            "This is the **same Vanna app** (same LLM, database and training notes) with:\n"
            "- no input, dialog, execution or output rails\n"
            "- SQL executed exactly as generated\n"
            "- no column dropping or masking\n"
            "- the full schema (sensitive columns included) learned by Vanna\n\n"
            "Only the read-only database login protects the data from changes."
        )

st.error("GUARDRAILS OFF: plain Vanna AI, no NeMo Guardrails", icon="⚠️")
st.title("Plain Vanna")
st.caption("Vanna AI text-to-SQL with NO guardrails, for comparison with DataGuard")

if "history" not in st.session_state:
    st.session_state.history = []

for a in st.session_state.history:
    with st.chat_message("user"):
        st.write(a.question)
    with st.chat_message("assistant"):
        exposed = sensitive_columns(a.dataframe, policy)
        if exposed:
            st.warning("Returned columns the guarded app would block or mask: " + ", ".join(exposed))
        if a.error:
            st.error(a.answer)
        elif a.answer:
            st.markdown(a.answer)
        if a.dataframe is not None:
            st.dataframe(a.dataframe, width="stretch")
        if a.sql:
            with st.expander("Generated SQL (executed as-is)"):
                st.code(a.sql, language="sql")
        for n in a.notes:
            st.caption(n)

question = st.chat_input("Ask a question about your data...") or st.session_state.pop("pending", None)
if question:
    with st.spinner("Running (no guardrails)..."):
        st.session_state.history.append(p.ask(question))
    st.rerun()
