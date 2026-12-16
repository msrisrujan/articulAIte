"""Your topics: topics and questions the user adds (ADR 0013).

Everything here is typed by the user. Nothing is generated, and nothing is sent to a
model until the user practises one of these questions (then the question, the points a
strong answer covers and the topic's name go to the judges like any other question).
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from app.api import deps
from app.api.errors import ApiError
from app.db.models import UserQuestion, UserTopic
from app.modes import MODES
from app.services import audit
from app.services import user_library as svc
from app.services.context import AppContext
from app.services.user_library import LibraryError

router = APIRouter(prefix="/api/v1/topics")
ContextDep = Annotated[AppContext, Depends(deps.context)]

Kind = Literal["technical", "leadership", "behavioral"]
QuestionMode = Literal[
    "technical_deep_dive",
    "technical_teach_back",
    "system_design_defense",
    "impromptu",
    "leadership_scenario",
    "behavioral_interview",
    "executive_briefing",
]
Keyword = Annotated[str, Field(min_length=2, max_length=40)]
Point = Annotated[str, Field(min_length=3, max_length=300)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TopicCreate(_Strict):
    name: str = Field(min_length=2, max_length=80)
    kind: Kind
    description: str = Field(default="", max_length=500)
    keywords: list[Keyword] = Field(default_factory=list, max_length=12)


class TopicUpdate(_Strict):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    keywords: list[Keyword] | None = Field(default=None, max_length=12)


class QuestionCreate(_Strict):
    mode: QuestionMode
    body: str = Field(min_length=20, max_length=1000)
    points: list[Point] = Field(min_length=1, max_length=8)  # what a strong answer covers
    mistakes: list[Point] = Field(default_factory=list, max_length=6)
    difficulty: int = Field(default=3, ge=1, le=5)
    answer_seconds: int | None = Field(default=None, ge=10, le=1200)


class UserQuestionView(BaseModel):
    id: str
    version: str
    mode: str
    mode_label: str
    body: str
    points: list[str]
    mistakes: list[str]
    difficulty: int
    answer_seconds: int | None


class UserTopicView(BaseModel):
    id: str
    name: str
    kind: Kind
    area: str  # the area it is listed under in the labs and on Progress
    description: str
    keywords: list[str]
    questions: list[UserQuestionView]


def _api(exc: LibraryError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _question_view(q: UserQuestion) -> UserQuestionView:
    return UserQuestionView(
        id=q.id,
        version=svc.USER_VERSION,
        mode=q.mode,
        mode_label=MODES[q.mode].label if q.mode in MODES else q.mode,
        body=q.body,
        points=list(q.points_json or []),
        mistakes=list(q.mistakes_json or []),
        difficulty=q.difficulty,
        answer_seconds=q.answer_seconds,
    )


def _topic_view(t: UserTopic, questions: list[UserQuestion]) -> UserTopicView:
    return UserTopicView(
        id=t.id,
        name=t.name,
        kind=t.kind,
        area=svc.DOMAIN_NAMES[t.kind],
        description=t.description,
        keywords=list(t.keywords_json or []),
        questions=[_question_view(q) for q in questions],
    )


def _one(ctx: AppContext, topic_id: str) -> UserTopicView:
    with ctx.factory() as db:
        found = next((x for x in svc.active_topics(db) if x[0].id == topic_id), None)
        if found is None:
            raise ApiError(404, "not_found", "Topic not found.")
        return _topic_view(*found)


@router.get("")
async def list_topics(ctx: ContextDep) -> list[UserTopicView]:
    with ctx.factory() as db:
        return [_topic_view(t, qs) for t, qs in svc.active_topics(db)]


@router.post("", status_code=201)
async def create_topic(body: TopicCreate, ctx: ContextDep) -> UserTopicView:
    with ctx.factory() as db, db.begin():
        try:
            topic = svc.create_topic(
                db, name=body.name, kind=body.kind, description=body.description, keywords=body.keywords
            )
        except LibraryError as exc:
            raise _api(exc) from exc
        audit.record(db, "topic.created", "topic", topic.id, kind=topic.kind, keywords=len(body.keywords))
        svc.refresh(db)
        topic_id = topic.id
    return _one(ctx, topic_id)


@router.patch("/{topic_id}")
async def update_topic(topic_id: str, body: TopicUpdate, ctx: ContextDep) -> UserTopicView:
    with ctx.factory() as db, db.begin():
        try:
            svc.update_topic(
                db, topic_id, name=body.name, description=body.description, keywords=body.keywords
            )
        except LibraryError as exc:
            raise _api(exc) from exc
        audit.record(db, "topic.updated", "topic", topic_id)
        svc.refresh(db)
    return _one(ctx, topic_id)


@router.post("/{topic_id}/archive")
async def archive_topic(topic_id: str, ctx: ContextDep) -> list[UserTopicView]:
    """Remove a topic from every list. Earlier answers on it keep their wording and scores."""
    with ctx.factory() as db, db.begin():
        try:
            svc.archive_topic(db, topic_id)
        except LibraryError as exc:
            raise _api(exc) from exc
        audit.record(db, "topic.archived", "topic", topic_id)
        svc.refresh(db)
    return await list_topics(ctx)


@router.post("/{topic_id}/questions", status_code=201)
async def add_question(topic_id: str, body: QuestionCreate, ctx: ContextDep) -> UserTopicView:
    with ctx.factory() as db, db.begin():
        try:
            row = svc.add_question(
                db,
                topic_id,
                mode=body.mode,
                body=body.body,
                points=body.points,
                mistakes=body.mistakes,
                difficulty=body.difficulty,
                answer_seconds=body.answer_seconds,
            )
        except LibraryError as exc:
            raise _api(exc) from exc
        audit.record(
            db, "topic.question_added", "user_question", row.id, mode=row.mode, points=len(body.points)
        )
        svc.refresh(db)
    return _one(ctx, topic_id)


@router.post("/questions/{question_id}/archive")
async def archive_question(question_id: str, ctx: ContextDep) -> UserTopicView:
    """Remove a question from every list. Earlier answers to it keep its wording."""
    with ctx.factory() as db, db.begin():
        try:
            row = svc.archive_question(db, question_id)
        except LibraryError as exc:
            raise _api(exc) from exc
        audit.record(db, "topic.question_archived", "user_question", question_id)
        svc.refresh(db)
        topic_id = row.topic_id
    try:
        return _one(ctx, topic_id)
    except ApiError:
        raise ApiError(404, "not_found", "Topic not found.") from None
