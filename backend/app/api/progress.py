"""Progress dashboard, baseline check, goals and the daily plan (spec 8, 11, 12).

Everything returned here is computed by application code from stored results. Sample
(mock mode) results are shown only when asked for, and never together with real ones.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.api.views import SessionView, session_view
from app.db.models import Goal
from app.domain import planner
from app.modes import MODES
from app.services import practice, progress
from app.services.context import AppContext
from app.services.practice import PracticeError

router = APIRouter(prefix="/api/v1")

PERIODS = (7, 30, 90)
ContextDep = Annotated[AppContext, Depends(deps.context)]


# --- Response models ---------------------------------------------------------------------------


class ProgressTotals(BaseModel):
    answers: int
    assessed: int
    unique_questions: int
    sessions: int
    confirmed_errors: int
    mean_coverage: float | None
    practice_minutes: int
    practice_sessions: int


class SeriesPoint(BaseModel):
    at: str
    final: float
    coverage: float | None
    capped: bool
    baseline: bool
    # The judge behind this answer (its model or its instructions) is not the one behind
    # the answer before it, so part of a difference between the two may come from the judge.
    judge_changed: bool
    attempt_id: str
    session_id: str


class ProgressSeries(BaseModel):
    """Answers that can be compared: same kind of question, role level, rubric version and
    input mode."""

    question_mode: str
    question_mode_label: str
    rubric_id: str
    rubric_version: str
    input_mode: str
    role_level: str  # "" when the questions were not written for a level
    answers: int
    withheld: int  # answers whose overall score was withheld (not points on the line)
    points: list[SeriesPoint]
    judge_changes: int  # how many points were judged differently from the point before
    mean_coverage: float | None
    trend_ready: bool  # false until there are enough comparable points to read a trend
    needed_for_trend: int
    first: float | None
    latest: float | None
    change: float | None  # latest minus first; null until trend_ready


class CriterionTrend(BaseModel):
    id: str
    name: str
    mean: float
    count: int
    low_count: int
    enough: bool


class CriterionGroup(BaseModel):
    rubric_id: str
    rubric_version: str
    input_mode: str
    role_level: str
    judge_versions: int  # more than 1: the averages mix answers judged by different judges
    criteria: list[CriterionTrend]


class RecurringGap(BaseModel):
    rubric_id: str
    rubric_version: str
    input_mode: str
    role_level: str
    criterion_id: str
    criterion_name: str
    low_count: int
    count: int


class TopicProgress(BaseModel):
    id: str
    name: str
    bank_questions: int
    answers: int
    assessed: int
    latest_score: float | None
    latest_rubric_id: str | None
    best_score: float | None
    last_at: str | None


class DomainProgress(BaseModel):
    id: str
    name: str
    kind: str
    practiced_topics: int
    topics: list[TopicProgress]


class ModeOption(BaseModel):
    id: str
    label: str


class BaselineRow(BaseModel):
    question_mode: str
    question_mode_label: str
    rubric_id: str
    rubric_version: str
    input_mode: str
    role_level: str
    baseline: float | None
    baseline_coverage: float | None
    latest: float | None
    comparable_since: int
    change: float | None
    judge_changed: bool  # the latest answer was not judged by the judge that judged the baseline


class BaselineStatus(BaseModel):
    status: str  # none | in_progress | done
    session_id: str | None
    completed_at: str | None


class BaselineView(BaselineStatus):
    comparison: list[BaselineRow]


class GoalSummary(BaseModel):
    """Goals set and reached, from real answers over all time (not the chosen period)."""

    total: int
    reached: int


class ProgressView(BaseModel):
    sample: bool  # true: this is sample (mock mode) data, not an assessment
    days: int | None
    mode: str | None
    min_trend: int
    hidden_answers: int  # answers of the other kind (sample or real), never mixed in
    totals: ProgressTotals
    series: list[ProgressSeries]
    criteria: list[CriterionGroup]
    recurring_gaps: list[RecurringGap]
    domains: list[DomainProgress]
    modes: list[ModeOption]
    baseline: BaselineView
    goals: GoalSummary


class GoalProgress(BaseModel):
    """Measured on real answers only. A topic is reached when its latest scored answer is at
    ``target_score`` or more; a goal is reached when every one of its topics is."""

    status: str  # not_started | in_progress | reached
    topics: int
    practiced_topics: int
    reached_topics: int
    latest_score: float | None  # for a goal on one topic
    target_score: float


class GoalView(BaseModel):
    id: str
    kind: str  # topic | domain
    ref: str
    name: str
    target: str
    priority: int
    due_date: str | None
    progress: GoalProgress


class GoalWrite(BaseModel):
    kind: Literal["topic", "domain"]
    ref: str = Field(min_length=1, max_length=64)
    target: str = Field(default="", max_length=200)
    priority: int = Field(default=3, ge=1, le=5)
    due_date: str | None = Field(default=None, max_length=10)


class GoalDeleted(BaseModel):
    deleted: bool


class PlanEvidence(BaseModel):
    answers: int
    scored_answers: int
    latest_score: float | None


class PlanItemView(BaseModel):
    id: str
    block: str  # impromptu | technical | leadership | interview | corrective | baseline
    label: str
    minutes: int
    mode: str
    mode_label: str
    question_id: str | None
    question_text: str | None
    topic_id: str | None
    topic_name: str | None
    purpose: str  # weakness | spaced_review | new_topic | goal | routine | baseline
    reason: str
    evidence: PlanEvidence
    confidence: str  # none | low | ok: how much real evidence stands behind the reason
    new_topic: bool
    status: str  # todo | in_progress | done | skipped
    session_id: str | None


class PriorityView(BaseModel):
    topic_id: str
    topic_name: str
    latest_score: float
    scored_answers: int
    confidence: str


class DailyPlanView(BaseModel):
    date: str
    minutes: int
    planned_minutes: int  # every item that is not skipped
    remaining_minutes: int  # items still to do or in progress
    items: list[PlanItemView]
    notes: list[str]
    priorities: list[PriorityView]  # weakest scored topics; empty until something real is scored
    real_answers: int
    baseline: BaselineStatus


class PlanRequest(BaseModel):
    minutes: int = Field(default=planner.DEFAULT_MINUTES, ge=planner.MIN_MINUTES, le=planner.MAX_MINUTES)


def _api(exc: PracticeError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


# --- Progress and baseline -----------------------------------------------------------------------


@router.get("/progress")
async def get_progress(
    ctx: ContextDep,
    days: Annotated[int | None, Query()] = None,
    mode: Annotated[str | None, Query(max_length=40)] = None,
    sample: bool = False,
) -> ProgressView:
    """Trends over comparable answers only. ``sample=true`` shows mock-mode results instead
    of real ones; the two are never combined."""
    if days is not None and days not in PERIODS:
        raise ApiError(422, "unknown_period", "Choose 7, 30 or 90 days, or leave the period out.")
    if mode is not None and mode not in MODES:
        raise ApiError(422, "unknown_mode", "That practice mode is not available.")
    with ctx.factory() as db:
        return ProgressView.model_validate(progress.progress_view(db, days=days, mode=mode, sample=sample))


@router.post("/baseline", status_code=201)
async def start_baseline(ctx: ContextDep) -> SessionView:
    """Start the baseline check, or return the one already in progress."""
    with ctx.factory() as db, db.begin():
        try:
            session, created = progress.start_baseline(db, ctx.rubrics, ctx.settings.session_usage_cap_usd)
        except PracticeError as exc:
            raise _api(exc) from exc
        if created:
            _announce(ctx, db, session.id)
        return session_view(ctx, db, session)


def _announce(ctx: AppContext, db: Session, session_id: str) -> None:
    first = practice.session_turns(db, session_id)[0]
    ctx.events.add(db, session_id, "session.updated", status="ACTIVE")
    ctx.events.add(db, session_id, "question.ready", turn_id=first.id)


# --- Goals -----------------------------------------------------------------------------------------


def _due(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ApiError(422, "invalid_date", "Use a date like 2026-03-31.") from exc


def _goal(db: Session, goal_id: str) -> Goal:
    row = db.get(Goal, goal_id)
    if row is None:
        raise ApiError(404, "not_found", "Goal not found.")
    return row


def _apply(goal: Goal, body: GoalWrite) -> None:
    try:
        progress.goal_target(body.kind, body.ref)
    except PracticeError as exc:
        raise _api(exc) from exc
    goal.criterion_or_topic = f"{body.kind}:{body.ref}"
    goal.target = body.target.strip()
    goal.priority = body.priority
    goal.due_date = _due(body.due_date)


@router.get("/goals")
async def list_goals(ctx: ContextDep) -> list[GoalView]:
    with ctx.factory() as db:
        stats = progress.real_topic_stats(db)
        return [GoalView.model_validate(progress.goal_dict(g, stats)) for g in progress.list_goals(db)]


@router.post("/goals", status_code=201)
async def create_goal(body: GoalWrite, ctx: ContextDep) -> GoalView:
    """A goal on a topic or an area. It raises that topic's priority in the daily plan."""
    with ctx.factory() as db, db.begin():
        goal = Goal(criterion_or_topic="", target="")
        _apply(goal, body)
        db.add(goal)
        db.flush()
        return GoalView.model_validate(progress.goal_dict(goal, progress.real_topic_stats(db)))


