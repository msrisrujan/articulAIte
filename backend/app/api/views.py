"""Response models for the practice API. Storage paths and keys never appear here."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audio.stt import FIXTURE_PROVIDER
from app.db.models import (
    Attempt,
    AudioAsset,
    EvaluationRun,
    MetricRun,
    PracticeSession,
    Report,
    SessionEvent,
    Transcript,
    Turn,
)
from app.domain.delivery import MIN_USUAL
from app.modes import MODES
from app.personas import persona_label
from app.services import practice
from app.services.context import AppContext
from app.services.delivery import usual_for
from app.services.library import active_seconds, aware

ERROR_MESSAGES = {
    "invalid_media": "The file could not be read as audio or video.",
    "no_audio": "The file has no audio track.",
    "too_long": "Recordings are limited to 20 minutes per answer.",
    "too_large": "Recording is larger than 100 MB.",
    "normalize_failed": "The recording could not be converted for analysis.",
    "no_speech": "No speech was recognized in the recording.",
    "stt_not_ready": "The speech model is not downloaded yet. Run `make models`, then record again.",
    "missing_audio": "The recording could not be found.",
    "processing_error": "Processing failed unexpectedly. Try recording again.",
    "usage_cap": "The usage cap for this session or day was reached, so the answer was not evaluated.",
    "plan_usage_limited": "Your Claude plan usage limit was reached. Evaluate again after it resets.",
    "judges_unavailable": "The judges did not return a usable result. Try evaluating again.",
    "evaluation_error": "Evaluation failed unexpectedly. Try evaluating again.",
    "rubric_unavailable": "The rubric version this was to be scored with no longer exists.",
}


class PersonaOption(BaseModel):
    id: str
    label: str


class ModeView(BaseModel):
    id: str
    label: str
    summary: str
    persona_label: str
    personas: list[PersonaOption]  # the default interviewer first, then the alternatives
    presentation: bool  # the user supplies what they present; there is no question bank
    default_minutes: int
    delayed_feedback: bool  # feedback is always held until the session is finished
    feedback_choice: bool  # the user may choose feedback at the end
    answer_seconds: list[int]
    follow_ups: bool
    topics: list[str]
    question_count: int


class QuestionView(BaseModel):
    id: str
    version: str
    mode: str
    topic: str
    domain: str
    tags: list[str]
    difficulty: int
    status: str  # draft | verified (the answer key)
    basis: str  # conceptual | sourced
    answer_seconds: int | None
    body: str
    role_level: str  # the level the question's own wording is written for
    role_variants: list[str]  # other levels the question has its own wording for


class RoleLevelView(BaseModel):
    level: str
    questions: int  # questions with their own wording for this level
    rubrics: list[str]  # rubrics in use with their own weights for this level


class TopicView(BaseModel):
    id: str
    name: str


class DomainView(BaseModel):
    id: str
    name: str
    kind: str  # technical | leadership | behavioral
    topics: list[TopicView]


class AudioView(BaseModel):
    id: str
    duration_ms: int | None
    url: str | None  # normalized playback; null until processing finishes or after deletion
    deleted: bool


class TranscriptView(BaseModel):
    id: str
    revision: int
    origin: str
    text: str
    segments: list[dict[str, Any]]


class UsualValue(BaseModel):
    median: float
    count: int  # earlier spoken answers behind the median


class MetricsView(BaseModel):
    version: str
    metrics: dict[str, Any]
    quality: dict[str, Any]
    low_evidence: list[str]
    speech_intervals: list[list[int]]
    # Your own median per measure over earlier spoken answers (a personal baseline, never a
    # population norm). A measure is missing until ``usual_min_answers`` earlier answers have it.
    usual: dict[str, UsualValue]
    usual_min_answers: int


class EvaluationView(BaseModel):
    run_id: str
    status: str
    is_fixture: bool
    transcript_id: str | None
    error_code: str | None
    # Set when a source this feedback cited was deleted; it no longer counts toward progress.
    invalidated_reason: str | None
    report: dict[str, Any] | None


class QuickScoreView(BaseModel):
    published: bool
    final: float | None  # None unless the overall score is published
    band: str | None
    readiness: str | None
    cap_applied: bool
    assessed_count: int
    applicable_count: int


class QuickFixView(BaseModel):
    criterion_id: str
    name: str
    score: int | None  # None: a required criterion with no evidence in the answer
    status: str
    next_step: str  # the judge's own "next time" line, or the first thing it found missing
    gap: str | None


class QuickKeepView(BaseModel):
    criterion_id: str
    name: str
    score: int
    quote: str | None  # a quote the app verified in the answer


class QuickFeedbackView(BaseModel):
    """The main fixes, picked by code from the judges' verified judgments (app.domain.quick)."""

    run_id: str
    is_fixture: bool
    pending: bool  # the judges are done and the full report is still being written
    score: QuickScoreView
    fixes: list[QuickFixView]
    keep: QuickKeepView | None


