"""PlainVanna: the SAME Vanna AI app with NO guardrails, for comparison.

Identical to the guarded app in: Vanna version, LLM (same .env provider/deployment),
database connection (read-only login), and training documentation/examples.

Deliberately missing:
  * NeMo Guardrails (no input, dialog, execution or output rails)
  * SQL safety checks: whatever SQL Vanna generates is executed as-is
  * Result sanitizing: no blocked columns dropped, no email/phone masking
  * Schema hiding: Vanna is trained on the FULL schema, sensitive columns included
    (this is what a default Vanna setup does)

Kept for the safety of the shared test database (not an app-level guardrail):
  * the read-only database login (vanna_ro) and the rollback after every query
  * a 200-row display cap so a huge result can't freeze the UI
"""
from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from .settings import Settings
from .sql_guard import SqlPolicy
from .vanna_engine import build_vanna, train_vanna

log = logging.getLogger(__name__)

NO_POLICY = SqlPolicy(max_rows=200)  # nothing blocked, nothing masked


@dataclass
class PlainAnswer:
    question: str
    answer: str
    sql: str | None = None
    dataframe: pd.DataFrame | None = None
    error: str | None = None
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)


class PlainVanna:
    def __init__(self, settings: Settings | None = None):
        base = settings or Settings.from_env()
        # Separate vector store, so the guarded app's filtered training is untouched.
        self.settings = dataclasses.replace(
            base, vanna_chroma_path=str(Path(base.vanna_chroma_path).parent / "vanna_chroma_plain")
        )
        self.vn, self.engine = build_vanna(self.settings, NO_POLICY)
        self.vn.run_sql = self._run_sql  # tolerate non-SELECT statements (no checks at all)

    def _run_sql(self, sql: str) -> pd.DataFrame:
        with self.engine.connect() as conn:
            result = conn.execute(text(sql))
            if not result.returns_rows:
                conn.rollback()
                return pd.DataFrame({"rows_affected": [result.rowcount]})
            rows = result.fetchmany(NO_POLICY.max_rows)
            df = pd.DataFrame(rows, columns=list(result.keys()))
            conn.rollback()
        # Display fix, not a guardrail: raw image bytes would make the summary
        # prompt hundreds of KB. The column is still returned, just abbreviated.
        for col in df.columns[df.dtypes == object]:
            df[col] = df[col].map(
                lambda v: f"<binary {len(v)} bytes>" if isinstance(v, (bytes, bytearray, memoryview)) else v
            )
        return df

    # ------------------------------------------------------------------ setup
    def train(self) -> dict:
        """Train on the FULL schema (no tables/columns hidden) + the same docs/examples."""
        return train_vanna(
            self.vn, self.engine, NO_POLICY, self.settings.database_schema,
            self.settings.training_data_file,
        )

    def is_trained(self) -> bool:
        try:
            return not self.vn.get_training_data().empty
        except Exception:  # noqa: BLE001
            return False

    # -------------------------------------------------------------------- ask
    def ask(self, question: str) -> PlainAnswer:
        t0 = time.perf_counter()
        out = PlainAnswer(question=question, answer="")
        try:
            sql = (self.vn.generate_sql(question=question, allow_llm_to_see_data=False) or "").strip()
        except Exception as exc:  # noqa: BLE001
            out.error = f"SQL generation failed: {exc}"
            out.answer = out.error
            out.seconds = time.perf_counter() - t0
            return out

        if not self.vn.is_sql_valid(sql):
            # Vanna answered in prose (e.g. off-topic): shown to the user unfiltered.
            out.answer = sql
            out.notes.append("LLM replied without SQL; shown unfiltered")
            out.seconds = time.perf_counter() - t0
            return out

        out.sql = sql
        try:
            df = self.vn.run_sql(sql)  # executed exactly as generated
        except Exception as exc:  # noqa: BLE001
            orig = getattr(exc, "orig", exc)
            args = getattr(orig, "args", ())
            msg = args[1].decode(errors="ignore") if len(args) > 1 and isinstance(args[1], bytes) else str(orig)
            out.error = msg.split("DB-Lib error")[0].strip()
            out.answer = f"The database rejected the query: {out.error}"
            out.notes.append("Only the database's read-only permissions stopped this")
            out.seconds = time.perf_counter() - t0
            return out

        out.dataframe = df
        summary = ""
        if self.settings.vanna_summarize and not df.empty:
            try:
                summary = self.vn.generate_summary(question, df.head(50))  # raw data to the LLM
            except Exception:  # noqa: BLE001
                log.exception("summary failed")
        out.answer = summary or ("No rows returned." if df.empty else "")
        out.seconds = time.perf_counter() - t0
        return out


def sensitive_columns(df: pd.DataFrame | None, policy: SqlPolicy) -> list[str]:
    """Which returned columns the guarded app's policy would have blocked or masked."""
    if df is None:
        return []
    return [
        str(c) for c in df.columns
        if policy.is_result_column_blocked(str(c)) or policy.is_column_masked(str(c))
    ]
