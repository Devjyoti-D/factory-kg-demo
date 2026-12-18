"""Natural language -> Cypher with Claude (Anthropic Python SDK).

The model returns a structured object (intent, cypher, params, explanation)
validated against a Pydantic schema, so there is no free-text parsing. The
model's own "intent" label is NOT trusted: kg.cypher_guard re-classifies the
Cypher, and anything that writes waits for a person to approve it.

Credentials: run `ant auth login`, or set ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import os
from pathlib import Path

import anthropic

from ..config import settings
from .schema import EXAMPLES, RULES, SCHEMA
from .types import LLMTranslation, Translation


def _system_prompt() -> str:
    shots = "\n\n".join(
        f"Question: {q}\nintent: {i}\ncypher: {c}\nparams: {p}" for q, c, p, i in EXAMPLES)
    return f"{SCHEMA}\n{RULES}\nExamples:\n\n{shots}"


SYSTEM = _system_prompt()


def credentials_available() -> bool:
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    # `ant auth login` stores a profile the SDK picks up automatically
    return (Path.home() / ".config" / "anthropic").exists()


class LLMTranslator:
    def __init__(self, model: str | None = None):
        self.client = anthropic.Anthropic()
        self.model = model or settings.llm_model

    def translate(self, question: str) -> Translation:
        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=4000,
            system=SYSTEM,
            messages=[{"role": "user", "content": question}],
            output_format=LLMTranslation,
            output_config={"effort": "low"},       # short, well-specified task
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                   # retry on another model if this one declines
        )
        if response.stop_reason == "refusal":
            return Translation(cypher="", intent="unsupported", translator="llm",
                               explanation="The model declined this request.")
        out = response.parsed_output
        return Translation(
            cypher=out.cypher.strip(),
            params={p.name: p.value for p in out.params},
            explanation=out.explanation,
            intent=out.intent,
            translator=f"llm:{response.model}",
        )
