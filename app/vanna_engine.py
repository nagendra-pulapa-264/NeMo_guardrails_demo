"""Vanna AI base application: text-to-SQL over any SQLAlchemy-supported database."""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd
import yaml
from openai import AzureOpenAI, OpenAI
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from vanna.chromadb import ChromaDB_VectorStore
from vanna.openai import OpenAI_Chat

from .settings import PROJECT_ROOT, Settings
from .sql_guard import SqlPolicy

_log = logging.getLogger(__name__)

DIALECTS = {
    "sqlite": "SQLite",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mariadb": "MySQL",
    "mssql": "T-SQL / Microsoft SQL Server",
    "oracle": "Oracle SQL",
    "snowflake": "Snowflake SQL",
    "bigquery": "BigQuery SQL",
    "duckdb": "DuckDB SQL",
}


class MyVanna(ChromaDB_VectorStore, OpenAI_Chat):
    """Vanna = vector store (RAG over schema/docs/examples) + LLM."""

    def __init__(self, config: dict, client=None):
        ChromaDB_VectorStore.__init__(self, config=config)
        OpenAI_Chat.__init__(self, client=client, config=config)

    def log(self, message: str, title: str = "Info") -> None:
        # Vanna prints every prompt/response; route it to debug logging instead.
        _log.debug("%s: %s", title, message)


def make_engine(settings: Settings) -> Engine:
    """Create the DB engine. On PostgreSQL every session is forced READ ONLY and
    the search_path is set to DATABASE_SCHEMA, so writes fail at the database
    even if the connecting user (e.g. 'postgres') has full privileges."""
    connect_args: dict = {}
    if settings.database_url.startswith("postgresql"):
        opts = ["-c default_transaction_read_only=on", "-c statement_timeout=30000"]
        if settings.database_schema:
            opts.append(f"-c search_path={settings.database_schema},public")
        connect_args = {"options": " ".join(opts), "connect_timeout": 10}
    return create_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)


def build_vanna(settings: Settings, policy: SqlPolicy) -> tuple[MyVanna, Engine]:
    settings.require_llm()
    config = {
        "model": settings.chat_model,  # on Azure this is the deployment name
        "path": settings.vanna_chroma_path,
        "temperature": 0.0,
    }
    if settings.llm_provider == "azure":
        client = AzureOpenAI(
            azure_endpoint=settings.azure_endpoint,
            api_key=settings.azure_api_key,
            api_version=settings.azure_api_version,
        )
    else:
        client = OpenAI(api_key=settings.openai_api_key)
    vn = MyVanna(config=config, client=client)

    engine = make_engine(settings)

    def run_sql(sql: str) -> pd.DataFrame:
        # Read-only transaction + hard row cap. The SQL has already passed the
        # execution rail; use a read-only DB user as the final layer of defense.
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            rows = result.fetchmany(policy.max_rows)
            df = pd.DataFrame(rows, columns=list(result.keys()))
            conn.rollback()
        return df

    vn.run_sql = run_sql
    vn.run_sql_is_set = True
    vn.dialect = DIALECTS.get(engine.dialect.name, engine.dialect.name)
    return vn, engine


def schema_ddl(engine: Engine, policy: SqlPolicy, schema: str | None = None) -> list[str]:
    """Build CREATE TABLE statements for training, omitting blocked tables/columns.

    The LLM never learns that restricted tables or columns exist.
    """
    insp = inspect(engine)
    ddl: list[str] = []
    for table in insp.get_table_names(schema=schema):
        if policy.is_table_blocked(table):
            continue
        cols = []
        for col in insp.get_columns(table, schema=schema):
            if policy.is_column_blocked(col["name"], table):
                continue
            col_type = col["type"]
            if getattr(col_type, "collation", None):  # drop COLLATE noise from the prompt
                col_type = col_type.copy()
                col_type.collation = None
            line = f"  {col['name']} {col_type}"
            if col.get("comment"):
                line += f" -- {col['comment']}"
            cols.append(line)
        pk = insp.get_pk_constraint(table, schema=schema).get("constrained_columns") or []
        pk = [c for c in pk if not policy.is_column_blocked(c, table)]
        if pk:
            cols.append(f"  PRIMARY KEY ({', '.join(pk)})")
        for fk in insp.get_foreign_keys(table, schema=schema):
            ref = fk.get("referred_table")
            if not ref or policy.is_table_blocked(ref):
                continue
            cols.append(
                f"  FOREIGN KEY ({', '.join(fk['constrained_columns'])}) "
                f"REFERENCES {ref}({', '.join(fk['referred_columns'])})"
            )
        qualified = f"{schema}.{table}" if schema else table
        ddl.append(f"CREATE TABLE {qualified} (\n" + ",\n".join(cols) + "\n);")
    return ddl


def train_vanna(
    vn: MyVanna,
    engine: Engine,
    policy: SqlPolicy,
    schema: str | None = None,
    training_file: str | Path | None = None,
) -> dict:
    """Train Vanna on (filtered) schema DDL + optional docs and question/SQL examples."""
    counts = {"ddl": 0, "documentation": 0, "examples": 0}
    for stmt in schema_ddl(engine, policy, schema):
        vn.train(ddl=stmt)
        counts["ddl"] += 1

    training_file = Path(training_file or PROJECT_ROOT / "training_data_demo.yml")
    if training_file.exists():
        data = yaml.safe_load(training_file.read_text(encoding="utf-8")) or {}
        for doc in data.get("documentation") or []:
            vn.train(documentation=doc)
            counts["documentation"] += 1
        for ex in data.get("examples") or []:
            vn.train(question=ex["question"], sql=ex["sql"])
            counts["examples"] += 1
    return counts
