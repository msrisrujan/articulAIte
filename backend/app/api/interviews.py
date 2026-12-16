"""Interview lab API: paste a job description, get an interview plan with coverage
(spec 3, 4, 15 Phase 2)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.api.views import SessionView, session_view
from app.db.models import InterviewPlan
from app.services import interviews, practice
from app.services.context import AppContext
from app.services.practice import PracticeError

router = APIRouter(prefix="/api/v1/interviews")
ContextDep = Annotated[AppContext, Depends(deps.context)]


class CreatePlan(BaseModel):
    target_role: str = Field(min_length=1, max_length=200)
    role_level: str = Field(default="", max_length=50)
    job_description: str = Field(min_length=40, max_length=interviews.MAX_JD_CHARS)
    minutes: int = Field(default=45, ge=15, le=90)
    difficulty: int = Field(default=3, ge=1, le=5)
    style: Literal["standard", "panel"] = "standard"
    # Also ask Claude to read the job description (uses plan usage). The built-in keyword
    # mapping is used when this is off, and as the fallback when the model's answer fails checks.
    use_model: bool = False


class PlanSummary(BaseModel):
    id: str
    target_role: str
    role_level: str
    style: str
    minutes: int
    created_at: str
    competency_count: int
    question_count: int
    session_count: int


class CompetencyCoverage(BaseModel):
    topic_id: str
    status: str  # not_planned | not_asked | skipped | answered | unscored | assessed
    planned_questions: int
    asked: int
    answers: int
    score: float | None  # mean published score; null until judged, and while feedback is held
    scored_answers: int
    is_fixture: bool
    note: str


class StoryRef(BaseModel):
    id: str
    title: str


class CompetencyView(BaseModel):
    topic_id: str
    name: str
    domain_id: str
    domain_name: str
    kind: str
    importance: int
    requirement: str  # quoted word for word from the job description
    source: str  # keywords | model
    bank_questions: int
    stories: list[StoryRef]
    coverage: CompetencyCoverage


class SlotView(BaseModel):
    id: str
    kind: str  # seed | generated
    competency_id: str | None
    competency_name: str
    persona_label: str
    question_mode: str | None
    difficulty: int | None
    rubric_id: str | None


class PlanSession(BaseModel):
    id: str
    status: str
    created_at: str
    ended_at: str | None
    answered_count: int


class ReadinessGap(BaseModel):
    topic_id: str
    name: str
    importance: int
    reason: str


class Readiness(BaseModel):
    finished_sessions: int
    gaps: list[ReadinessGap]


class PlanView(PlanSummary):
    difficulty: int
    mapper: str
    is_fixture: bool
    notes: list[str]
    job_description: str
    competencies: list[CompetencyView]
    slots: list[SlotView]
    sessions: list[PlanSession]
    readiness: Readiness


class PlanDeleted(BaseModel):
    deleted: bool
    sessions_kept: int


def _plan(db: Session, plan_id: str) -> InterviewPlan:
    row = db.get(InterviewPlan, plan_id)
    if row is None:
        raise ApiError(404, "not_found", "Interview plan not found.")
    return row


@router.get("/plans")
async def list_plans(ctx: ContextDep) -> list[PlanSummary]:
    with ctx.factory() as db:
        plans = db.scalars(select(InterviewPlan).order_by(InterviewPlan.created_at.desc(), InterviewPlan.id))
        return [PlanSummary.model_validate(interviews.plan_summary(db, p)) for p in plans]


@router.post("/plans", status_code=201)
async def create_plan(body: CreatePlan, ctx: ContextDep) -> PlanView:
    text = body.job_description.strip()
    # The model call, when asked for, happens outside any database transaction.
    competencies, mapper, is_fixture, notes = await interviews.map_job_description(
        ctx, text, use_model=body.use_model
    )
    if not competencies:
        raise ApiError(
            422,
            "no_competencies",
            "No topic from the catalog was found in that text. Paste the full job description, "
            "including its responsibilities and requirements.",
        )
    with ctx.factory() as db, db.begin():
        plan = interviews.create_plan(
            db,
            target_role=body.target_role,
            role_level=body.role_level,
            style=body.style,
            minutes=body.minutes,
            difficulty=body.difficulty,
            text=text,
            competencies=competencies,
            mapper=mapper,
            is_fixture=is_fixture,
            notes=notes,
        )
        return PlanView.model_validate(interviews.plan_detail(db, plan))


@router.get("/plans/{plan_id}")
async def get_plan(plan_id: str, ctx: ContextDep) -> PlanView:
    with ctx.factory() as db:
        return PlanView.model_validate(interviews.plan_detail(db, _plan(db, plan_id)))


@router.post("/plans/{plan_id}/sessions", status_code=201)
async def start_plan_session(plan_id: str, ctx: ContextDep) -> SessionView:
    """Start a mock interview that follows this plan. Feedback is held until it is finished."""
    with ctx.factory() as db, db.begin():
        plan = _plan(db, plan_id)
        try:
            session = practice.create_plan_session(
                db,
                ctx.rubrics,
                plan_id=plan.id,
                target_role=plan.target_role,
                slots=[dict(s) for s in plan.blueprint_json or []],
                panel=plan.style == "panel",
                difficulty=plan.difficulty,
                minutes=plan.minutes,
                usage_cap_usd=ctx.settings.session_usage_cap_usd,
                role_level=plan.role_level,
            )
        except PracticeError as exc:
            raise ApiError(exc.status, exc.code, exc.message) from exc
        first = practice.session_turns(db, session.id)[0]
        ctx.events.add(db, session.id, "session.updated", status=session.status)
        ctx.events.add(db, session.id, "question.ready", turn_id=first.id)
        return session_view(ctx, db, session)


@router.delete("/plans/{plan_id}")
async def delete_plan(plan_id: str, ctx: ContextDep, confirm: bool = False) -> PlanDeleted:
    """Delete a plan and the job description pasted into it. Sessions already run are kept."""
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        kept = interviews.delete_plan(db, _plan(db, plan_id))
    return PlanDeleted(deleted=True, sessions_kept=kept)
