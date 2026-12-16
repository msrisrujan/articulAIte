"""Profile, career facts and story bank API (spec 1, 3, 9).

Everything here is typed by the user. Nothing is generated, and a fact counts as
confirmed only after the user confirms that exact sentence.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.db.models import CareerFact, Profile, Story
from app.services import profile as svc
from app.services.context import AppContext
from app.services.profile import ProfileError

router = APIRouter(prefix="/api/v1/profile")
ContextDep = Annotated[AppContext, Depends(deps.context)]
ShortList = Annotated[list[Annotated[str, Field(min_length=1, max_length=200)]], Field(max_length=20)]
StarText = Annotated[str, Field(max_length=4000)]


class ProfileView(BaseModel):
    display_name: str
    target_roles: list[str]
    interests: list[str]
    goals: list[str]
    share_with_coach: bool  # confirmed facts may be sent to the coach model
    facts_confirmed: int
    facts_draft: int
    facts_rejected: int


class ProfileUpdate(BaseModel):
    """Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, max_length=200)
    target_roles: ShortList | None = None
    interests: ShortList | None = None
    goals: ShortList | None = None
    share_with_coach: bool | None = None


class FactView(BaseModel):
    id: str
    statement: str
    status: str  # draft | confirmed | rejected
    confirmed_at: str | None


class FactCreate(BaseModel):
    statement: str = Field(min_length=3, max_length=1000)


class FactUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str | None = Field(default=None, min_length=3, max_length=1000)
    status: Literal["draft", "confirmed", "rejected"] | None = None


class StoryView(BaseModel):
    id: str
    title: str
    situation: str
    task: str
    action: str
    result: str
    fact_ids: list[str]
    tags: list[str]  # taxonomy topic ids
    revision: int
    gaps: list[str]  # what is still open; the app never fills these in


class StoryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=300)
    situation: StarText = ""
    task: StarText = ""
    action: StarText = ""
    result: StarText = ""
    fact_ids: list[str] = Field(default_factory=list, max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=12)


class Removed(BaseModel):
    deleted: bool


def _api(exc: ProfileError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _view(db: Session, profile: Profile | None) -> ProfileView:
    counts = svc.fact_counts(db, profile)
    return ProfileView(
        display_name=profile.display_name if profile else "",
        target_roles=list(profile.target_roles_json or []) if profile else [],
        interests=list(profile.interests_json or []) if profile else [],
        goals=list(profile.goals_json or []) if profile else [],
        share_with_coach=bool(profile and profile.share_with_coach),
        facts_confirmed=counts["confirmed"],
        facts_draft=counts["draft"],
        facts_rejected=counts["rejected"],
    )


def _fact_view(fact: CareerFact) -> FactView:
    return FactView(
        id=fact.id,
        statement=fact.statement,
        status=fact.verification_status,
        confirmed_at=svc.aware_iso(fact.confirmed_at),
    )


def _fact(db: Session, fact_id: str) -> CareerFact:
    row = db.get(CareerFact, fact_id)
    if row is None:
        raise ApiError(404, "not_found", "Fact not found.")
    return row


def _story(db: Session, story_id: str) -> Story:
    row = db.get(Story, story_id)
    if row is None:
        raise ApiError(404, "not_found", "Story not found.")
    return row


def _story_view(db: Session, profile: Profile, story: Story) -> StoryView:
    facts = {f.id: f for f in svc.list_facts(db, profile)}
    return StoryView.model_validate(svc.story_dict(story, facts))


@router.get("")
async def get_profile(ctx: ContextDep) -> ProfileView:
    with ctx.factory() as db:
        return _view(db, svc.get_profile(db))


@router.put("")
async def put_profile(body: ProfileUpdate, ctx: ContextDep) -> ProfileView:
    with ctx.factory() as db, db.begin():
        profile = svc.get_profile(db, create=True)
        assert profile is not None
        changes = body.model_dump(exclude_unset=True)
        if changes.get("display_name") is not None:
            profile.display_name = changes["display_name"].strip()
        for field, column in (
            ("target_roles", "target_roles_json"),
            ("interests", "interests_json"),
            ("goals", "goals_json"),
        ):
            if changes.get(field) is not None:
                setattr(profile, column, [v.strip() for v in changes[field] if v.strip()])
        if changes.get("share_with_coach") is not None:
            profile.share_with_coach = bool(changes["share_with_coach"])
        svc.touch(profile)
        return _view(db, profile)


@router.get("/facts")
async def list_facts(ctx: ContextDep) -> list[FactView]:
    with ctx.factory() as db:
        return [_fact_view(f) for f in svc.list_facts(db, svc.get_profile(db))]


@router.post("/facts", status_code=201)
async def add_fact(body: FactCreate, ctx: ContextDep) -> FactView:
    """A new fact is a draft until the user confirms it."""
    with ctx.factory() as db, db.begin():
        profile = svc.get_profile(db, create=True)
        assert profile is not None
        fact = CareerFact(profile_id=profile.id, statement=body.statement.strip())
        db.add(fact)
        db.flush()
        return _fact_view(fact)


@router.put("/facts/{fact_id}")
async def update_fact(fact_id: str, body: FactUpdate, ctx: ContextDep) -> FactView:
    with ctx.factory() as db, db.begin():
        fact = _fact(db, fact_id)
        svc.edit_fact(fact, body.statement, body.status)
        return _fact_view(fact)


@router.delete("/facts/{fact_id}")
async def delete_fact(fact_id: str, ctx: ContextDep, confirm: bool = False) -> Removed:
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        svc.delete_fact(db, _fact(db, fact_id))
    return Removed(deleted=True)


@router.get("/stories")
async def list_stories(ctx: ContextDep) -> list[StoryView]:
    with ctx.factory() as db:
        profile = svc.get_profile(db)
        facts = {f.id: f for f in svc.list_facts(db, profile)}
        return [StoryView.model_validate(svc.story_dict(s, facts)) for s in svc.list_stories(db, profile)]


def _write_story(db: Session, profile: Profile, story: Story, body: StoryWrite) -> None:
    fact_ids, tags = list(dict.fromkeys(body.fact_ids)), list(dict.fromkeys(body.tags))
    try:
        svc.check_story_links(db, profile, fact_ids, tags)
    except ProfileError as exc:
        raise _api(exc) from exc
    story.title = body.title.strip()
    story.situation, story.task = body.situation.strip(), body.task.strip()
    story.action, story.result = body.action.strip(), body.result.strip()
    story.fact_ids_json, story.tags_json = fact_ids, tags


@router.post("/stories", status_code=201)
async def add_story(body: StoryWrite, ctx: ContextDep) -> StoryView:
    with ctx.factory() as db, db.begin():
        profile = svc.get_profile(db, create=True)
        assert profile is not None
        story = Story(profile_id=profile.id, title=body.title.strip())
        _write_story(db, profile, story, body)
        db.add(story)
        db.flush()
        return _story_view(db, profile, story)


@router.put("/stories/{story_id}")
async def update_story(story_id: str, body: StoryWrite, ctx: ContextDep) -> StoryView:
    with ctx.factory() as db, db.begin():
        story = _story(db, story_id)
        profile = db.get(Profile, story.profile_id)
        assert profile is not None
        _write_story(db, profile, story, body)
        story.revision += 1
        db.flush()
        return _story_view(db, profile, story)


@router.delete("/stories/{story_id}")
async def delete_story(story_id: str, ctx: ContextDep, confirm: bool = False) -> Removed:
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        db.delete(_story(db, story_id))
    return Removed(deleted=True)
