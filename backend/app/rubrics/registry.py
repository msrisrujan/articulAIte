"""Rubric definitions and publish-time validation (spec section 7).

``config/rubrics.json`` is the seed. A rubric version is validated at load; drafts may
be incomplete, but a version can only be *published* when it passes every rule.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JudgeRole = Literal["articulation", "domain", "presentation", "acoustic"]
ANCHOR_LEVELS = ("0", "2", "4", "6", "8", "10")
# Evidence the application can check for a criterion judgment (app/domain/evidence).
VERIFIABLE_EVIDENCE = frozenset({"transcript", "metric"})
MAX_ROLE_LEVELS = 10


def normal_role(value: str | None) -> str:
    """One spelling for a role level, so "Director " and "director" are the same."""
    return " ".join((value or "").lower().split())[:50]


def version_key(semver: str) -> tuple[int, int, int]:
    major, minor, patch = (int(n) for n in semver.split("."))
    return major, minor, patch


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str
    description: str
    weight: float = Field(gt=0, le=100)
    judge: JudgeRole
    required: bool = False
    voice_only: bool = False  # e.g. delivery: not assessed for text-only answers
    critical_error_capable: bool = False
    # Only when the rubric allows it may a judge mark this criterion inapplicable and
    # have it leave the coverage denominator (spec 7.2: never at judge discretion).
    may_be_inapplicable: bool = False
    evidence: list[Literal["transcript", "metric", "source", "question_objective"]]
    anchors: dict[str, str]


class RubricDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    status: Literal["draft", "published"]
    modes: list[str] = Field(min_length=1)
    scope: Literal["turn", "session"] = "turn"
    critical_error_cap: float | None = Field(default=None, ge=0, le=100)
    publish_min_coverage: float = Field(default=0.8, ge=0, le=1)
    criteria: list[Criterion] = Field(min_length=1)
    notes: str = ""
    # Role-specific weights: role level -> criterion id -> weight. Criteria not named keep
    # their own weight, and the result must still add up to 100 (see ``effective_rubric``).
    role_weights: dict[str, dict[str, float]] = Field(default_factory=dict)


class RubricValidationError(ValueError):
    def __init__(self, rubric_id: str, problems: list[str]) -> None:
        super().__init__(f"{rubric_id}: " + "; ".join(problems))
        self.problems = problems


def publish_problems(r: RubricDefinition) -> list[str]:
    """Every rule a version must pass before it can be published."""
    problems: list[str] = []
    ids = [c.id for c in r.criteria]
    if len(ids) != len(set(ids)):
        problems.append("criterion ids must be unique")
    total = sum(c.weight for c in r.criteria)
    if abs(total - 100) > 1e-9:
        problems.append(f"weights must sum to 100 (got {total:g})")
    for c in r.criteria:
        missing = [lvl for lvl in ANCHOR_LEVELS if not c.anchors.get(lvl)]
        if missing:
            problems.append(f"{c.id}: missing anchors {','.join(missing)}")
        extra = set(c.anchors) - set(ANCHOR_LEVELS)
        if extra:
            problems.append(f"{c.id}: unknown anchor levels {sorted(extra)}")
        if not c.evidence:
            problems.append(f"{c.id}: needs at least one evidence kind")
    if r.critical_error_cap is not None and not any(c.critical_error_capable for c in r.criteria):
        problems.append("critical_error_cap set but no criterion can raise a critical error")
    if not any(c.required for c in r.criteria):
        problems.append("at least one criterion must be required for an overall score")
    if all(c.voice_only for c in r.criteria):
        problems.append("at least one criterion must apply to typed answers (not voice-only)")
    for c in r.criteria:
        kinds = set(c.evidence)
        if kinds and not kinds & VERIFIABLE_EVIDENCE:
            problems.append(
                f"{c.id}: needs transcript or measurement evidence, the two kinds the app can check"
            )
        if c.judge == "domain" and kinds and "transcript" not in kinds:
            problems.append(f"{c.id}: the domain judge reads the transcript, so it needs transcript evidence")
        if c.judge == "acoustic" and kinds and "metric" not in kinds:
            problems.append(f"{c.id}: a delivery criterion needs measurement evidence")
        if c.critical_error_capable and c.judge != "domain":
            problems.append(f"{c.id}: only a criterion judged by the domain judge can raise a critical error")
    problems += role_weight_problems(r)
    return problems


def role_weight_problems(r: RubricDefinition) -> list[str]:
    problems: list[str] = []
    known = {c.id: c.weight for c in r.criteria}
    if len(r.role_weights) > MAX_ROLE_LEVELS:
        problems.append(f"at most {MAX_ROLE_LEVELS} role levels can have their own weights")
    for level, weights in r.role_weights.items():
        if not level or level != normal_role(level):
            problems.append(f"role level '{level}' must be lower case with single spaces")
            continue
        unknown = sorted(set(weights) - set(known))
        if unknown:
            problems.append(f"role level '{level}': unknown criteria {', '.join(unknown)}")
            continue
        bad = sorted(cid for cid, w in weights.items() if not 0 < w <= 100)
        if bad:
            problems.append(
                f"role level '{level}': weights must be above 0 and at most 100 ({', '.join(bad)})"
            )
            continue
        total = sum({**known, **weights}.values())
        if abs(total - 100) > 1e-9:
            problems.append(f"role level '{level}': weights must sum to 100 (got {total:g})")
    return problems


def effective_rubric(r: RubricDefinition, role_level: str | None) -> tuple[RubricDefinition, str | None]:
    """The rubric as it applies to one role level: the same criteria, with that level's
    weights where the rubric defines them. Returns the level whose weights were applied,
    or None when the rubric's own weights stand."""
    level = normal_role(role_level)
    weights = r.role_weights.get(level) if level else None
    if not weights:
        return r, None
    criteria = [c.model_copy(update={"weight": weights[c.id]}) if c.id in weights else c for c in r.criteria]
    return r.model_copy(update={"criteria": criteria}), level


def definition_hash(r: RubricDefinition) -> str:
    data = r.model_dump(mode="json")
    if not data.get("role_weights"):
        # Added in milestone 3. Left out when empty so versions stored before it keep their hash.
        data.pop("role_weights", None)
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def load_rubrics(path: Path) -> list[RubricDefinition]:
    data = json.loads(path.read_text())
    rubrics = [RubricDefinition.model_validate(item) for item in data["rubrics"]]
    for r in rubrics:
        if r.status == "published":
            problems = publish_problems(r)
            if problems:
                raise RubricValidationError(r.id, problems)
    return rubrics
