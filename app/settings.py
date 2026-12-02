"""Central configuration loaded from environment variables / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _path(value: str) -> str:
    p = Path(value)
    return str(p if p.is_absolute() else (PROJECT_ROOT / p).resolve())


def _sqlite_relative_to_root(url: str) -> str:
    """Resolve relative sqlite paths against the project root, not the CWD."""
    prefix = "sqlite:///"
    if url.startswith(prefix) and not url.startswith(prefix + "/"):
        rel = url[len(prefix):]
        if rel and rel != ":memory:" and not Path(rel).is_absolute():
            return prefix + (PROJECT_ROOT / rel).resolve().as_posix()
    return url


@dataclass(frozen=True)
class Settings:
    llm_provider: str  # "azure" | "openai"
    openai_api_key: str
    openai_model: str
    azure_endpoint: str
    azure_api_key: str
    azure_deployment: str
    azure_api_version: str
    database_url: str
    database_schema: str | None
    vanna_chroma_path: str
    vanna_summarize: bool
    guardrails_config_dir: str
    sql_policy_file: str
    training_data_file: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "openai").strip().lower(),
            openai_api_key=os.getenv("OPENAI_API_KEY", ""),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "").strip(),
            azure_api_key=os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
            azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "").strip(),
            azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21").strip(),
            database_url=_sqlite_relative_to_root(
                os.getenv("DATABASE_URL", "sqlite:///data/demo.db")
            ),
            database_schema=os.getenv("DATABASE_SCHEMA") or None,
            vanna_chroma_path=_path(os.getenv("VANNA_CHROMA_PATH", "./data/vanna_chroma")),
            vanna_summarize=os.getenv("VANNA_SUMMARIZE", "true").lower() in ("1", "true", "yes"),
            guardrails_config_dir=_path(os.getenv("GUARDRAILS_CONFIG_DIR", "./guardrails_config")),
            sql_policy_file=_path(
                os.getenv("SQL_POLICY_FILE", "./guardrails_config/sql_policy.yml")
            ),
            training_data_file=_path(os.getenv("TRAINING_DATA_FILE", "./training_data_demo.yml")),
        )

    @property
    def chat_model(self) -> str:
        """Model name sent to the API (the deployment name on Azure)."""
        return self.azure_deployment if self.llm_provider == "azure" else self.openai_model

    def require_llm(self) -> None:
        if self.llm_provider == "azure":
            missing = [
                name
                for name, value in (
                    ("AZURE_OPENAI_ENDPOINT", self.azure_endpoint),
                    ("AZURE_OPENAI_API_KEY", self.azure_api_key),
                    ("AZURE_OPENAI_DEPLOYMENT_NAME", self.azure_deployment),
                )
                if not value or value.startswith("<")
            ]
            if missing:
                raise RuntimeError(f"Missing Azure OpenAI settings in .env: {', '.join(missing)}")
        elif self.llm_provider == "openai":
            if not self.openai_api_key or self.openai_api_key.startswith("sk-..."):
                raise RuntimeError("OPENAI_API_KEY is not set. Add it to .env")
        else:
            raise RuntimeError(f"Unknown LLM_PROVIDER '{self.llm_provider}' (use 'azure' or 'openai')")
