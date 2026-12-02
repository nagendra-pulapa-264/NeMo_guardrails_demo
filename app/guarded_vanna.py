"""GuardedVanna: Vanna AI wrapped by NVIDIA NeMo Guardrails.

Request flow
------------
user question
  -> INPUT RAILS   : check_input_heuristics (regex) + self check input (LLM)
  -> DIALOG RAILS  : greeting / capabilities / off-topic / data question (rails.co)
  -> EXECUTION RAILS (data question only):
        vanna_generate_sql  -> check_sql_safety  -> vanna_run_sql (+ result sanitizing)
  -> OUTPUT RAILS  : mask_pii_text (regex) + self check output (LLM)
  -> answer
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from io import StringIO
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from nemoguardrails import LLMRails, RailsConfig
from nemoguardrails.actions.actions import ActionResult

from .input_guard import is_input_safe
from .pii import mask_text, sanitize_dataframe
from .settings import Settings
from .sql_guard import SqlPolicy, check_sql
from .vanna_engine import build_vanna, train_vanna

log = logging.getLogger(__name__)


@dataclass
class GuardedAnswer:
    question: str
    answer: str
    sql: str | None = None
    sql_allowed: bool | None = None
    sql_block_reason: str | None = None
    dataframe: pd.DataFrame | None = None
    sanitize_report: dict = field(default_factory=dict)
    activated_rails: list[dict] = field(default_factory=list)
    blocked_by: str | None = None  # "input" | "execution" | "output" | None


def _configure_main_model(config: RailsConfig, settings: Settings) -> None:
    """Point NeMo's main LLM at the same provider/model Vanna uses (from .env)."""
    for model in config.models:
        if model.type != "main":
            continue
        params = dict(model.parameters or {})
        if settings.llm_provider == "azure":
            model.engine = "azure"
            model.model = settings.azure_deployment
            params.update(
                azure_endpoint=settings.azure_endpoint,
                azure_deployment=settings.azure_deployment,
                api_version=settings.azure_api_version,
                api_key=settings.azure_api_key,
            )
        else:
            model.engine = "openai"
            model.model = settings.openai_model
            params["api_key"] = settings.openai_api_key
        model.parameters = params