@router.put("/goals/{goal_id}")
async def update_goal(goal_id: str, body: GoalWrite, ctx: ContextDep) -> GoalView:
    with ctx.factory() as db, db.begin():
        goal = _goal(db, goal_id)
        _apply(goal, body)
        return GoalView.model_validate(progress.goal_dict(goal, progress.real_topic_stats(db)))


@router.delete("/goals/{goal_id}")
async def delete_goal(goal_id: str, ctx: ContextDep, confirm: bool = False) -> GoalDeleted:
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        db.delete(_goal(db, goal_id))
    return GoalDeleted(deleted=True)


# --- Daily plan --------------------------------------------------------------------------------------


@router.get("/plan/today")
async def get_today_plan(ctx: ContextDep) -> DailyPlanView:
    """Today's plan. The first request of the day builds it from the results stored then."""
    with ctx.factory() as db, db.begin():
        plan = progress.today_plan(db, today=progress.local_today())
        return DailyPlanView.model_validate(progress.plan_dict(db, plan))


@router.post("/plan/today")
async def rebuild_today_plan(body: PlanRequest, ctx: ContextDep) -> DailyPlanView:
    """Build today's plan again for the minutes you have, from the results stored now."""
    with ctx.factory() as db, db.begin():
        plan = progress.build_today(db, today=progress.local_today(), minutes=body.minutes)
        return DailyPlanView.model_validate(progress.plan_dict(db, plan))


@router.post("/plan/today/items/{item_id}/start", status_code=201)
async def start_plan_item(item_id: str, ctx: ContextDep) -> SessionView:
    """Start the practice session for one item of today's plan (or return the one it has)."""
    with ctx.factory() as db, db.begin():
        plan = progress.today_plan(db, today=progress.local_today())
        try:
            session, created = progress.start_item(
                db, plan, item_id, ctx.rubrics, ctx.settings.session_usage_cap_usd
            )
        except PracticeError as exc:
            raise _api(exc) from exc
        if created:
            _announce(ctx, db, session.id)
        return session_view(ctx, db, session)


@router.post("/plan/today/items/{item_id}/skip")
async def skip_plan_item(item_id: str, ctx: ContextDep) -> DailyPlanView:
    with ctx.factory() as db, db.begin():
        plan = progress.today_plan(db, today=progress.local_today())
        try:
            progress.skip_item(plan, item_id)
        except PracticeError as exc:
            raise _api(exc) from exc
        return DailyPlanView.model_validate(progress.plan_dict(db, plan))
