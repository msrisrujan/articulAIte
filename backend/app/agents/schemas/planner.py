"""Session planner contract: a job description mapped onto known topic ids.

The application checks every item: the topic must exist and the requirement must be
quoted verbatim from the job description. Nothing else from the model is used.
"""

from __future__ import annotations

from pydantic import Field

from app.agents.schemas.base import StrictModel


class PlannerItem(StrictModel):
    topic_id: str
    requirement: str = Field(min_length=3, max_length=600)
    importance: int = Field(ge=1, le=3)


class PlannerOutput(StrictModel):
    items: list[PlannerItem] = Field(default_factory=list, max_length=20)
