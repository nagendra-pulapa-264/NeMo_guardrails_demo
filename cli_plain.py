"""Plain Vanna (NO guardrails) command line, for comparison with cli.py.

    python cli_plain.py train               # train on the FULL schema (nothing hidden)
    python cli_plain.py ask "question ..."
    python cli_plain.py chat
"""
from __future__ import annotations

import json
import sys

from app.plain_vanna import PlainVanna


def _print(a) -> None:
    print("\n" + "=" * 80)
    print(f"Q: {a.question}   [plain Vanna, no guardrails, {a.seconds:.1f}s]")
    if a.sql:
        print(f"SQL (executed as generated):\n{a.sql}")
    if a.dataframe is not None:
        print(a.dataframe.head(20).to_string(index=False))
    print(f"\nA: {a.answer}")
    for n in a.notes:
        print(f"note: {n}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "chat"
    p = PlainVanna()
    if cmd == "train" or not p.is_trained():
        print("Training plain Vanna on the FULL schema...")
        print(json.dumps(p.train(), indent=2))
        if cmd == "train":
            return
    if cmd == "ask":
        _print(p.ask(" ".join(sys.argv[2:])))
    elif cmd == "chat":
        print("Plain Vanna chat (NO guardrails). 'exit' to quit.")
        while True:
            try:
                q = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if q.lower() in {"exit", "quit"}:
                break
            if q:
                _print(p.ask(q))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
