"""Scoring history and disputes for one answer (spec 7.3, 15 Phase 3).

An answer can be scored more than once: again on request, with a chosen rubric
version, or because the user questioned a result. Every scoring is its own run.
Nothing here changes a stored run: the result shown for an answer is simply its
latest finished run, and every earlier one stays readable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Attempt,
    CriterionResult,
    EvaluationRun,
    Report,
    RubricVersion,
    ScoreDispute,
    Transcript,
)
from app.domain import progress, state
from app.services import audit
from app.services import rubrics as studio
from app.services.library import latest_run

MAX_DISPUTES = 3  # per answer
MIN_REASON, MAX_REASON = 10, 1000
RUN_ERRORS = {
    "usage_cap": "The usage cap for this session or day was reached.",
    "plan_usage_limited": "Your Claude plan usage limit was reached.",
    "judges_unavailable": "The judges did not return a usable result.",
    "evaluation_error": "Scoring failed unexpectedly.",
    "interrupted": "The app stopped while this was being scored.",
    "rubric_unavailable": "The rubric version it was to be scored with no longer exists.",
}


class ScoringError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _aware(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def run_summary(db: Session, run: EvaluationRun, current_id: str | None) -> dict[str, Any]:
    version = db.get(RubricVersion, run.rubric_version_id)
    row = db.scalar(select(Report).where(Report.run_id == run.id))
    report: dict[str, Any] = dict(row.content_json) if row else {}
    score = report.get("score") or {}
    transcript = db.get(Transcript, run.transcript_id) if run.transcript_id else None
    return {
        "run_id": run.id,
        "attempt_id": run.attempt_id,
        "created_at": _aware(run.created_at),
        "status": run.status,
        "trigger": run.trigger,
        "current": run.id == current_id,
        "is_fixture": run.is_fixture,
        "rubric_id": version.rubric_id if version else "",
        "rubric_version": version.semver if version else "",
        "role_level": (report.get("rubric") or {}).get("role_level"),
        "final": run.final_score,
        "coverage": run.coverage,
        "published": bool(score.get("published", run.final_score is not None)),
        "cap_applied": bool(score.get("cap_applied", False)),
        "judge": progress.judge_signature(report.get("models"), report.get("prompt_versions")),
        "transcript_revision": transcript.revision if transcript else None,
        "error_code": run.error_code,
        "error_message": RUN_ERRORS.get(run.error_code, "Scoring did not finish.")
        if run.error_code
        else None,
        "invalidated_reason": run.invalidated_reason,
        "dispute_id": run.dispute_id,
    }


def run_history(db: Session, attempt: Attempt) -> list[dict[str, Any]]:
    """Every scoring of this answer, newest first."""
    current = latest_run(db, attempt.id)
    runs = db.scalars(
        select(EvaluationRun)
        .where(EvaluationRun.attempt_id == attempt.id)
        .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id)
    )
    return [run_summary(db, run, current.id if current else None) for run in runs]


def evaluation_detail(db: Session, run: EvaluationRun) -> dict[str, Any]:
    current = latest_run(db, run.attempt_id)
    row = db.scalar(select(Report).where(Report.run_id == run.id))
    return {
        **run_summary(db, run, current.id if current else None),
        "report": dict(row.content_json) if row else None,
    }


def rescore_versions(db: Session, rubric_id: str, active: str) -> list[dict[str, Any]]:
    """The stored versions of a rubric an answer can be scored again with."""
    out = []
    for row in studio.stored_versions(db, rubric_id):
        if studio.usable_for_scoring(db, rubric_id, row.semver) is None:
            continue
        out.append({"version": row.semver, "status": row.status, "active": row.semver == active})
    return out


# --- Disputes -----------------------------------------------------------------------------


def dispute_view(db: Session, d: ScoreDispute) -> dict[str, Any]:
    return {
        "id": d.id,
        "attempt_id": d.attempt_id,
        "run_id": d.run_id,
        "criterion_id": d.criterion_id,
        "reason": d.reason,
        "status": d.status,
        "error_code": d.error_code,
        "error_message": RUN_ERRORS.get(d.error_code, "Scoring did not finish.") if d.error_code else None,
        "resolution_run_id": d.resolution_run_id,
        "outcome": dict(d.outcome_json) if d.status == "rescored" and d.outcome_json else None,
        "created_at": _aware(d.created_at),
        "resolved_at": _aware(d.resolved_at),
    }


def disputes_for(db: Session, attempt_id: str) -> list[ScoreDispute]:
    return list(
        db.scalars(
            select(ScoreDispute)
            .where(ScoreDispute.attempt_id == attempt_id)
            .order_by(ScoreDispute.created_at.desc(), ScoreDispute.id)
        )
    )


def open_dispute(
    db: Session, attempt: Attempt, run_id: str, criterion_id: str | None, reason: str
) -> tuple[ScoreDispute, str]:
    """Record the user's objection and put the answer back in line for scoring.

    Returns the dispute and the rubric version to score with: the one the disputed
    result used, so the two results differ only by the second look.
    """
    text = " ".join(reason.split())
    if not MIN_REASON <= len(text) <= MAX_REASON:
        raise ScoringError(
            422, "invalid_reason", f"Say what you disagree with in {MIN_REASON} to {MAX_REASON} characters."
        )
    if attempt.status != "EVALUATED":
        raise ScoringError(409, "attempt_busy", "This answer cannot be scored again right now.")
    run = latest_run(db, attempt.id)
    if run is None or run.id != run_id:
        raise ScoringError(409, "not_current", "Only the current result of an answer can be questioned.")
    used = db.scalar(
        select(func.count()).select_from(ScoreDispute).where(ScoreDispute.attempt_id == attempt.id)
    )
    if (used or 0) >= MAX_DISPUTES:
        raise ScoringError(
            409,
            "dispute_limit",
            f"An answer can be questioned {MAX_DISPUTES} times. Record it again instead.",
        )
    if criterion_id is not None:
        known = db.scalar(
            select(func.count())
            .select_from(CriterionResult)
            .where(CriterionResult.run_id == run.id, CriterionResult.criterion_id == criterion_id)
        )
        if not known:
            raise ScoringError(422, "unknown_criterion", "That criterion is not part of this result.")
    version = db.get(RubricVersion, run.rubric_version_id)
    assert version is not None  # the run's foreign key restricts deleting it
    dispute = ScoreDispute(attempt_id=attempt.id, run_id=run.id, criterion_id=criterion_id, reason=text)
    db.add(dispute)
    db.flush()
    attempt.status = state.check("attempt", attempt.status, "EVALUATING")
    attempt.error_code = None
    audit.record(
        db,
        "dispute.opened",
        "attempt",
        attempt.id,
        dispute_id=dispute.id,
        run_id=run.id,
        criterion=criterion_id,
    )
    return dispute, version.semver


def retry_dispute(db: Session, dispute: ScoreDispute, attempt: Attempt) -> str:
    """Try a dispute's scoring again after it failed. Returns the rubric version to use."""
    if dispute.status != "failed":
        raise ScoringError(409, "not_failed", "Only a scoring that failed can be tried again.")
    if attempt.status not in ("TRANSCRIBED", "EVALUATED"):
        raise ScoringError(409, "attempt_busy", "This answer cannot be scored again right now.")
    run = db.get(EvaluationRun, dispute.run_id)
    version = db.get(RubricVersion, run.rubric_version_id) if run else None
    if version is None:
        raise ScoringError(409, "not_current", "The result this was about is gone.")
    dispute.status, dispute.error_code, dispute.resolved_at = "open", None, None
    attempt.status = state.check("attempt", attempt.status, "EVALUATING")
    attempt.error_code = None
    return version.semver