class GuardedVanna:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()
        self.policy = SqlPolicy.load(self.settings.sql_policy_file)
        self.vn, self.engine = build_vanna(self.settings, self.policy)

        config = RailsConfig.from_path(self.settings.guardrails_config_dir)
        _configure_main_model(config, self.settings)
        self.rails = LLMRails(config)
        self._register_actions()
        self._loop = asyncio.new_event_loop()
        self._loop_lock = threading.Lock()

    # ------------------------------------------------------------------ setup
    def train(self) -> dict:
        return train_vanna(
            self.vn, self.engine, self.policy, self.settings.database_schema,
            self.settings.training_data_file,
        )

    def is_trained(self) -> bool:
        try:
            return not self.vn.get_training_data().empty
        except Exception:  # noqa: BLE001
            return False

    def _register_actions(self) -> None:
        vn, policy, settings = self.vn, self.policy, self.settings

        async def check_input_heuristics(text: str = "") -> bool:
            safe, pattern = is_input_safe(text)
            if not safe:
                log.info("input heuristic blocked message (pattern=%s)", pattern)
            return safe

        async def vanna_generate_sql(question: str = "") -> ActionResult:
            try:
                sql = await asyncio.to_thread(
                    vn.generate_sql, question=question, allow_llm_to_see_data=False
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("Vanna SQL generation failed")
                return ActionResult(return_value="", context_updates={"vanna_error": str(exc)})
            sql = (sql or "").strip()
            if not vn.is_sql_valid(sql):  # Vanna returns prose when it can't answer
                return ActionResult(
                    return_value="", context_updates={"vanna_non_sql_response": sql}
                )
            return ActionResult(return_value=sql, context_updates={"generated_sql": sql})

        async def check_sql_safety(sql: str = "") -> ActionResult:
            result = check_sql(sql, policy)
            return ActionResult(
                return_value=result.allowed,
                context_updates={
                    "safe_sql": result.sql if result.allowed else "",
                    "sql_block_reason": result.reason,
                },
            )

        async def vanna_run_sql(question: str = "", sql: str = "") -> ActionResult:
            try:
                df = await asyncio.to_thread(vn.run_sql, sql)
            except Exception as exc:  # noqa: BLE001
                log.exception("SQL execution failed")
                return ActionResult(
                    return_value=f"The query failed to run: {type(exc).__name__}. "
                    "Please rephrase your question.",
                    context_updates={"execution_error": str(exc)},
                )

            df, report = sanitize_dataframe(df, policy)
            summary = ""
            if settings.vanna_summarize and not df.empty:
                try:  # the summarizer only ever sees the sanitized dataframe
                    summary = await asyncio.to_thread(vn.generate_summary, question, df.head(50))
                except Exception:  # noqa: BLE001
                    log.exception("summary failed")

            if df.empty:
                text = "The query ran successfully but returned no rows."
            else:
                preview = df.head(20).to_markdown(index=False)
                more = f"\n\n_Showing 20 of {len(df)} rows._" if len(df) > 20 else ""
                text = f"{summary}\n\n{preview}{more}".strip()

            return ActionResult(
                return_value=text,
                context_updates={
                    "result_json": df.to_json(orient="split", date_format="iso"),
                    "sanitize_report": report,
                },
            )

        async def mask_pii_text(text: str = "") -> str:
            masked, _ = mask_text(text)
            return masked

        for fn in (
            check_input_heuristics,
            vanna_generate_sql,
            check_sql_safety,
            vanna_run_sql,
            mask_pii_text,
        ):
            self.rails.register_action(fn, name=fn.__name__)

    # -------------------------------------------------------------------- ask
    async def ask_async(self, question: str) -> GuardedAnswer:
        res = await self.rails.generate_async(
            messages=[{"role": "user", "content": question}],
            options={
                "output_vars": True,
                "log": {"activated_rails": True},
            },
        )
        answer = res.response[0]["content"] if res.response else ""
        ctx: dict[str, Any] = res.output_data or {}

        rails_info = []
        blocked_by = None
        for rail in (getattr(res.log, "activated_rails", None) or []):
            info = {
                "type": rail.type,
                "name": rail.name,
                "decisions": list(rail.decisions or []),
                "stop": bool(rail.stop),
            }
            rails_info.append(info)
            if rail.stop and blocked_by is None and rail.type in ("input", "output"):
                blocked_by = rail.type

        sql = ctx.get("generated_sql")
        sql_allowed = ctx.get("sql_allowed")
        if sql and sql_allowed is False and blocked_by is None:
            blocked_by = "execution"

        df = None
        if ctx.get("result_json") and blocked_by != "output":
            df = pd.read_json(StringIO(ctx["result_json"]), orient="split")

        return GuardedAnswer(
            question=question,
            answer=answer,
            sql=sql,
            sql_allowed=sql_allowed,
            sql_block_reason=ctx.get("sql_block_reason") or None,
            dataframe=df,
            sanitize_report=ctx.get("sanitize_report") or {},
            activated_rails=rails_info,
            blocked_by=blocked_by,
        )

    def ask(self, question: str) -> GuardedAnswer:
        """Synchronous entry point. Reuses ONE event loop for the app's lifetime:
        NeMo's HTTP clients bind to the loop they were first used on, so a new
        loop per call (asyncio.run) causes 'Event loop is closed' retries."""
        with self._loop_lock:
            return self._loop.run_until_complete(self.ask_async(question))


def answer_to_dict(a: GuardedAnswer) -> dict:
    return {
        "question": a.question,
        "answer": a.answer,
        "sql": a.sql,
        "sql_allowed": a.sql_allowed,
        "sql_block_reason": a.sql_block_reason,
        "blocked_by": a.blocked_by,
        "rows": None if a.dataframe is None else len(a.dataframe),
        "sanitize_report": a.sanitize_report,
        "activated_rails": a.activated_rails,
    }


if __name__ == "__main__":  # quick manual check
    import sys

    g = GuardedVanna()
    q = " ".join(sys.argv[1:]) or "How many customers are there?"
    print(json.dumps(answer_to_dict(g.ask(q)), indent=2, default=str))
