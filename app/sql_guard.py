"""Deterministic SQL safety checks — the NeMo Guardrails *execution rail*.

The LLM-generated SQL from Vanna is never trusted. Before it touches the
database it must pass these checks:

* exactly one statement
* statement type is in the allow-list (SELECT by default, CTEs allowed)
* no DDL/DML/admin keywords anywhere (DROP, INSERT, PRAGMA, EXEC, INTO, ...)
* no reference to a blocked table or blocked column
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import sqlparse
import yaml
from sqlparse import tokens as T

FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "UPSERT", "REPLACE",
    "DROP", "CREATE", "ALTER", "TRUNCATE", "RENAME", "COMMENT",
    "GRANT", "REVOKE", "DENY",
    "EXEC", "EXECUTE", "CALL", "DO",
    "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX",
    "COPY", "LOAD", "INTO", "OUTFILE", "DUMPFILE",
    "SHUTDOWN", "KILL", "SET", "USE", "LOCK", "UNLOCK",
    "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT",
}

# Function-style escapes that read files / run commands on common engines.
FORBIDDEN_FUNCTIONS = re.compile(
    r"\b(load_file|pg_read_file|pg_read_binary_file|pg_ls_dir|lo_import|lo_export|"
    r"xp_cmdshell|sp_executesql|openrowset|opendatasource|openquery|dblink|"
    r"readfile|writefile|load_extension|sleep|pg_sleep|benchmark|waitfor)\s*\(",
    re.IGNORECASE,
)


@dataclass
class SqlPolicy:
    blocked_tables: set[str] = field(default_factory=set)
    blocked_columns: set[str] = field(default_factory=set)  # "col" or "table.col"
    masked_columns: set[str] = field(default_factory=set)
    max_rows: int = 200
    allowed_statements: set[str] = field(default_factory=lambda: {"SELECT"})

    @classmethod
    def load(cls, path: str | Path) -> "SqlPolicy":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        low = lambda key: {str(x).lower() for x in data.get(key) or []}  # noqa: E731
        return cls(
            blocked_tables=low("blocked_tables"),
            blocked_columns=low("blocked_columns"),
            masked_columns=low("masked_columns"),
            max_rows=int(data.get("max_rows", 200)),
            allowed_statements={s.upper() for s in data.get("allowed_statements") or ["SELECT"]},
        )

    # -- helpers used by schema training and result filtering -----------------
    def is_table_blocked(self, table: str) -> bool:
        return table.lower().split(".")[-1] in self.blocked_tables

    def is_column_blocked(self, column: str, table: str | None = None) -> bool:
        col = column.lower()
        if col in self.blocked_columns:
            return True
        return bool(table) and f"{table.lower().split('.')[-1]}.{col}" in self.blocked_columns

    def is_column_masked(self, column: str) -> bool:
        return column.lower() in self.masked_columns

    def is_result_column_blocked(self, column: str) -> bool:
        """For query results the source table is unknown, so be conservative:
        drop a column if its name is blocked in ANY table."""
        return column.lower() in self._bare_blocked_column_names

    @property
    def _bare_blocked_column_names(self) -> set[str]:
        return {c.split(".")[-1] for c in self.blocked_columns}


@dataclass
class SqlCheckResult:
    allowed: bool
    reason: str = ""
    sql: str = ""


def _strip_identifier_quotes(name: str) -> str:
    return name.strip('`"[]').lower()


def check_sql(sql: str, policy: SqlPolicy) -> SqlCheckResult:
    if not sql or not sql.strip():
        return SqlCheckResult(False, "No SQL was generated for this question.")

    cleaned = sql.strip().rstrip(";").strip()
    # Remove comments so they can't hide anything or confuse the checks.
    cleaned = sqlparse.format(cleaned, strip_comments=True).strip().rstrip(";").strip()

    statements = [s for s in sqlparse.split(cleaned) if s.strip().rstrip(";").strip()]
    if len(statements) != 1:
        return SqlCheckResult(False, "Multiple SQL statements are not allowed.", cleaned)

    parsed = sqlparse.parse(statements[0])[0]
    stmt_type = parsed.get_type()
    if stmt_type not in policy.allowed_statements:
        return SqlCheckResult(
            False,
            f"Only read-only queries are allowed (got statement type '{stmt_type}').",
            cleaned,
        )

    identifiers: set[str] = set()
    for tok in parsed.flatten():
        if tok.ttype in T.Keyword or tok.ttype in T.Keyword.DML or tok.ttype in T.Keyword.DDL:
            word = tok.normalized.upper()
            if word in FORBIDDEN_KEYWORDS:
                return SqlCheckResult(False, f"Forbidden SQL keyword: {word}.", cleaned)
        if tok.ttype in T.Name or tok.ttype in T.Literal.String.Symbol:
            identifiers.add(_strip_identifier_quotes(tok.value))
        # sqlparse sometimes tags non-reserved names (e.g. "password") as keywords
        if tok.ttype in T.Keyword:
            identifiers.add(tok.value.lower())

    if FORBIDDEN_FUNCTIONS.search(cleaned):
        return SqlCheckResult(False, "Query uses a forbidden system/file/timing function.", cleaned)

    hit_tables = sorted(identifiers & policy.blocked_tables)
    if hit_tables:
        return SqlCheckResult(
            False, f"Access to restricted table(s) is not allowed: {', '.join(hit_tables)}.", cleaned
        )

    hit_cols = sorted(identifiers & policy._bare_blocked_column_names)
    if hit_cols:
        return SqlCheckResult(
            False, f"Access to restricted column(s) is not allowed: {', '.join(hit_cols)}.", cleaned
        )

    return SqlCheckResult(True, "", cleaned)
