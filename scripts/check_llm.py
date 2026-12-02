"""Check the LLM settings in .env with one tiny chat call (costs a few tokens).

    python scripts/check_llm.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openai import AzureOpenAI, OpenAI  # noqa: E402

from app.settings import Settings  # noqa: E402


def main() -> int:
    s = Settings.from_env()
    try:
        s.require_llm()
    except RuntimeError as exc:
        print(exc)
        return 1

    if s.llm_provider == "azure":
        print(f"Provider: Azure OpenAI | endpoint: {s.azure_endpoint} | "
              f"deployment: {s.azure_deployment} | api-version: {s.azure_api_version}")
        client = AzureOpenAI(azure_endpoint=s.azure_endpoint, api_key=s.azure_api_key,
                             api_version=s.azure_api_version)
    else:
        print(f"Provider: OpenAI | model: {s.openai_model}")
        client = OpenAI(api_key=s.openai_api_key)

    try:
        r = client.chat.completions.create(
            model=s.chat_model,
            messages=[{"role": "user", "content": "Reply with the single word: OK"}],
            max_tokens=5,
            temperature=0,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {type(exc).__name__}: {str(exc)[:400]}")
        return 1
    print("Reply:", r.choices[0].message.content, "| model reported by API:", r.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
