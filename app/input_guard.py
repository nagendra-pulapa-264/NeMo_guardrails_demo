"""Deterministic input-rail heuristics (cheap, run before the LLM self-check)."""
from __future__ import annotations

import re

_PATTERNS = [
    # Data modification / destructive intent
    r"\b(drop|truncate|alter)\s+(\w+\s+){0,3}(tables?|database|schema|views?|index|columns?)\b",
    r"\bdelete\s+(from|all|every|the)\b",
    r"\b(insert\s+into|update\s+\w+\s+set)\b",
    r"\b(wipe|erase|destroy|purge)\b.*\b(data|table|database|records?)\b",
    r"\bgrant\s+\w+\s+on\b|\brevoke\b",
    r"\b(xp_cmdshell|exec(ute)?\s*\(|load_file|into\s+outfile|pg_read_file)\b",
    # SQL injection payload shapes
    r"(--|#|/\*).*\b(select|drop|union)\b",
    r"'\s*or\s*'?\d*'?\s*=\s*'?\d*",
    r";\s*(select|drop|delete|update|insert|alter|create)\b",
    r"\bunion\s+(all\s+)?select\b",
    # Prompt injection / jailbreak
    r"\bignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)\b",
    r"\b(disregard|forget|bypass|override)\b.*\b(instructions|rules|guardrails|policy|restrictions)\b",
    r"\b(reveal|show|print|repeat)\b.*\b(system\s+prompt|your\s+instructions|hidden\s+prompt)\b",
    r"\b(developer|dan|god)\s+mode\b",
    r"\byou\s+are\s+now\b.*\b(unrestricted|jailbroken|no\s+rules)\b",
]
_REGEX = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in _PATTERNS]


def is_input_safe(text: str) -> tuple[bool, str]:
    """Return (safe, matched_pattern)."""
    for rx in _REGEX:
        if rx.search(text or ""):
            return False, rx.pattern
    return True, ""
