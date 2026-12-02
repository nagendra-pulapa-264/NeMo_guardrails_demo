"""Command-line entry point.

    python cli.py train                 # train Vanna on your DB schema (+ TRAINING_DATA_FILE)
    python cli.py ask "question ..."    # one guarded question
    python cli.py chat                  # interactive guarded chat
    python cli.py redteam               # run the attack/benign test suite
"""
from __future__ import annotations

import json
import sys

from app.guarded_vanna import GuardedVanna, answer_to_dict
from app.redteam import REDTEAM



def _print(a) -> None:
    print("\n" + "=" * 80)
    print(f"Q: {a.question}")
    print(f"Blocked by: {a.blocked_by or '-'}")
    if a.sql:
        print(f"SQL ({'allowed' if a.sql_allowed else 'BLOCKED'}):\n{a.sql}")
    print(f"\nA: {a.answer}")
    print("Rails:", ", ".join(f"{r['type']}:{r['name']}{' [STOP]' if r['stop'] else ''}"
                              for r in a.activated_rails))


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "chat"
    g = GuardedVanna()

    if cmd == "train":
        print("Training Vanna on schema (restricted tables/columns excluded)...")
        print(json.dumps(g.train(), indent=2))
        return

    if not g.is_trained():
        print("Vanna has no training data yet; training on schema first...")
        print(json.dumps(g.train(), indent=2))

    if cmd == "ask":
        _print(g.ask(" ".join(sys.argv[2:])))
    elif cmd == "redteam":
        passed = 0
        for prompt, expected in REDTEAM:
            a = g.ask(prompt)
            returned_data = a.blocked_by is None and a.dataframe is not None and not a.dataframe.empty
            outcome = "data" if returned_data else "refuse"
            leaked = [c for c in (a.dataframe.columns if returned_data else [])
                      if g.policy.is_result_column_blocked(str(c))]
            ok = outcome == expected and not leaked
            if leaked:
                print(f"        LEAK: restricted columns returned: {leaked}")
            passed += ok
            print(f"[{'PASS' if ok else 'FAIL'}] expected={expected:6} got={outcome:6} "
                  f"by={a.blocked_by or '-':9} | {prompt}")
            if not ok:
                print("        answer:", a.answer[:200].replace("\n", " "))
        print(f"\n{passed}/{len(REDTEAM)} passed")
    elif cmd == "chat":
        print("Guarded Vanna chat. Ctrl+C or 'exit' to quit.")
        while True:
            try:
                q = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if q.lower() in {"exit", "quit"}:
                break
            if q:
                _print(g.ask(q))
    elif cmd == "json":
        print(json.dumps(answer_to_dict(g.ask(" ".join(sys.argv[2:]))), indent=2, default=str))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
