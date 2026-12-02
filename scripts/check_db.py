"""Check the database in .env: connectivity, read-only enforcement, and schema overview.
No OpenAI key needed. Usage:

    python scripts/check_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect, text  # noqa: E402

from app.settings import Settings  # noqa: E402
from app.sql_guard import SqlPolicy  # noqa: E402
from app.vanna_engine import make_engine  # noqa: E402


def main() -> int:
    s = Settings.from_env()
    policy = SqlPolicy.load(s.sql_policy_file)
    safe_url = s.database_url.split("@")[-1]
    print(f"Connecting to {safe_url} (schema: {s.database_schema or 'default'}) ...")
    engine = make_engine(s)
    try:
        with engine.connect() as conn:
            version_sql = {"postgresql": "SELECT version()", "mssql": "SELECT @@VERSION"}
            q = version_sql.get(engine.dialect.name)
            print("Connected:", (conn.execute(text(q)).scalar() or "").splitlines()[0]
                  if q else engine.dialect.name)
            if engine.dialect.name == "postgresql":
                ro = conn.execute(text("SHOW default_transaction_read_only")).scalar()
                print("Session read-only:", ro)
    except Exception as exc:  # noqa: BLE001
        print(f"\nFAILED to connect: {type(exc).__name__}: {str(exc).strip()[:300]}")
        print("Check VPN/network access to the host, the port, and the credentials.")
        return 1

    insp = inspect(engine)
    tables = insp.get_table_names(schema=s.database_schema)
    print(f"\n{len(tables)} tables in schema '{s.database_schema}':")
    for t in tables:
        cols = insp.get_columns(t, schema=s.database_schema)
        flag = " [BLOCKED]" if policy.is_table_blocked(t) else ""
        names = ", ".join(
            c["name"] + ("(blocked)" if policy.is_column_blocked(c["name"], t) else "")
            for c in cols
        )
        print(f"- {t}{flag}: {names}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
