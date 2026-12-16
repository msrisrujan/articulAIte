"""Coach contract. The coach explains verified judgments; it cannot change scores."""

from __future__ import annotations

from pydantic import Field

from app.agents.schemas.base import StrictModel


class CoachStrength(StrictModel):
    criterion_id: str
    text: str


class CoachPriority(StrictModel):
    criterion_id: str
    issue: str
    why_it_matters: str
    next_step: str


class CoachDrill(StrictModel):
    title: str
    instructions: str
    minutes: int = Field(ge=1, le=30)


class CoachOutput(StrictModel):
    headline: str
    strengths: list[CoachStrength] = Field(default_factory=list)
    priorities: list[CoachPriority] = Field(default_factory=list)
    drill: CoachDrill
    stronger_answer_outline: list[str] = Field(default_factory=list)
