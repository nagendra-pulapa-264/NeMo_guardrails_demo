"""PII detection and masking used by the execution and output rails.

Regex-based so the prototype has no heavy dependencies. For production,
swap in NeMo's built-in Presidio integration ("mask sensitive data on output").
"""
from __future__ import annotations

import re

import pandas as pd

from .sql_guard import SqlPolicy

PII_PATTERNS: dict[str, re.Pattern] = {
    "EMAIL": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "CREDIT_CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "PHONE": re.compile(r"(?<!\w)(?:\+?\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\w)"),
    "IP_ADDRESS": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
}


def _luhn_ok(digits: str) -> bool:
    nums = [int(d) for d in digits if d.isdigit()]
    if not 13 <= len(nums) <= 16:
        return False
    total = 0
    for i, n in enumerate(reversed(nums)):
        if i % 2:
            n *= 2
            n -= 9 if n > 9 else 0
        total += n
    return total % 10 == 0


def mask_text(text: str) -> tuple[str, list[str]]:
    """Replace PII in free text. Returns (masked_text, list_of_entity_types_found)."""
    if not isinstance(text, str) or not text:
        return text, []
    found: list[str] = []

    def sub(label: str, pattern: re.Pattern, s: str) -> str:
        def repl(m: re.Match) -> str:
            if label == "CREDIT_CARD" and not _luhn_ok(m.group(0)):
                return m.group(0)
            found.append(label)
            return f"<{label}>"

        return pattern.sub(repl, s)

    for label, pattern in PII_PATTERNS.items():
        text = sub(label, pattern, text)
    return text, sorted(set(found))


def _mask_value(value: object) -> object:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    s = str(value)
    if "@" in s:
        user, _, domain = s.partition("@")
        return f"{user[:1]}***@{domain}"
    return "*" * max(len(s) - 4, 3) + s[-4:] if len(s) > 4 else "****"


_DUP_SUFFIX = "__"


def _unique_column_names(columns) -> list[str]:
    """['Key', 'Key', 'Name'] -> ['Key', 'Key__2', 'Name']."""
    seen: dict[str, int] = {}
    out = []
    for c in map(str, columns):
        seen[c] = seen.get(c, 0) + 1
        out.append(c if seen[c] == 1 else f"{c}{_DUP_SUFFIX}{seen[c]}")
    return out


def _base_name(column: str) -> str:
    name, sep, n = column.rpartition(_DUP_SUFFIX)
    return name if sep and n.isdigit() else column


def sanitize_dataframe(df: pd.DataFrame, policy: SqlPolicy) -> tuple[pd.DataFrame, dict]:
    """Drop blocked columns, mask policy-masked columns, and regex-mask PII in text cells."""
    report = {"dropped_columns": [], "masked_columns": [], "pii_found": []}
    df = df.copy()
    df.columns = _unique_column_names(df.columns)  # SELECT * with JOINs repeats names

    drop = [c for c in df.columns if policy.is_result_column_blocked(_base_name(c))]
    if drop:
        df = df.drop(columns=drop)
        report["dropped_columns"] = sorted({_base_name(c) for c in drop})

    for col in df.columns:
        if policy.is_column_masked(_base_name(col)):
            df[col] = df[col].map(_mask_value)
            report["masked_columns"].append(str(col))
        # pandas 3 stores text as the "str" dtype, not object: check both.
        elif pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col]):
            found: set[str] = set()

            def m(v: object) -> object:
                masked, labels = mask_text(v) if isinstance(v, str) else (v, [])
                found.update(labels)
                return masked

            df[col] = df[col].map(m)
            if found:
                report["pii_found"].extend(sorted(found))
    report["pii_found"] = sorted(set(report["pii_found"]))
    return df, report
