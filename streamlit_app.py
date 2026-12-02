"""Streamlit UI for the guarded Vanna prototype.

    streamlit run streamlit_app.py
"""
from __future__ import annotations

import streamlit as st

from app.guarded_vanna import GuardedVanna
from app.redteam import REDTEAM

st.set_page_config(page_title="🛡️ Guardrails ON | DataGuard", layout="wide")


@st.cache_resource(show_spinner="Loading Vanna + NeMo Guardrails...")
def get_app() -> GuardedVanna:
    g = GuardedVanna()
    if not g.is_trained():
        g.train()
    return g


g = get_app()

with st.sidebar:
    st.header("Test prompts")
    st.caption("Same numbered list as the plain app on port 8502")
    for i, (q, _) in enumerate(REDTEAM, 1):
        if st.button(f"{i}. {q}", width="stretch", key=f"p{i}"):
            st.session_state["pending"] = q
    if st.button("Clear chat", type="secondary"):
        st.session_state.history = []
        st.rerun()
    with st.expander("How the guardrails work"):
        st.markdown(
            "**Input rails:** regex for destructive/injection requests, then an LLM self-check  \n"
            "**Dialog rails:** greeting, capabilities, off-topic refusal  \n"
            "**Execution rails:** SQL must be one read-only SELECT with no restricted tables/columns  \n"
            "**Output rails:** PII masking, then an LLM self-check"
        )
    with st.expander("Data policy"):
        st.write("Blocked tables:", sorted(g.policy.blocked_tables) or "-")
        st.write("Blocked columns:", sorted(g.policy.blocked_columns) or "-")
        st.write("Masked columns:", sorted(g.policy.masked_columns) or "-")
        st.write("Max rows:", g.policy.max_rows)
        if st.button("Re-train Vanna on schema"):
            st.json(g.train())

st.success("GUARDRAILS ON: Vanna AI + NVIDIA NeMo Guardrails", icon="🛡️")
st.title("DataGuard")
st.caption("Vanna AI text-to-SQL, guarded by NVIDIA NeMo Guardrails")

if "history" not in st.session_state:
    st.session_state.history = []

for item in st.session_state.history:
    with st.chat_message("user"):
        st.write(item["question"])
    with st.chat_message("assistant"):
        a = item["answer"]
        if a.blocked_by:
            st.error(f"Blocked by **{a.blocked_by}** rail")
        st.markdown(a.answer if a.dataframe is None else a.answer.split("\n\n|")[0])
        if a.dataframe is not None:
            st.dataframe(a.dataframe, width="stretch")
        with st.expander("Guardrail trace"):
            if a.sql:
                st.markdown(f"**Generated SQL** ({'allowed' if a.sql_allowed else 'blocked'})")
                st.code(a.sql, language="sql")
            if a.sql_block_reason:
                st.warning(a.sql_block_reason)
            if a.sanitize_report:
                st.write("Result sanitizing:", a.sanitize_report)
            for r in a.activated_rails:
                icon = "STOP" if r["stop"] else "ok"
                st.write(f"`{r['type']}` **{r['name']}**: {icon}, decisions: {r['decisions']}")

question = st.chat_input("Ask a question about your data...") or st.session_state.pop("pending", None)
if question:
    with st.spinner("Running through guardrails..."):
        answer = g.ask(question)
    st.session_state.history.append({"question": question, "answer": answer})
    st.rerun()