def _quick(run_id: str, data: Any, *, pending: bool) -> QuickFeedbackView | None:
    if not isinstance(data, dict):
        return None
    try:
        return QuickFeedbackView.model_validate({**data, "run_id": run_id, "pending": pending})
    except ValueError:
        return None  # an older or damaged record: the full report still stands


class AttemptView(BaseModel):
    id: str
    turn_id: str
    input_mode: str
    status: str
    error_code: str | None
    error_message: str | None
    audio: AudioView | None
    transcript: TranscriptView | None
    transcript_revisions: int
    metrics: MetricsView | None
    evaluation: EvaluationView | None
    evaluation_is_stale: bool  # the transcript was corrected after the last evaluation
    # Quick feedback: from the run being written while the coach works, else from the latest
    # report. Never set while the session holds its feedback for the end.
    quick: QuickFeedbackView | None
    awaiting_end: bool  # saved in a feedback-at-the-end session; evaluated when it finishes
    sample_transcript: bool  # transcript came from the test speech provider, not the recording


class AttemptSummary(BaseModel):
    id: str
    input_mode: str
    status: str
    final_score: float | None
    coverage: float | None


class TurnView(BaseModel):
    id: str
    ordinal: int
    status: str
    question_text: str
    objectives: list[str]
    question_id: str | None
    kind: str  # seed | follow_up | generated | presentation
    is_follow_up: bool
    persona_label: str  # who asks this question
    answer_seconds: int | None  # how long this answer is meant to take, when stated
    difficulty: int
    rubric_id: str | None
    role_level: str | None  # the role level whose wording was asked; null for the question's own
    active_attempt_id: str | None
    attempts: list[AttemptSummary]


class UsageView(BaseModel):
    session_used_usd_estimate: float
    session_cap_usd_estimate: float
    day_used_usd_estimate: float
    day_cap_usd_estimate: float


class PresentationView(BaseModel):
    title: str
    purpose: str
    audience: str
    outline: str
    has_slide_text: bool
    target_seconds: int


class SessionView(BaseModel):
    id: str
    mode: str
    mode_label: str
    persona_label: str
    plan_id: str | None  # the interview plan this session follows, if any
    presentation: PresentationView | None
    status: str
    difficulty: int
    topic: str | None
    role_level: str  # the role level practised at; "" when none was chosen
    gateway_mode: str
    feedback_policy: str  # immediate | end
    feedback_deferred: bool  # true while feedback is being held until the session is finished
    answer_seconds: int | None  # expected answer length, when the mode has one
    duration_target_s: int  # a soft coaching limit, never enforced
    active_seconds: int  # time practising, not counting paused stretches
    created_at: str
    ended_at: str | None
    turns: list[TurnView]
    usage: UsageView
    questions_remaining: int
    follow_up_available: bool
    next_kind: str | None  # what "next question" will ask: new | follow_up | null (nothing left)
    last_event_sequence: int  # pass as ?after= to the events stream to get only newer events


def attempt_view(db: Session, attempt: Attempt) -> AttemptView:
    audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt.id))
    transcript = (
        db.get(Transcript, attempt.selected_transcript_id) if attempt.selected_transcript_id else None
    )
    revisions = len(db.scalars(select(Transcript.id).where(Transcript.attempt_id == attempt.id)).all())
    mrun = db.scalar(select(MetricRun).where(MetricRun.audio_id == audio.id)) if audio else None
    run = db.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.attempt_id == attempt.id, EvaluationRun.status == "completed")
        .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id)
        .limit(1)
    )
    report = db.scalar(select(Report).where(Report.run_id == run.id)) if run else None
    quality = dict(mrun.quality_json) if mrun else {}
    turn = db.get(Turn, attempt.turn_id)
    session = db.get(PracticeSession, turn.session_id) if turn else None
    deferred = bool(session and practice.feedback_deferred(session))
    sample = (quality.get("stt") or {}).get("provider") == FIXTURE_PROVIDER
    if deferred:
        mrun = None  # delivery measurements are part of the feedback held until the end
    quick: QuickFeedbackView | None = None
    if not deferred:
        if attempt.status == "EVALUATING":
            live = db.scalar(
                select(EvaluationRun)
                .where(EvaluationRun.attempt_id == attempt.id, EvaluationRun.status == "running")
                .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id)
                .limit(1)
            )
            if live is not None:
                quick = _quick(live.id, live.quick_json, pending=True)
        if quick is None and run is not None and report is not None:
            quick = _quick(run.id, report.content_json.get("quick"), pending=False)
    return AttemptView(
        id=attempt.id,
        turn_id=attempt.turn_id,
        input_mode=attempt.input_mode,
        status=attempt.status,
        error_code=attempt.error_code,
        error_message=ERROR_MESSAGES.get(attempt.error_code, "Something went wrong.")
        if attempt.error_code
        else None,
        audio=AudioView(
            id=audio.id,
            duration_ms=audio.duration_ms,
            url=f"/api/v1/audio/{audio.id}" if audio.normalized_key else None,
            deleted=audio.retention_state == "deleted",
        )
        if audio
        else None,
        transcript=TranscriptView(
            id=transcript.id,
            revision=transcript.revision,
            origin=transcript.origin,
            text=transcript.text,
            segments=list(transcript.segments_json),
        )
        if transcript
        else None,
        transcript_revisions=revisions,
        metrics=MetricsView(
            version=mrun.algorithm_version,
            metrics=dict(mrun.values_json),
            low_evidence=list(quality.pop("low_evidence", [])),
            speech_intervals=list(quality.pop("speech_intervals", [])),
            quality=quality,
            usual={k: UsualValue.model_validate(v) for k, v in usual_for(db, attempt, mrun).items()},
            usual_min_answers=MIN_USUAL,
        )
        if mrun
        else None,
        evaluation=EvaluationView(
            run_id=run.id,
            status=run.status,
            is_fixture=run.is_fixture,
            transcript_id=run.transcript_id,
            error_code=run.error_code,
            invalidated_reason=run.invalidated_reason,
            report=dict(report.content_json) if report else None,
        )
        if run
        else None,
        evaluation_is_stale=bool(run and transcript and run.transcript_id != transcript.id),
        quick=quick,
        awaiting_end=deferred and attempt.status == "TRANSCRIBED" and not attempt.error_code,
        sample_transcript=sample,
    )


