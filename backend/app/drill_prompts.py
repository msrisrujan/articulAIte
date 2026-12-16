"""The articulation trainer's prompt deck, loaded from ``config/drill_prompts.json``.

The prompts are original and generic (not tied to a role or a question bank). They are
app-chosen text: one may be read aloud by the natural voice and sent to the judges.
"""

from __future__ import annotations

import json
import random
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.settings import REPO_ROOT

DRILL_PROMPTS_PATH = REPO_ROOT / "config" / "drill_prompts.json"


class DrillPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z]+-\d{2}$")
    category: str
    text: str = Field(min_length=10, max_length=300)


class PromptDeck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    status: str
    notes: str = ""
    categories: dict[str, str]
    prompts: tuple[DrillPrompt, ...]

    @model_validator(mode="after")
    def _check(self) -> PromptDeck:
        ids = [p.id for p in self.prompts]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate prompt id")
        unknown = {p.category for p in self.prompts} - set(self.categories)
        if unknown:
            raise ValueError(f"unknown categories: {sorted(unknown)}")
        return self

    def get(self, prompt_id: str) -> DrillPrompt | None:
        return next((p for p in self.prompts if p.id == prompt_id), None)

    def pick(self, category: str | None = None, exclude: str | None = None) -> DrillPrompt:
        pool = [p for p in self.prompts if (category is None or p.category == category)]
        pool = [p for p in pool if p.id != exclude] or pool
        return random.choice(pool)


@lru_cache(maxsize=1)
def prompt_deck() -> PromptDeck:
    return PromptDeck.model_validate(json.loads(DRILL_PROMPTS_PATH.read_text(encoding="utf-8")))
