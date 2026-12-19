"""Settings, read from environment variables (or a local .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 13)      # last day of the simulated data; "today" in every query


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


@dataclass(frozen=True)
class Settings:
    neo4j_uri: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    neo4j_user: str = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password: str = os.getenv("NEO4J_PASSWORD", "demo-password-123")
    neo4j_database: str = os.getenv("NEO4J_DATABASE", "neo4j")
    # "auto" uses Claude when credentials exist and falls back to the offline rules.
    assistant_mode: str = os.getenv("ASSISTANT_MODE", "auto")  # auto | llm | rules
    llm_model: str = os.getenv("LLM_MODEL", "claude-opus-5-5")
    query_timeout_s: float = float(os.getenv("QUERY_TIMEOUT_S", "5"))
    max_rows: int = int(os.getenv("MAX_ROWS", "200"))


settings = Settings()
