"""Rubric studio API: versions, drafts and publishing (spec 7, 12, 15 Phase 3).

A draft is edited as a whole and saved with the hash it was loaded with, so two open
tabs cannot silently overwrite each other. Publishing needs an explicit confirmation
and the same hash, and is refused while any publish rule fails.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.rubrics.registry import MAX_ROLE_LEVELS, JudgeRole, RubricDefinition
from app.services import rubrics as studio
from app.services.context import AppContext
from app.services.rubrics import StudioError

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
RubricId = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{1,63}$")]
Semver = Annotated[str, Path(pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")]
MAX_CRITERIA = 20


class VersionSummary(BaseModel):
    version: str
    status: str  # draft | published
    origin: str  # seed: from config/rubrics.json. studio: made in the rubric studio.
    parent_version: str | None
    hash: str
    published_at: str | None
    updated_at: str | None
    runs: int  # finished evaluations scored with this version
    active: bool  # new answers are scored with this version
    editable: bool
    problem_count: int


class RubricSummary(BaseModel):
    id: str
    name: str
    modes: list[str]
    active_version: str
    active_status: str
    draft_version: str | None
    versions: list[VersionSummary]


class RubricVersionView(VersionSummary):
    rubric_id: str
    definition: RubricDefinition
    problems: list[str]  # what stops this version from being published; empty when nothing does
    changes: list[str]  # what differs from the version it was cloned from


class CriterionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=1000)
    weight: float = Field(gt=0, le=100)
    judge: JudgeRole
    required: bool = False
    voice_only: bool = False
    critical_error_capable: bool = False
    may_be_inapplicable: bool = False
    evidence: list[Literal["transcript", "metric", "source", "question_objective"]] = Field(max_length=4)
    anchors: dict[str, str] = Field(max_length=12)


class DraftUpdate(BaseModel):
    """The editable parts of a draft. Its id, version, practice modes and scope are fixed
    by the version it was cloned from."""

    model_config = ConfigDict(extra="forbid")
    base_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: str = Field(min_length=1, max_length=200)
    critical_error_cap: float | None = Field(default=None, ge=0, le=100)
    criteria: list[CriterionIn] = Field(min_length=1, max_length=MAX_CRITERIA)
    notes: str = Field(default="", max_length=2000)
    role_weights: dict[str, dict[str, float]] = Field(default_factory=dict, max_length=MAX_ROLE_LEVELS)


class CloneRequest(BaseModel):
    from_version: str = Field(pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


class PublishRequest(BaseModel):
    version: str = Field(pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
    base_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: bool = False


class DraftDeleted(BaseModel):
    deleted: bool


def _api(exc: StudioError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, details=exc.details)


def _view(ctx: AppContext, db: Session, rubric_id: str, semver: str) -> RubricVersionView:
    try:
        data = studio.version_view(db, ctx.seed_rubrics, ctx.rubrics, rubric_id, semver)
    except StudioError as exc:
        raise _api(exc) from exc
    return RubricVersionView.model_validate(data)


@router.get("/rubrics")
async def list_rubrics(ctx: ContextDep) -> list[RubricSummary]:
    with ctx.factory() as db:
        rows = studio.list_rubrics(db, ctx.seed_rubrics, ctx.rubrics)
    return [RubricSummary.model_validate(r) for r in rows]


@router.get("/rubrics/{rubric_id}/versions/{semver}")
async def get_rubric_version(rubric_id: RubricId, semver: Semver, ctx: ContextDep) -> RubricVersionView:
    with ctx.factory() as db:
        return _view(ctx, db, rubric_id, semver)


@router.post("/rubrics/{rubric_id}/drafts", status_code=201)
async def create_draft(rubric_id: RubricId, body: CloneRequest, ctx: ContextDep) -> RubricVersionView:
    """Start a draft as a copy of any version. The copy can be edited; the original cannot."""
    with ctx.factory() as db, db.begin():
        try:
            row = studio.create_draft(db, ctx.seed_rubrics, rubric_id, body.from_version)
        except StudioError as exc:
            raise _api(exc) from exc
        return _view(ctx, db, rubric_id, row.semver)


@router.put("/rubrics/{rubric_id}/drafts/{semver}")
async def save_draft(
    rubric_id: RubricId, semver: Semver, body: DraftUpdate, ctx: ContextDep
) -> RubricVersionView:
    """Save a draft. A draft may be incomplete; what still stops it from being published
    comes back in ``problems``."""
    changes = body.model_dump(exclude={"base_hash"})
    with ctx.factory() as db, db.begin():
        try:
            studio.save_draft(db, rubric_id, semver, changes, body.base_hash)
        except StudioError as exc:
            raise _api(exc) from exc
        return _view(ctx, db, rubric_id, semver)


@router.delete("/rubrics/{rubric_id}/drafts/{semver}")
async def delete_draft(
    rubric_id: RubricId, semver: Semver, ctx: ContextDep, confirm: bool = False
) -> DraftDeleted:
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm that this draft should be deleted.")
    with ctx.factory() as db, db.begin():
        try:
            studio.delete_draft(db, rubric_id, semver)
        except StudioError as exc:
            raise _api(exc) from exc
    return DraftDeleted(deleted=True)


@router.post("/rubrics/{rubric_id}/publish")
async def publish_version(rubric_id: RubricId, body: PublishRequest, ctx: ContextDep) -> RubricVersionView:
    """Publish a draft. From then on new answers are scored with it. Results already
    stored keep the version they were scored with, and a published version is never
    edited or withdrawn."""
    if not body.confirm:
        raise ApiError(400, "confirmation_required", "Confirm that this version should be published.")
    with ctx.factory() as db, db.begin():
        try:
            studio.publish(db, rubric_id, body.version, body.base_hash)
        except StudioError as exc:
            raise _api(exc) from exc
    with ctx.factory() as db:
        # Only after the commit: the version in use changes for the whole app in one step.
        ctx.rubrics.update(studio.active_definitions(db, ctx.seed_rubrics))
        return _view(ctx, db, rubric_id, body.version)
