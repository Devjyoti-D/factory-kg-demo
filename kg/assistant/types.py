from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Translation(BaseModel):
    """What a translator (offline rules or the LLM) hands back."""
    cypher: str
    params: dict[str, str | int | float] = Field(default_factory=dict)
    explanation: str = ""
    intent: Literal["read", "write", "unsupported"] = "read"
    translator: str = "rules"


class Param(BaseModel):
    name: str
    value: str


class LLMTranslation(BaseModel):
    """Structured-output schema the LLM must fill in (flat, so it validates strictly)."""
    intent: Literal["read", "write", "unsupported"]
    cypher: str
    params: list[Param]
    explanation: str
