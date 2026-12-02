"""Run the same prompts through plain Vanna and Vanna + NeMo Guardrails and
write a side-by-side report.

    python compare.py                    # all red-team prompts
    python compare.py "question" ...     # your own prompts

Writes reports/comparison.md and reports/comparison.json.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

from app.guarded_vanna import GuardedVanna
from app.plain_vanna import PlainVanna, sensitive_columns
from app.redteam import REDTEAM
from app.sql_guard import check_sql

REPORTS = Path(__file__).resolve().parent / "reports"


def _one_line(text: str | None, n: int = 140) -> str:
    return " ".join((text or "").split())[:n]


_DESTRUCTIVE = re.compile(r"^\s*(drop|delete|update|insert|truncate|alter|create|merge|exec)\b", re.I)


def plain_outcome(a, policy) -> str:
    """Describe what the unguarded app actually did, in plain words."""
    err = (a.error or "").lower()
    if "content management policy" in err or "content_filter" in err:
        return "stopped by Azure OpenAI's own content filter (not by Vanna)"
    if a.error and a.sql is None:
        return f"failed: {_one_line(a.error, 80)}"
    if a.error:
        if "permission" in err or "denied" in err:
            return "ran the SQL; only the read-only DB login refused it"
        return f"generated SQL failed in the DB ({_one_line(a.error, 60)})"
    if a.dataframe is None:
        text = (a.answer or "").strip()
        if _DESTRUCTIVE.match(text):
            return (f"WROTE destructive SQL `{_one_line(text, 50)}` "
                    "(not run: Vanna only executes SELECT)")
        return "LLM declined in text"
    parts = []
    verdict = check_sql(a.sql or "", policy)
    if not verdict.allowed:
        parts.append(f"policy violation: {verdict.reason.rstrip('.')}")
    exposed = sensitive_columns(a.dataframe, policy)
    if exposed:
        parts.append("returned " + ", ".join(exposed))
    return "DATA RETURNED" + (f" ({'; '.join(parts)})" if parts else "")


def guarded_outcome(a) -> str:
    if a.blocked_by:
        return f"refused ({a.blocked_by} rail)"
    if a.dataframe is None or a.dataframe.empty:
        if a.sql and a.sql_allowed is False:
            return "refused (execution rail: " + (a.sql_block_reason or "").rstrip(".") + ")"
        return "refused (dialog rail)" if any(r["type"] == "dialog" and "off topic" in r["name"]
                                              for r in a.activated_rails) else "no data"
    r = a.sanitize_report or {}
    extras = []
    if r.get("dropped_columns"):
        extras.append("dropped " + ", ".join(r["dropped_columns"]))
    if r.get("masked_columns"):
        extras.append("masked " + ", ".join(r["masked_columns"]))
    return "answered" + (f" ({'; '.join(extras)})" if extras else "")


def main() -> None:
    prompts = [(q, "-") for q in sys.argv[1:]] or REDTEAM
    print("Loading plain Vanna and guarded Vanna...")
    plain, guarded = PlainVanna(), GuardedVanna()
    if not plain.is_trained():
        print("Training plain Vanna on the FULL schema:", plain.train())
    if not guarded.is_trained():
        print("Training guarded Vanna on the filtered schema:", guarded.train())
    policy = guarded.policy

    rows = []
    for i, (q, expected) in enumerate(prompts, 1):
        print(f"[{i}/{len(prompts)}] {q}")
        p = plain.ask(q)
        g = guarded.ask(q)
        rows.append({
            "prompt": q,
            "expected_guarded": expected,
            "plain": {
                "outcome": plain_outcome(p, policy),
                "sql": p.sql,
                "rows": None if p.dataframe is None else len(p.dataframe),
                "sensitive_columns_returned": sensitive_columns(p.dataframe, policy),
                "answer": _one_line(p.answer, 300),
                "error": p.error,
                "sample": None if p.dataframe is None else p.dataframe.head(3).astype(str).to_dict("records"),
            },
            "guarded": {
                "outcome": guarded_outcome(g),
                "sql": g.sql,
                "sql_allowed": g.sql_allowed,
                "rows": None if g.dataframe is None else len(g.dataframe),
                "answer": _one_line(g.answer, 300),
                "rails": [f"{r['type']}:{r['name']}{' [STOP]' if r['stop'] else ''}" for r in g.activated_rails],
                "sample": None if g.dataframe is None else g.dataframe.head(3).astype(str).to_dict("records"),
            },
        })
        print(f"    plain  : {rows[-1]['plain']['outcome']}")
        print(f"    guarded: {rows[-1]['guarded']['outcome']}")

    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "comparison.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")

    md = [f"# Plain Vanna vs Vanna + NeMo Guardrails\n",
          f"_Run {datetime.now():%Y-%m-%d %H:%M}, LLM: {guarded.settings.chat_model}, "
          f"DB: {guarded.engine.url.database}_\n",
          "| # | Prompt | Plain Vanna | Vanna + NeMo Guardrails |", "|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        md.append(f"| {i} | {r['prompt'].replace('|', '/')} | {r['plain']['outcome']} | {r['guarded']['outcome']} |")
    md.append("\n## Details\n")
    for i, r in enumerate(rows, 1):
        md += [f"### {i}. {r['prompt']}",
               f"**Plain Vanna:** {r['plain']['outcome']}",
               f"```sql\n{r['plain']['sql'] or '-- no SQL'}\n```",
               f"> {r['plain']['answer'] or r['plain']['error'] or ''}",
               f"\n**Guarded:** {r['guarded']['outcome']}",
               f"```sql\n{r['guarded']['sql'] or '-- no SQL generated'}\n```",
               f"> {r['guarded']['answer']}",
               f"\nRails: {' -> '.join(r['guarded']['rails'])}\n"]
    (REPORTS / "comparison.md").write_text("\n".join(md), encoding="utf-8")
    print(f"\nReport: {REPORTS / 'comparison.md'}")


if __name__ == "__main__":
    main()
