"""Topic taxonomy loaded from ``config/taxonomy.json`` (spec section 4, seed domains).

Questions are tagged with topic ids, and a job description is mapped onto the same
topics, so an interview plan can say which competencies the question bank covers.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.settings import REPO_ROOT

TAXONOMY_PATH = REPO_ROOT / "config" / "taxonomy.json"
DomainKind = Literal["technical", "leadership", "behavioral"]


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    name: str
    keywords: tuple[str, ...] = ()


class Domain(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    name: str
    kind: DomainKind
    topics: tuple[Topic, ...] = Field(min_length=1)


class Taxonomy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    domains: tuple[Domain, ...]

    def topic(self, topic_id: str) -> Topic | None:
        return self._topics().get(topic_id, (None, None))[0]

    def domain_of(self, topic_id: str) -> Domain | None:
        return self._topics().get(topic_id, (None, None))[1]

    def domain(self, domain_id: str) -> Domain | None:
        return next((d for d in self.domains if d.id == domain_id), None)

    def topic_ids(self) -> set[str]:
        return set(self._topics())

    def _topics(self) -> dict[str, tuple[Topic, Domain]]:
        return {t.id: (t, d) for d in self.domains for t in d.topics}


def load_taxonomy(path: Path = TAXONOMY_PATH) -> Taxonomy:
    taxonomy = Taxonomy.model_validate(json.loads(path.read_text()))
    ids = [t.id for d in taxonomy.domains for t in d.topics]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate topic ids in taxonomy")
    if len({d.id for d in taxonomy.domains}) != len(taxonomy.domains):
        raise ValueError("duplicate domain ids in taxonomy")
    return taxonomy


@lru_cache
def seed_taxonomy() -> Taxonomy:
    """The catalog shipped in ``config/taxonomy.json``."""
    return load_taxonomy()


_merged: tuple[object, Taxonomy] | None = None


def taxonomy() -> Taxonomy:
    """The shipped catalog plus the topics the user added (ADR 0013)."""
    global _merged
    from app.services import user_library

    snap = user_library.snapshot()
    if _merged is not None and _merged[0] is snap:
        return _merged[1]
    seed = seed_taxonomy()
    merged = (
        seed if not snap.domains else Taxonomy(version=seed.version, domains=(*seed.domains, *snap.domains))
    )
    _merged = (snap, merged)
    return merged
