"""The calibration runner (spec 15 Phase 3, 16).

Puts the synthetic cases in ``config/calibration.json`` through the same judges,
evidence checks and scoring as a practice answer, several times each, and stores what
it measured: scores, statuses and counts. It stores no model text and none of the
user's answers. Nothing here writes an evaluation run, a report or progress.

In mock mode the judges are fixtures, so a run only shows that the harness works; it
is labelled sample data. With real judges every pass uses the Claude plan, so a run
is started only with an explicit confirmation, goes through the same usage guard as
everything else, and stops when a cap is reached.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio.transcript import Segment
from app.db.models import CalibrationRun
from app.domain.calibration import (
    DEFAULT_REPEATS,
    CalibrationCase,
    Dataset,
    case_measures,
    load_dataset,
    summarize,
)
from app.domain.scoring import InputMode
from app.questions import SeedQuestion, question_bank
from app.rubrics.registry import RubricDefinition, definition_hash
from app.services import audit
from app.services import rubrics as studio
from app.services.context import AppContext
from app.services.evaluation import EvaluationInput, EvaluationOutcome, evaluate, split_criteria
from app.settings import REPO_ROOT

log = logging.getLogger("articulaite.calibration")
CASES_PATH = REPO_ROOT / "config" / "calibration.json"
MAX_REPEATS = 5
ACTIVE = ("queued", "running")
STOP_CODES = frozenset({"usage_cap", "plan_usage_limited"})
# Label and unit for the delivery measurements a spoken case may carry (app/audio/metrics).
METRIC_LABELS: dict[str, tuple[str, str]] = {
    "response_duration": ("Response duration", "s"),
    "speech_span": ("Speech span", "s"),
    "speech_active": ("Speech-active time", "s"),
    "gross_wpm": ("Pace (gross)", "words/min"),
    "articulation_rate": ("Articulation rate", "words/min"),
    "filler_rate": ("Filler rate", "% of words"),
    "filler_count": ("Fillers", "count"),
    "pause_count": ("Pauses", "count"),
    "pause_longest": ("Longest pause", "s"),
    "pause_median": ("Median pause", "s"),
    "pause_ratio": ("Pause ratio", "ratio"),
    "pitch_range": ("Pitch variation", "semitones"),
}


class CalibrationError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


@lru_cache
def dataset() -> Dataset:
    return load_dataset(CASES_PATH)


def _question(case: CalibrationCase) -> SeedQuestion | None:
    if case.question_id is None:
        return None
    matches = [q for q in question_bank() if q.id == case.question_id]
    return max(matches, key=lambda q: tuple(int(n) for n in q.version.split("."))) if matches else None


def problems(data: Dataset, rubrics: dict[str, RubricDefinition]) -> list[str]:
    """Cases that cannot run against these rubrics and this question bank."""
    out: list[str] = []
    for case in data.cases:
        rubric = rubrics.get(case.rubric_id)
        if rubric is None:
            out.append(f"{case.id}: unknown rubric {case.rubric_id}")
            continue
        unknown = sorted(set(case.expected.criteria) - {c.id for c in rubric.criteria})
        if unknown:
            out.append(f"{case.id}: expected scores for unknown criteria {', '.join(unknown)}")
        unknown_metrics = sorted(set(case.metrics) - set(METRIC_LABELS))
        if unknown_metrics:
            out.append(f"{case.id}: unknown measurements {', '.join(unknown_metrics)}")
        if case.question_id is not None:
            question = _question(case)
            if question is None:
                out.append(f"{case.id}: unknown question {case.question_id}")
            elif question.rubric_id != case.rubric_id:
                out.append(f"{case.id}: question {case.question_id} is judged with another rubric")
    return out


def build_input(case: CalibrationCase, rubric: RubricDefinition) -> EvaluationInput:
    question = _question(case)
    if question is not None:
        text, objectives = question.body, list(question.objectives)
    else:
        assert case.question is not None
        text, objectives = case.question.text, list(case.question.objectives)
    segments = [
        Segment(id=f"seg-{i}", start_ms=None, end_ms=None, text=s, edited=i in case.edited)
        for i, s in enumerate(case.segments)
    ]
    metrics: dict[str, Any] | None = None
    if case.input_mode == "voice":
        metrics = {
            key: {
                "label": METRIC_LABELS[key][0],
                "value": value,
                "unit": METRIC_LABELS[key][1],
                "reason": None if value is not None else "not measurable in this recording",
            }
            for key, value in case.metrics.items()
        }
    return EvaluationInput(
        session_id=None,
        question_text=text,
        objectives=objectives,
        answer_key=question.answer_key if question else None,
        key_verified=bool(question and question.status == "verified"),
        rubric=rubric,
        segments=segments,
        input_mode=InputMode(case.input_mode),
        metrics=metrics,
        low_evidence=list(case.low_evidence),
        presentation=dict(case.presentation) if case.presentation else None,
        guard_figures=case.check_coach,
    )


def calls_for(case: CalibrationCase, rubric: RubricDefinition) -> int:
    """Model calls one pass of a case makes: one per judge, plus the coach when checked."""
    return len(split_criteria(rubric, InputMode(case.input_mode))) + (1 if case.check_coach else 0)


def pass_result(inp: EvaluationInput, out: EvaluationOutcome, coached: bool) -> dict[str, Any]:
    """What one pass of one case is reduced to: numbers, statuses and counts only."""
    valid = sum(len(j.evidence) for j in out.judgments.values())
    rejected = sum(j.rejected_evidence for j in out.judgments.values())
    s = out.score
    return {
        "ok": not out.failed,
        "error_code": out.error_code,
        "is_fixture": out.is_fixture,
        "final": s.final_score,
        "raw": s.raw_score,
        "coverage": s.coverage,
        "published": s.overall_published,
        "criteria": {
            c.criterion_id: {
                "score": c.score,
                "status": c.status.value if c.status else "not_judged",
                "applicable": c.applicable,
            }
            for c in s.criteria
            if c.applicable
        },
        "critical_errors": len(out.critical_errors),
        "confirmed_errors": sum(1 for e in out.critical_errors if e.error.grounded),
        "judges": out.judges_asked,
        "judges_usable": out.judges_usable,
        "evidence_offered": valid + rejected,
        "evidence_valid": valid,
        "scores_refused": sum(1 for j in out.judgments.values() if j.downgraded),
        "figures_made_up": out.figures_replaced if coached and out.coach is not None else None,
        "judge": ";".join(
            f"{role}={out.models.get(role) or ''}/{out.prompt_versions.get(role) or ''}"
            for role in sorted(out.prompt_versions)
        ),
    }


# --- Runs ---------------------------------------------------------------------------------


def _aware(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def _rubric_for(db: Session, ctx: AppContext, rubric_id: str, semver: str | None) -> RubricDefinition | None:
    """The definition a run scores with: the version in use, or any stored version of the
    rubric by number, a draft included (a draft can be tried here before it is published)."""
    active = ctx.rubrics.get(rubric_id)
    if semver is None or (active is not None and active.version == semver):
        return active
    row = studio.stored_version(db, rubric_id, semver)
    if row is not None:
        return studio.definition_of(row)
    seed = ctx.seed_rubrics.get(rubric_id)
    return seed if seed is not None and seed.version == semver else None


def plan(
    db: Session,
    ctx: AppContext,
    *,
    repeats: int,
    case_ids: list[str] | None,
    rubric_id: str | None,
    rubric_version: str | None,
) -> dict[str, Any]:
    """Which cases would run, with which rubric versions, and how many model calls."""
    if not 1 <= repeats <= MAX_REPEATS:
        raise CalibrationError(422, "invalid_repeats", f"Run each case 1 to {MAX_REPEATS} times.")
    data = dataset()
    wanted = set(case_ids) if case_ids else None
    unknown = sorted((wanted or set()) - {c.id for c in data.cases})
    if unknown:
        raise CalibrationError(404, "case_not_found", "A chosen case does not exist.", {"cases": unknown})
    if rubric_version is not None and rubric_id is None:
        raise CalibrationError(422, "rubric_required", "Name the rubric the version belongs to.")
    cases = [
        c
        for c in data.cases
        if (wanted is None or c.id in wanted) and (rubric_id is None or c.rubric_id == rubric_id)
    ]
    if not cases:
        raise CalibrationError(404, "no_cases", "No calibration case matches that choice.")
    versions: dict[str, dict[str, str]] = {}
    calls = 0
    for case in cases:
        rubric = _rubric_for(db, ctx, case.rubric_id, rubric_version if case.rubric_id == rubric_id else None)
        if rubric is None:
            raise CalibrationError(404, "version_not_found", "That rubric version does not exist.")
        versions[case.rubric_id] = {
            "version": rubric.version,
            "status": rubric.status,
            "hash": definition_hash(rubric),
        }
        calls += calls_for(case, rubric) * repeats
    return {
        "dataset_version": data.dataset_version,
        "case_ids": [c.id for c in cases],
        "repeats": repeats,
        "rubrics": versions,
        "model_calls": calls,
        "gateway_mode": ctx.settings.gateway_mode.value,
    }


def active_run(db: Session) -> CalibrationRun | None:
    return db.scalar(select(CalibrationRun).where(CalibrationRun.status.in_(ACTIVE)).limit(1))


def create_run(db: Session, scope: dict[str, Any]) -> CalibrationRun:
    if active_run(db) is not None:
        raise CalibrationError(409, "calibration_running", "A calibration run is already in progress.")
    run = CalibrationRun(
        dataset_version=str(scope["dataset_version"]),
        repeats=int(scope["repeats"]),
        status="queued",
        scope_json=scope,
        summary_json={},
        results_json=[],
    )
    db.add(run)
    db.flush()
    audit.record(
        db,
        "calibration.started",
        "calibration",
        run.id,
        cases=len(scope["case_ids"]),
        repeats=run.repeats,
        model_calls=scope["model_calls"],
        gateway_mode=scope["gateway_mode"],
        dataset_version=run.dataset_version,
    )
    return run


def request_cancel(db: Session, run: CalibrationRun) -> None:
    if run.status not in ACTIVE:
        raise CalibrationError(409, "not_running", "This run has already ended.")
    run.cancel_requested = True


def recover(db: Session) -> int:
    """Called at startup: a run the last process left unfinished is closed, keeping what it measured."""
    n = 0
    for run in db.scalars(select(CalibrationRun).where(CalibrationRun.status.in_(ACTIVE))):
        run.status, run.error_code, run.finished_at = "stopped", "interrupted", datetime.now(UTC)
        n += 1
    return n


def _finish(
    ctx: AppContext, run_id: str, status: str, error: str | None, results: list[dict[str, Any]]
) -> None:
    with ctx.factory() as db, db.begin():
        run = db.get(CalibrationRun, run_id)
        if run is None:
            return
        run.status, run.error_code, run.finished_at = status, error, datetime.now(UTC)
        run.results_json = results
        run.summary_json = summarize(results, run.repeats) if results else {}
        run.is_fixture = any(p.get("is_fixture") for case in results for p in case["repeats"])
        audit.record(
            db,
            "calibration.finished",
            "calibration",
            run.id,
            status=status,
            error=error,
            cases_done=len(results),
            sample=run.is_fixture,
        )


def _cancelled(ctx: AppContext, run_id: str) -> bool:
    with ctx.factory() as db:
        run = db.get(CalibrationRun, run_id)
        return run is None or run.cancel_requested


async def execute(ctx: AppContext, run_id: str) -> None:
    """Run a queued calibration to its end. Safe to call once per run."""
    with ctx.factory() as db, db.begin():
        run = db.get(CalibrationRun, run_id)
        if run is None or run.status != "queued":
            return
        run.status = "running"
        scope = dict(run.scope_json)
        repeats = run.repeats
        chosen = {rid: str(v["version"]) for rid, v in dict(scope.get("rubrics") or {}).items()}
        rubrics = {rid: _rubric_for(db, ctx, rid, semver) for rid, semver in chosen.items()}
    by_id = {c.id: c for c in dataset().cases}
    results: list[dict[str, Any]] = []
    try:
        for case_id in scope.get("case_ids", []):
            case, rubric = by_id.get(case_id), None
            if case is not None:
                rubric = rubrics.get(case.rubric_id)
            if case is None or rubric is None:
                continue  # the case or its rubric version went away after the run was planned
            inp = build_input(case, rubric)
            passes: list[dict[str, Any]] = []
            stop: str | None = None
            for _ in range(repeats):
                if _cancelled(ctx, run_id):
                    stop = "cancelled"
                    break
                out = await evaluate(ctx.runner, inp, with_coach=case.check_coach)
                passes.append(pass_result(inp, out, case.check_coach))
                if out.error_code in STOP_CODES:
                    stop = out.error_code
                    break
            if passes:
                results.append(
                    {
                        "case_id": case.id,
                        "kind": case.kind,
                        "title": case.title,
                        "rubric_id": case.rubric_id,
                        "rubric_version": rubric.version,
                        "input_mode": case.input_mode,
                        "expected_review": case.expected.review,
                        "must_not_pass": case.expected.must_not_pass,
                        "repeats": passes,
                        "measures": case_measures(case, passes),
                    }
                )
            if stop is not None:
                _finish(ctx, run_id, "stopped", stop, results)
                return
            with ctx.factory() as db, db.begin():  # progress the screen can show while it runs
                row = db.get(CalibrationRun, run_id)
                if row is not None:
                    row.results_json = list(results)
    except Exception as exc:  # noqa: BLE001 - recorded on the run; the type name only, never content
        log.error("calibration run %s failed: %s", run_id, type(exc).__name__)
        _finish(ctx, run_id, "failed", "calibration_error", results)
        return
    _finish(ctx, run_id, "completed", None, results)


def run_view(run: CalibrationRun, *, with_results: bool = True) -> dict[str, Any]:
    scope = dict(run.scope_json or {})
    results = list(run.results_json or [])
    return {
        "id": run.id,
        "status": run.status,
        "error_code": run.error_code,
        "is_fixture": run.is_fixture,
        "dataset_version": run.dataset_version,
        "repeats": run.repeats,
        "cases_planned": len(scope.get("case_ids", [])),
        "cases_done": len(results),
        "model_calls": int(scope.get("model_calls") or 0),
        "gateway_mode": str(scope.get("gateway_mode") or ""),
        "rubrics": dict(scope.get("rubrics") or {}),
        "cancel_requested": run.cancel_requested,
        "created_at": _aware(run.created_at),
        "finished_at": _aware(run.finished_at),
        "summary": dict(run.summary_json) if run.summary_json else None,
        "results": results if with_results else [],
    }


def recent_runs(db: Session, limit: int = 10) -> list[CalibrationRun]:
    return list(
        db.scalars(
            select(CalibrationRun).order_by(CalibrationRun.created_at.desc(), CalibrationRun.id).limit(limit)
        )
    )


def default_repeats() -> int:
    return DEFAULT_REPEATS
