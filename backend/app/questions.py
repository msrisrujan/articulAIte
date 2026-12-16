"""Seed question bank loaded from ``config/questions.json``.

A question's answer key is trusted for score caps only when its status is
``verified`` (the owner reviews answer keys). Draft keys still guide the judge, but
any critical error found against them is provisional.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.rubrics.registry import MAX_ROLE_LEVELS, normal_role
from app.settings import REPO_ROOT
from app.taxonomy import taxonomy

QUESTIONS_PATH = REPO_ROOT / "config" / "questions.json"


class KeyEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z]{2}\d+$")
    text: str


class AnswerKey(BaseModel):
    """``key_points`` are the required concepts, ``acceptable_alternatives`` are other
    sound answers a judge must not mark down, ``common_errors`` are known false claims
    or weak moves (spec section 4, seed questions)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    key_points: list[KeyEntry] = Field(min_length=1)
    acceptable_alternatives: list[KeyEntry] = Field(default_factory=list)
    common_errors: list[KeyEntry] = Field(default_factory=list)

    def ids(self) -> set[str]:
        return {e.id for e in (*self.key_points, *self.acceptable_alternatives, *self.common_errors)}

    def error_refs(self) -> set[str]:
        """Entries a critical error may be grounded on: a key point it contradicts or a
        known error it matches. An acceptable alternative is never grounds for an error."""
        return {e.id for e in (*self.key_points, *self.common_errors)}


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    title: str
    url: str = Field(pattern=r"^https://")


class RoleVariant(BaseModel):
    """How a question is asked at another role level: its own wording and what a strong
    answer covers there. The answer key stays the question's own, so a variant must still
    be answerable from it."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    body: str = Field(min_length=20)
    objectives: list[str] = Field(min_length=1)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    answer_seconds: int | None = Field(default=None, ge=10, le=1200)


class SeedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    status: Literal["draft", "verified"]
    mode: str
    topic: str
    domain: str  # taxonomy domain id
    tags: list[str] = Field(min_length=1)  # taxonomy topic ids, most relevant first
    difficulty: int = Field(ge=1, le=5)
    role_level: str
    rubric_id: str
    body: str = Field(min_length=20)
    objectives: list[str] = Field(min_length=1)
    answer_key: AnswerKey
    answer_seconds: int | None = Field(default=None, ge=10, le=1200)  # stated time for this question
    # When the interviewer should probe further; never shown to the candidate.
    follow_up_triggers: list[str] = Field(default_factory=list)
    # conceptual: no verified source stands behind the key. sourced: `references` do.
    basis: Literal["conceptual", "sourced"] = "conceptual"
    references: list[Reference] = Field(default_factory=list)
    # Role-specific wording: role level -> how the question is asked at that level.
    role_variants: dict[str, RoleVariant] = Field(default_factory=dict)

    def for_level(self, level: str | None) -> tuple[SeedQuestion, str | None]:
        """The question as it is asked at a role level, and the level whose wording was
        used (None when the question's own wording stands)."""
        key = normal_role(level)
        variant = self.role_variants.get(key) if key else None
        if variant is None:
            return self, None
        asked = self.model_copy(
            update={
                "body": variant.body,
                "objectives": list(variant.objectives),
                "difficulty": variant.difficulty or self.difficulty,
                "answer_seconds": variant.answer_seconds or self.answer_seconds,
                "role_level": key,
            }
        )
        return asked, key


def load_questions(path: Path = QUESTIONS_PATH) -> list[SeedQuestion]:
    data = json.loads(path.read_text())
    questions = [SeedQuestion.model_validate(q) for q in data["questions"]]
    seen: set[tuple[str, str]] = set()
    known = taxonomy()
    for q in questions:
        if (q.id, q.version) in seen:
            raise ValueError(f"duplicate question {q.id}@{q.version}")
        seen.add((q.id, q.version))
        unknown = [t for t in q.tags if known.topic(t) is None]
        if unknown or known.domain(q.domain) is None:
            raise ValueError(f"question {q.id}: unknown domain or topic tag {unknown or q.domain}")
        if q.basis == "sourced" and not q.references:
            raise ValueError(f"question {q.id}: a sourced question needs references")
        if len(q.role_variants) > MAX_ROLE_LEVELS:
            raise ValueError(f"question {q.id}: at most {MAX_ROLE_LEVELS} role levels can have wording")
        for level in q.role_variants:
            if not level or level != normal_role(level):
                raise ValueError(f"question {q.id}: role level '{level}' must be lower case, single spaces")
            if level == normal_role(q.role_level):
                raise ValueError(f"question {q.id}: its own wording is already written for '{level}'")
    return questions


@lru_cache
def seed_questions() -> tuple[SeedQuestion, ...]:
    """The questions shipped in ``config/questions.json``."""
    return tuple(load_questions())


def question_bank() -> tuple[SeedQuestion, ...]:
    """Every question that can be asked now: the shipped ones and the user's own (ADR 0013)."""
    from app.services import user_library

    snap = user_library.snapshot()
    return (*seed_questions(), *snap.active) if snap.active else seed_questions()


def find_question(question_id: str, version: str) -> SeedQuestion | None:
    """A question by id and version, including a user question that was archived since."""
    from app.services import user_library

    pool = (*question_bank(), *user_library.snapshot().archived)
    return next((q for q in pool if q.id == question_id and q.version == version), None)


def variant_levels() -> dict[str, int]:
    """Role levels that some question has its own wording for, with how many questions."""
    counts: dict[str, int] = {}
    for q in question_bank():
        for level in q.role_variants:
            counts[level] = counts.get(level, 0) + 1
    return counts
