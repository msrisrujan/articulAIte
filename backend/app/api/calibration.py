"""Calibration API (spec 11, 16): the cases, the runs and what they measured.

Starting a run with real judges uses the Claude plan, so it needs an explicit
confirmation that names the number of model calls; in mock mode nothing is called.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api import deps
from app.api.errors import ApiError
from app.db.models import CalibrationRun
from app.services import calibration
from app.services.calibration import MAX_REPEATS, CalibrationError
from app.services.context import AppContext
from app.settings import GatewayMode

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]


class CaseView(BaseModel):
    id: str
    kind: str
    title: str
    tests: str  # what a judge could get wrong on this case
    rubric_id: str
    input_mode: str
    expected_review: str  # draft: not yet checked by a person. reviewed: a person agreed.
    checks_coach: bool


class RunPlan(BaseModel):
    dataset_version: str
    case_ids: list[str]
    repeats: int
    rubrics: dict[str, dict[str, str]]  # rubric id -> version, status and hash it runs with
    model_calls: int  # zero real calls in mock mode; this many on the Claude plan otherwise
    gateway_mode: str
    needs_confirmation: bool


class RunView(BaseModel):
    id: str
    status: str  # queued | running | completed | stopped | failed
    error_code: str | None
    is_fixture: bool  # true: the judges were fixtures, so the numbers are sample data
    dataset_version: str
    repeats: int
    cases_planned: int
    cases_done: int
    model_calls: int
    gateway_mode: str
    rubrics: dict[str, dict[str, str]]
    cancel_requested: bool
    created_at: str | None
    finished_at: str | None
    summary: dict[str, Any] | None
    results: list[dict[str, Any]]


class CalibrationOverview(BaseModel):
    dataset_version: str
    note: str
    cases: list[CaseView]
    problems: list[str]  # cases that cannot run against the current rubrics and questions
    default_repeats: int
    max_repeats: int
    gateway_mode: str
    running: bool
    runs: list[RunView]  # newest first, without per-case results


class RunRequest(BaseModel):
    repeats: int = Field(default=3, ge=1, le=MAX_REPEATS)
    case_ids: list[str] | None = Field(default=None, max_length=200)
    # Limit the run to one rubric's cases, optionally with a stored version of it (a draft too).
    rubric_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    rubric_version: str | None = Field(default=None, pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
    # Required when the judges are real: the run uses the Claude plan.
    confirm_real_calls: bool = False


def _api(exc: CalibrationError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, details=exc.details)


def _plan(ctx: AppContext, body: RunRequest) -> dict[str, Any]:
    with ctx.factory() as db:
        try:
            return calibration.plan(
                db,
                ctx,
                repeats=body.repeats,
                case_ids=body.case_ids,
                rubric_id=body.rubric_id,
                rubric_version=body.rubric_version,
            )
        except CalibrationError as exc:
            raise _api(exc) from exc


def _real(ctx: AppContext) -> bool:
    return ctx.settings.gateway_mode is not GatewayMode.MOCK


@router.get("/calibration")
async def get_calibration(ctx: ContextDep) -> CalibrationOverview:
    data = calibration.dataset()
    with ctx.factory() as db:
        runs = [calibration.run_view(r, with_results=False) for r in calibration.recent_runs(db)]
        running = calibration.active_run(db) is not None
    return CalibrationOverview(
        dataset_version=data.dataset_version,
        note=data.note,
        cases=[
            CaseView(
                id=c.id,
                kind=c.kind,
                title=c.title,
                tests=c.tests,
                rubric_id=c.rubric_id,
                input_mode=c.input_mode,
                expected_review=c.expected.review,
                checks_coach=c.check_coach,
            )
            for c in data.cases
        ],
        problems=calibration.problems(data, ctx.rubrics),
        default_repeats=calibration.default_repeats(),
        max_repeats=MAX_REPEATS,
        gateway_mode=ctx.settings.gateway_mode.value,
        running=running,
        runs=[RunView.model_validate(r) for r in runs],
    )


@router.post("/calibration/plan")
async def plan_calibration(body: RunRequest, ctx: ContextDep) -> RunPlan:
    """What a run with these choices would do. Starts nothing and calls no model."""
    return RunPlan(**_plan(ctx, body), needs_confirmation=_real(ctx))


@router.post("/calibration/runs", status_code=202)
async def start_calibration(body: RunRequest, ctx: ContextDep) -> RunView:
    scope = _plan(ctx, body)
    if _real(ctx) and not body.confirm_real_calls:
        raise ApiError(
            400,
            "confirmation_required",
            f"This run makes about {scope['model_calls']} model calls on your Claude plan. "
            "Confirm to start it.",
            details={"model_calls": scope["model_calls"]},
        )
    with ctx.factory() as db, db.begin():
        try:
            run = calibration.create_run(db, scope)
        except CalibrationError as exc:
            raise _api(exc) from exc
        run_id = run.id
    if ctx.background:
        task = asyncio.create_task(calibration.execute(ctx, run_id))
        ctx.tasks.add(task)
        task.add_done_callback(ctx.tasks.discard)
    with ctx.factory() as db:
        return RunView.model_validate(calibration.run_view(_run(db, run_id)))


def _run(db: Any, run_id: str) -> CalibrationRun:
    run = db.get(CalibrationRun, run_id)
    if run is None:
        raise ApiError(404, "not_found", "Calibration run not found.")
    return run  # type: ignore[no-any-return]


@router.get("/calibration/runs/{run_id}")
async def get_calibration_run(run_id: str, ctx: ContextDep) -> RunView:
    with ctx.factory() as db:
        return RunView.model_validate(calibration.run_view(_run(db, run_id)))


@router.post("/calibration/runs/{run_id}/cancel")
async def cancel_calibration_run(run_id: str, ctx: ContextDep) -> RunView:
    """Stop after the pass that is in progress. What was measured so far is kept."""
    with ctx.factory() as db, db.begin():
        run = _run(db, run_id)
        try:
            calibration.request_cancel(db, run)
        except CalibrationError as exc:
            raise _api(exc) from exc
        if not ctx.background and run.status == "queued":
            # Nothing is running it (tests drive runs by hand): close it here.
            run.status, run.error_code = "stopped", "cancelled"
    with ctx.factory() as db:
        return RunView.model_validate(calibration.run_view(_run(db, run_id)))
