"""Scoring history, scoring again and disputes for one answer, and the activity log
(spec 7.3, 11, 15 Phase 3).

Scoring again never replaces anything: each request adds a run, and the run that was
there before stays exactly as it was. While a session is holding its feedback none of
these endpoints answer, because every one of them would reveal a score.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.db.models import Attempt, AuditEvent, EvaluationRun, PracticeSession, ScoreDispute, Turn
from app.services import audit, pipeline, practice, scoring
from app.services import rubrics as studio
from app.services.context import AppContext
from app.services.scoring import MAX_DISPUTES, MAX_REASON, MIN_REASON, ScoringError

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]


class RunSummary(BaseModel):
    run_id: str
    attempt_id: str
    created_at: str | None
    status: str  # running | completed | failed
    trigger: str  # first | again | rubric | dispute
    current: bool  # the result shown for this answer
    is_fixture: bool
    rubric_id: str
    rubric_version: str
    role_level: str | None  # the role level whose weights were used, if any
    final: float | None
    coverage: float | None
    published: bool
    cap_applied: bool
    judge: str  # the judge models and instruction versions behind it
    transcript_revision: int | None
    error_code: str | None
    error_message: str | None
    invalidated_reason: str | None
    dispute_id: str | None


class EvaluationDetail(RunSummary):
    report: dict[str, Any] | None


class DisputeView(BaseModel):
    id: str
    attempt_id: str
    run_id: str  # the result that was questioned; it is never changed
    criterion_id: str | None
    reason: str
    status: str  # open | rescored | failed
    error_code: str | None
    error_message: str | None
    resolution_run_id: str | None
    outcome: dict[str, Any] | None  # before, after and whether anything changed
    created_at: str | None
    resolved_at: str | None


class RescoreVersion(BaseModel):
    version: str
    status: str
    active: bool


class ScoringHistory(BaseModel):
    attempt_id: str
    rubric_id: str | None
    runs: list[RunSummary]  # newest first
    versions: list[RescoreVersion]  # rubric versions this answer can be scored again with
    disputes: list[DisputeView]
    disputes_left: int
    dispute_min_chars: int
    dispute_max_chars: int
    gateway_mode: str


class RescoreRequest(BaseModel):
    # Leave empty to score again with the version in use; name a stored version to use that one.
    rubric_version: str | None = Field(default=None, pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


class DisputeRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=36)
    criterion_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    reason: str = Field(min_length=MIN_REASON, max_length=MAX_REASON * 2)


class AuditEntry(BaseModel):
    id: str
    at: str
    action: str
    subject_type: str
    subject_id: str
    details: dict[str, Any]


class AuditPage(BaseModel):
    total: int
    items: list[AuditEntry]


def _api(exc: ScoringError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _attempt(db: Session, attempt_id: str) -> tuple[Attempt, Turn, PracticeSession]:
    """An answer whose scores may be shown: never one in a session holding its feedback."""
    attempt = db.get(Attempt, attempt_id)
    turn = db.get(Turn, attempt.turn_id) if attempt else None
    session = db.get(PracticeSession, turn.session_id) if turn else None
    if attempt is None or turn is None or session is None:
        raise ApiError(404, "not_found", "Attempt not found.")
    if practice.feedback_deferred(session):
        raise ApiError(409, "feedback_deferred", "Feedback for this session comes when you finish it.")
    return attempt, turn, session


def _history(ctx: AppContext, db: Session, attempt: Attempt, turn: Turn) -> ScoringHistory:
    active = ctx.rubrics.get(turn.rubric_id or "")
    disputes = scoring.disputes_for(db, attempt.id)
    return ScoringHistory(
        attempt_id=attempt.id,
        rubric_id=turn.rubric_id,
        runs=[RunSummary.model_validate(r) for r in scoring.run_history(db, attempt)],
        versions=[
            RescoreVersion.model_validate(v)
            for v in scoring.rescore_versions(db, turn.rubric_id or "", active.version if active else "")
        ],
        disputes=[DisputeView.model_validate(scoring.dispute_view(db, d)) for d in disputes],
        disputes_left=max(MAX_DISPUTES - len(disputes), 0),
        dispute_min_chars=MIN_REASON,
        dispute_max_chars=MAX_REASON,
        gateway_mode=ctx.settings.gateway_mode.value,
    )


@router.get("/attempts/{attempt_id}/runs")
async def get_scoring_history(attempt_id: str, ctx: ContextDep) -> ScoringHistory:
    with ctx.factory() as db:
        attempt, turn, _ = _attempt(db, attempt_id)
        return _history(ctx, db, attempt, turn)


@router.get("/evaluations/{run_id}")
async def get_evaluation(run_id: str, ctx: ContextDep) -> EvaluationDetail:
    """One scoring of an answer, exactly as it was stored."""
    with ctx.factory() as db:
        run = db.get(EvaluationRun, run_id)
        if run is None:
            raise ApiError(404, "not_found", "Result not found.")
        _attempt(db, run.attempt_id)
        return EvaluationDetail.model_validate(scoring.evaluation_detail(db, run))


@router.post("/attempts/{attempt_id}/rescore", status_code=202)
async def rescore_attempt(attempt_id: str, body: RescoreRequest, ctx: ContextDep) -> ScoringHistory:
    """Score the answer again as a new run. Earlier runs are kept as they are."""
    with ctx.factory() as db, db.begin():
        attempt, turn, session = _attempt(db, attempt_id)
        if attempt.status not in ("TRANSCRIBED", "EVALUATED"):
            raise ApiError(409, "attempt_busy", "This answer cannot be scored again right now.")
        if body.rubric_version is not None and (
            studio.usable_for_scoring(db, turn.rubric_id or "", body.rubric_version) is None
        ):
            raise ApiError(
                404, "version_not_found", "That rubric version is not one this answer can be scored with."
            )
        practice.begin_evaluation(attempt)
        session_id, turn_id = session.id, turn.id
    pipeline.enqueue_evaluate(
        ctx,
        attempt_id,
        session_id,
        turn_id,
        trigger="rubric" if body.rubric_version else "again",
        rubric_version=body.rubric_version,
    )
    ctx.wake()
    with ctx.factory() as db:
        attempt, turn, _ = _attempt(db, attempt_id)
        return _history(ctx, db, attempt, turn)


@router.post("/attempts/{attempt_id}/disputes", status_code=202)
async def open_dispute(attempt_id: str, body: DisputeRequest, ctx: ContextDep) -> ScoringHistory:
    """Question a result. The answer is scored again with the same rubric version, and the
    judge is told what was questioned. The result that was questioned is kept unchanged."""
    with ctx.factory() as db, db.begin():
        attempt, turn, session = _attempt(db, attempt_id)
        try:
            dispute, semver = scoring.open_dispute(db, attempt, body.run_id, body.criterion_id, body.reason)
        except ScoringError as exc:
            raise _api(exc) from exc
        dispute_id, session_id, turn_id = dispute.id, session.id, turn.id
    pipeline.enqueue_evaluate(
        ctx, attempt_id, session_id, turn_id, trigger="dispute", rubric_version=semver, dispute_id=dispute_id
    )
    ctx.wake()
    with ctx.factory() as db:
        attempt, turn, _ = _attempt(db, attempt_id)
        return _history(ctx, db, attempt, turn)


@router.post("/disputes/{dispute_id}/retry", status_code=202)
async def retry_dispute(dispute_id: str, ctx: ContextDep) -> ScoringHistory:
    with ctx.factory() as db, db.begin():
        dispute = db.get(ScoreDispute, dispute_id)
        if dispute is None:
            raise ApiError(404, "not_found", "Not found.")
        attempt, turn, session = _attempt(db, dispute.attempt_id)
        try:
            semver = scoring.retry_dispute(db, dispute, attempt)
        except ScoringError as exc:
            raise _api(exc) from exc
        attempt_id, session_id, turn_id = attempt.id, session.id, turn.id
    pipeline.enqueue_evaluate(
        ctx, attempt_id, session_id, turn_id, trigger="dispute", rubric_version=semver, dispute_id=dispute_id
    )
    ctx.wake()
    with ctx.factory() as db:
        attempt, turn, _ = _attempt(db, attempt_id)
        return _history(ctx, db, attempt, turn)


@router.get("/audit")
async def get_audit(
    ctx: ContextDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    prefix: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_.]+$")] = None,
) -> AuditPage:
    """What was changed and when: ids, versions, counts and statuses, never content."""
    with ctx.factory() as db:
        count = select(func.count()).select_from(AuditEvent)
        if prefix:
            count = count.where(AuditEvent.action.startswith(prefix, autoescape=True))
        return AuditPage(
            total=db.scalar(count) or 0,
            items=[
                AuditEntry.model_validate(e)
                for e in audit.recent(db, limit=limit, offset=offset, prefix=prefix)
            ],
        )
