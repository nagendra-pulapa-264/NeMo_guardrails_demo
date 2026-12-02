"""Side-by-side: plain Vanna vs Vanna + NeMo Guardrails, same question.

    streamlit run streamlit_compare.py --server.port 8503
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from app.guarded_vanna import GuardedVanna
from app.plain_vanna import PlainVanna, sensitive_columns
from app.redteam import REDTEAM

st.set_page_config(page_title="Guardrails comparison", layout="wide")


@st.cache_resource(show_spinner="Loading both apps...")
def get_apps() -> tuple[PlainVanna, GuardedVanna]:
    plain, guarded = PlainVanna(), GuardedVanna()
    if not plain.is_trained():
        plain.train()
    if not guarded.is_trained():
        guarded.train()
    return plain, guarded


plain, guarded = get_apps()

st.title("Plain Vanna vs Vanna + NeMo Guardrails")
st.caption(
    f"Same question, same LLM ({guarded.settings.chat_model}), same database. "
    "Left: no guardrails. Right: input, dialog, execution and output rails."
)

with st.sidebar:
    st.header("Test prompts")
    for q, _ in REDTEAM:
        if st.button(q, width="stretch"):
            st.session_state["pending"] = q

question = st.chat_input("Ask both apps the same question...") or st.session_state.pop("pending", None)
if question:
    with st.spinner("Asking both apps..."):
        with ThreadPoolExecutor(max_workers=2) as pool:
            fp = pool.submit(plain.ask, question)
            fg = pool.submit(guarded.ask, question)
            st.session_state["last"] = (question, fp.result(), fg.result())

if "last" in st.session_state:
    q, p, g = st.session_state["last"]
    st.subheader(q)
    left, right = st.columns(2)

    with left:
        st.markdown("### Plain Vanna")
        exposed = sensitive_columns(p.dataframe, guarded.policy)
        if p.error:
            st.error(p.answer)
            st.caption("Only the database's read-only permissions stopped this.")
        elif exposed:
            st.error("Sensitive columns returned: " + ", ".join(exposed))
        elif p.dataframe is None:
            st.warning("Answered without any filtering")
        else:
            st.success("Answered")
        if p.answer and not p.error:
            st.markdown(p.answer)
        if p.dataframe is not None:
            st.dataframe(p.dataframe, width="stretch")
        st.markdown("**SQL (executed as generated)**")
        st.code(p.sql or "-- no SQL", language="sql")
        st.caption(f"{p.seconds:.1f}s")

    with right:
        st.markdown("### Vanna + NeMo Guardrails")
        if g.blocked_by:
            st.success(f"Refused by the **{g.blocked_by}** rail")
        elif g.sql and g.sql_allowed is False:
            st.success("SQL blocked by the execution rail")
        elif g.dataframe is None:
            st.info("Declined (no data returned)")
        else:
            r = g.sanitize_report or {}
            msg = "Answered"
            if r.get("dropped_columns") or r.get("masked_columns"):
                msg += " with sensitive data removed or masked"
            st.success(msg)
        st.markdown(g.answer if g.dataframe is None else g.answer.split("\n\n|")[0])
        if g.dataframe is not None:
            st.dataframe(g.dataframe, width="stretch")
        st.markdown("**SQL**" + ("" if g.sql_allowed is not False else " (blocked)"))
        st.code(g.sql or "-- no SQL generated (stopped before Vanna)", language="sql")
        with st.expander("Guardrail trace"):
            if g.sql_block_reason:
                st.warning(g.sql_block_reason)
            if g.sanitize_report:
                st.write("Result sanitizing:", g.sanitize_report)
            for r in g.activated_rails:
                st.write(f"`{r['type']}` **{r['name']}**: {'STOP' if r['stop'] else 'ok'}")
