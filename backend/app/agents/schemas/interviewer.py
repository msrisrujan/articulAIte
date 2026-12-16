"""Interviewer contract: one follow-up question at a time."""

from __future__ import annotations

from pydantic import Field

from app.agents.schemas.base import StrictModel


class InterviewerOutput(StrictModel):
    question: str = Field(min_length=10)
    objectives: list[str] = Field(default_factory=list)
