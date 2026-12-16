"""Tiny contract used by the health smoke test and the SDK spike."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.agents.schemas.base import StrictModel

SMOKE_PROMPT_VERSION = "smoke-1"

SMOKE_SYSTEM_PROMPT = (
    "You are a test responder for a local application. You have no tools. "
    "Answer only through the structured output format you were given."
)


class SmokeAnswer(StrictModel):
    answer: str = Field(min_length=1, max_length=200)
    status: Literal["ok", "cannot_comply"]