def session_view(ctx: AppContext, db: Session, session: PracticeSession) -> SessionView:
    turns = practice.session_turns(db, session.id)
    deferred = practice.feedback_deferred(session)
    views: list[TurnView] = []
    for t in turns:
        attempts = db.scalars(
            select(Attempt).where(Attempt.turn_id == t.id).order_by(Attempt.created_at)
        ).all()
        summaries: list[AttemptSummary] = []
        for a in attempts:
            run = db.scalar(
                select(EvaluationRun)
                .where(EvaluationRun.attempt_id == a.id, EvaluationRun.status == "completed")
                .order_by(EvaluationRun.created_at.desc())
                .limit(1)
            )
            summaries.append(
                AttemptSummary(
                    id=a.id,
                    input_mode=a.input_mode,
                    status=a.status,
                    final_score=run.final_score if run else None,
                    coverage=run.coverage if run else None,
                )
            )
        views.append(
            TurnView(
                id=t.id,
                ordinal=t.ordinal,
                status=t.status,
                question_text=t.question_text,
                # What a strong answer covers is a hint, so it is held back with the feedback.
                objectives=[] if deferred else list(t.question_objectives_json),
                question_id=t.question_id,
                kind=t.kind,
                is_follow_up=t.kind == "follow_up",
                persona_label=persona_label(t.persona),
                answer_seconds=practice.turn_answer_seconds(session, t),
                difficulty=t.difficulty,
                rubric_id=t.rubric_id,
                role_level=t.role_level,
                active_attempt_id=t.active_attempt_id,
                attempts=summaries,
            )
        )
    session_used, day_used = ctx.ledger.used(session.id)
    spec = MODES.get(session.mode)
    blueprint = session.blueprint_json or {}
    setup = blueprint.get("presentation")
    return SessionView(
        id=session.id,
        mode=session.mode,
        mode_label=spec.label if spec else session.mode,
        persona_label=persona_label(session.persona),
        plan_id=session.plan_id,
        presentation=PresentationView(
            title=str(setup.get("title", "")),
            purpose=str(setup.get("purpose", "")),
            audience=str(setup.get("audience", "")),
            outline=str(setup.get("outline", "")),
            has_slide_text=bool(setup.get("slide_text")),
            target_seconds=int(setup.get("target_seconds") or 0),
        )
        if isinstance(setup, dict)
        else None,
        status=session.status,
        difficulty=session.difficulty,
        topic=blueprint.get("topic"),
        role_level=practice.session_role_level(session),
        gateway_mode=ctx.settings.gateway_mode.value,
        feedback_policy=session.feedback_policy,
        feedback_deferred=deferred,
        answer_seconds=blueprint.get("answer_seconds"),
        duration_target_s=session.duration_target_s,
        active_seconds=active_seconds(db, session),
        created_at=aware(session.created_at).isoformat(),
        ended_at=aware(session.ended_at).isoformat() if session.ended_at else None,
        turns=views,
        usage=UsageView(
            session_used_usd_estimate=round(session_used, 4),
            session_cap_usd_estimate=session.usage_cap_usd or ctx.settings.session_usage_cap_usd,
            day_used_usd_estimate=round(day_used, 4),
            day_cap_usd_estimate=ctx.settings.daily_usage_cap_usd,
        ),
        questions_remaining=practice.questions_remaining(db, session),
        follow_up_available=session.status == "ACTIVE" and practice.follow_up_available(session, turns),
        next_kind=practice.next_kind(db, session, turns),
        last_event_sequence=db.scalar(
            select(func.max(SessionEvent.sequence)).where(SessionEvent.session_id == session.id)
        )
        or 0,
    )
