"""SQLite schema v1 (spec section 10).

Conventions: UUID string primary keys, UTC timestamps, JSON columns for structured
payloads, large binaries outside the database (``storage_key`` only), explicit unique
constraints from the spec, and cascading deletes for derived user data.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


def _pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


def _fk(target: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> Mapped[Any]:
    return mapped_column(String(36), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True)


# --- Profile and career ----------------------------------------------------------


class Profile(Base):
    __tablename__ = "profile"
    id: Mapped[str] = _pk()
    display_name: Mapped[str] = mapped_column(String(200), default="")
    target_roles_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    interests_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    goals_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # Consent: confirmed facts may be sent to the coach model. Off until the user turns it on.
    share_with_coach: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CareerFact(Base):
    __tablename__ = "career_fact"
    id: Mapped[str] = _pk()
    profile_id: Mapped[str] = _fk("profile.id")
    statement: Mapped[str] = mapped_column(Text)
    source_id: Mapped[str | None] = _fk("source.id", nullable=True, ondelete="SET NULL")
    verification_status: Mapped[str] = mapped_column(String(20), default="draft")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("verification_status IN ('draft','confirmed','rejected')", name="ck_fact_status"),
    )


class Story(Base):
    __tablename__ = "story"
    id: Mapped[str] = _pk()
    profile_id: Mapped[str] = _fk("profile.id")
    title: Mapped[str] = mapped_column(String(300))
    situation: Mapped[str] = mapped_column(Text, default="")
    task: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[str] = mapped_column(Text, default="")
    fact_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    tags_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    revision: Mapped[int] = mapped_column(Integer, default=1)


# --- Question bank -----------------------------------------------------------------


class Topic(Base):
    __tablename__ = "topic"
    id: Mapped[str] = _pk()
    parent_id: Mapped[str | None] = _fk("topic.id", nullable=True, ondelete="SET NULL")
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(100))


class Question(Base):
    """Question versions are immutable once used; a new version is a new row."""

    __tablename__ = "question"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[str] = mapped_column(String(20), primary_key=True)
    topic_id: Mapped[str | None] = _fk("topic.id", nullable=True, ondelete="SET NULL")
    body: Mapped[str] = mapped_column(Text)
    difficulty: Mapped[int] = mapped_column(Integer)
    role_level: Mapped[str] = mapped_column(String(50))
    objectives_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    answer_key_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_pack_id: Mapped[str | None] = _fk("source_pack.id", nullable=True, ondelete="SET NULL")
    rubric_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | verified
    __table_args__ = (CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_question_difficulty"),)


class UserTopic(Base):
    """A topic the user added (ADR 0013). Typed by the user, never written by a model.
    An archived topic leaves every list but stays readable for earlier answers."""

    __tablename__ = "user_topic"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20))  # technical | leadership | behavioral
    description: Mapped[str] = mapped_column(Text, default="")
    keywords_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _created()
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        CheckConstraint("kind IN ('technical','leadership','behavioral')", name="ck_user_topic_kind"),
    )


class UserQuestion(Base):
    """A question the user wrote for one of their topics. Never edited once saved: a
    change is a new question, so earlier answers keep the wording they were given."""

    __tablename__ = "user_question"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    topic_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("user_topic.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(Text)
    points_json: Mapped[list[Any]] = mapped_column(JSON, default=list)  # what a strong answer covers
    mistakes_json: Mapped[list[Any]] = mapped_column(JSON, default=list)  # common mistakes, optional
    difficulty: Mapped[int] = mapped_column(Integer, default=3)
    answer_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = _created()
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_user_question_difficulty"),)


# --- Rubrics -----------------------------------------------------------------------


class Rubric(Base):
    __tablename__ = "rubric"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class RubricVersion(Base):
    __tablename__ = "rubric_version"
    id: Mapped[str] = _pk()
    rubric_id: Mapped[str] = _fk("rubric.id")
    semver: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | published
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    hash: Mapped[str] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # seed: comes from config/rubrics.json. studio: cloned and edited in the rubric studio.
    origin: Mapped[str] = mapped_column(String(10), default="seed")
    parent_semver: Mapped[str | None] = mapped_column(String(20))  # the version a draft was cloned from
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("rubric_id", "semver", name="uq_rubric_version"),)


# --- Interview plans ---------------------------------------------------------------------


class InterviewPlan(Base):
    """A pasted job description mapped onto the topic taxonomy, with a question plan.

    ``mapping_json`` holds the competencies (each with a verbatim requirement quote from
    the job description); ``blueprint_json`` holds the ordered question slots.
    """

    __tablename__ = "interview_plan"
    id: Mapped[str] = _pk()
    target_role: Mapped[str] = mapped_column(String(200))
    role_level: Mapped[str] = mapped_column(String(50), default="")
    style: Mapped[str] = mapped_column(String(20), default="standard")  # standard | panel
    minutes: Mapped[int] = mapped_column(Integer, default=45)
    difficulty: Mapped[int] = mapped_column(Integer, default=3)
    jd_text: Mapped[str] = mapped_column(Text)
    jd_sha256: Mapped[str] = mapped_column(String(64))
    mapper: Mapped[str] = mapped_column(String(20), default="keywords")  # keywords | model
    is_fixture: Mapped[bool] = mapped_column(Boolean, default=False)
    mapping_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    blueprint_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    notes_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _created()


# --- Sessions, turns, attempts ---------------------------------------------------------


class PracticeSession(Base):
    __tablename__ = "session"
    id: Mapped[str] = _pk()
    mode: Mapped[str] = mapped_column(String(40))
    persona: Mapped[str] = mapped_column(String(60))
    target_role: Mapped[str] = mapped_column(String(200), default="")
    difficulty: Mapped[int] = mapped_column(Integer, default=3)
    duration_target_s: Mapped[int] = mapped_column(Integer, default=900)
    feedback_policy: Mapped[str] = mapped_column(String(20), default="immediate")
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")
    rubric_version_id: Mapped[str | None] = _fk("rubric_version.id", nullable=True, ondelete="SET NULL")
    blueprint_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sdk_session_id: Mapped[str | None] = mapped_column(String(64))
    usage_cap_usd: Mapped[float | None] = mapped_column(Float)
    # Interview plan this session runs. Not a database foreign key: SQLite cannot add one
    # without rebuilding the table, so deleting a plan clears this in application code.
    plan_id: Mapped[str | None] = mapped_column(String(36), index=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _created()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT','READY','ACTIVE','PAUSED','COMPLETED','FAILED','CANCELLED')",
            name="ck_session_status",
        ),
    )
    __mapper_args__ = {"version_id_col": row_version}


class Turn(Base):
    __tablename__ = "turn"
    id: Mapped[str] = _pk()
    session_id: Mapped[str] = _fk("session.id")
    ordinal: Mapped[int] = mapped_column(Integer)
    question_id: Mapped[str | None] = mapped_column(String(64))
    question_version: Mapped[str | None] = mapped_column(String(20))
    question_text: Mapped[str] = mapped_column(Text)
    question_objectives_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="QUESTION_READY")
    persona: Mapped[str] = mapped_column(String(60))
    difficulty: Mapped[int] = mapped_column(Integer)
    active_attempt_id: Mapped[str | None] = mapped_column(String(36))
    rubric_id: Mapped[str | None] = mapped_column(String(64))  # rubric this turn is judged with
    # seed: from the question bank. follow_up / generated: written by the interviewer.
    # presentation: the user's own material.
    kind: Mapped[str] = mapped_column(String(20), default="seed")
    slot_id: Mapped[str | None] = mapped_column(String(40))  # interview-plan slot this turn belongs to
    # The role level whose wording of the question was asked; None for the question's own.
    role_level: Mapped[str | None] = mapped_column(String(50))
    __table_args__ = (UniqueConstraint("session_id", "ordinal", name="uq_turn_ordinal"),)


class Attempt(Base):
    __tablename__ = "attempt"
    id: Mapped[str] = _pk()
    turn_id: Mapped[str] = _fk("turn.id")
    parent_attempt_id: Mapped[str | None] = _fk("attempt.id", nullable=True, ondelete="SET NULL")
    input_mode: Mapped[str] = mapped_column(String(10))  # voice | text
    status: Mapped[str] = mapped_column(String(20), default="RECORDING")
    created_at: Mapped[datetime] = _created()
    selected_transcript_id: Mapped[str | None] = mapped_column(String(36))
    error_code: Mapped[str | None] = mapped_column(String(60))
    __table_args__ = (CheckConstraint("input_mode IN ('voice','text')", name="ck_attempt_mode"),)


# --- Audio, transcripts, metrics, evidence ---------------------------------------------


class AudioAsset(Base):
    __tablename__ = "audio_asset"
    id: Mapped[str] = _pk()
    attempt_id: Mapped[str] = _fk("attempt.id")
    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    normalized_key: Mapped[str | None] = mapped_column(String(80))
    mime: Mapped[str] = mapped_column(String(60))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    bytes: Mapped[int] = mapped_column(Integer)
    retention_state: Mapped[str] = mapped_column(String(20), default="kept")


class Transcript(Base):
    __tablename__ = "transcript"
    id: Mapped[str] = _pk()
    attempt_id: Mapped[str] = _fk("attempt.id")
    revision: Mapped[int] = mapped_column(Integer)
    parent_id: Mapped[str | None] = _fk("transcript.id", nullable=True, ondelete="SET NULL")
    origin: Mapped[str] = mapped_column(String(20))  # asr | user_edit | text_input
    text: Mapped[str] = mapped_column(Text)
    segments_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("attempt_id", "revision", name="uq_transcript_revision"),)


class MetricRun(Base):
    __tablename__ = "metric_run"
    id: Mapped[str] = _pk()
    audio_id: Mapped[str] = _fk("audio_asset.id")
    transcript_id: Mapped[str] = _fk("transcript.id")
    algorithm_version: Mapped[str] = mapped_column(String(20))
    values_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    quality_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[str] = _pk()
    attempt_id: Mapped[str] = _fk("attempt.id")
    kind: Mapped[str] = mapped_column(String(30))
    locator_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    quote: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[str | None] = _fk("source.id", nullable=True, ondelete="SET NULL")
    quality: Mapped[str] = mapped_column(String(10), default="medium")


# --- Evaluation -----------------------------------------------------------------------


class EvaluationRun(Base):
    __tablename__ = "evaluation_run"
    id: Mapped[str] = _pk()
    attempt_id: Mapped[str] = _fk("attempt.id")
    rubric_version_id: Mapped[str] = _fk("rubric_version.id", ondelete="RESTRICT")
    prompt_version: Mapped[str] = mapped_column(String(40))
    model_id: Mapped[str | None] = mapped_column(String(100))
    source_pack_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    is_fixture: Mapped[bool] = mapped_column(Boolean, default=False)
    coverage: Mapped[float | None] = mapped_column(Float)
    raw_score: Mapped[float | None] = mapped_column(Float)
    final_score: Mapped[float | None] = mapped_column(Float)
    cap_reason: Mapped[str | None] = mapped_column(Text)
    transcript_id: Mapped[str | None] = _fk("transcript.id", nullable=True, ondelete="SET NULL")
    error_code: Mapped[str | None] = mapped_column(String(60))
    # Set when something this run relied on is gone (a deleted source). The run stays
    # readable but is left out of progress and readiness until the answer is scored again.
    invalidated_reason: Mapped[str | None] = mapped_column(String(40))
    # Why this run exists: first (the first evaluation of the answer), again (scored again on
    # request), rubric (scored again with a chosen rubric version) or dispute.
    trigger: Mapped[str] = mapped_column(String(20), default="first")
    dispute_id: Mapped[str | None] = mapped_column(String(36))  # the dispute this run answers
    # Quick feedback (app.domain.quick), written once when the judges finish and before the
    # coach runs, so the answer's main fixes can be shown while the full report is written.
    quick_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created()


class ScoreDispute(Base):
    """The user's objection to a score, and the rescoring it led to. The disputed run is
    never changed: the rescoring is a new run on the same answer (spec 7.3)."""

    __tablename__ = "score_dispute"
    id: Mapped[str] = _pk()
    attempt_id: Mapped[str] = _fk("attempt.id")
    run_id: Mapped[str] = _fk("evaluation_run.id")  # the result that was disputed
    criterion_id: Mapped[str | None] = mapped_column(String(64))  # None: the result as a whole
    reason: Mapped[str] = mapped_column(Text)  # typed by the user
    status: Mapped[str] = mapped_column(String(20), default="open")
    resolution_run_id: Mapped[str | None] = mapped_column(String(36))
    outcome_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("status IN ('open','rescored','failed')", name="ck_dispute_status"),)


class CriterionResult(Base):
    __tablename__ = "criterion_result"
    id: Mapped[str] = _pk()
    run_id: Mapped[str] = _fk("evaluation_run.id")
    criterion_id: Mapped[str] = mapped_column(String(64))
    score: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    rationale: Mapped[str] = mapped_column(Text, default="")
    evidence_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    missing_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    action: Mapped[str] = mapped_column(Text, default="")
    quality: Mapped[str] = mapped_column(String(10), default="medium")
    __table_args__ = (
        UniqueConstraint("run_id", "criterion_id", name="uq_criterion_result"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 10", name="ck_criterion_score"),
    )


class ClaimCheck(Base):
    __tablename__ = "claim_check"
    id: Mapped[str] = _pk()
    run_id: Mapped[str] = _fk("evaluation_run.id")
    claim: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(20))
    source_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    evidence_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    __table_args__ = (
        CheckConstraint("verdict IN ('supported','contradicted','unverified')", name="ck_claim_verdict"),
    )


class Report(Base):
    __tablename__ = "report"
    id: Mapped[str] = _pk()
    run_id: Mapped[str] = _fk("evaluation_run.id")
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created()


# --- Knowledge -----------------------------------------------------------------------


class Source(Base):
    """An imported document. Only its extracted text is kept (in ``source_chunk``); the
    uploaded file itself is not stored. ``approved_at`` is the user's consent to search
    it and to send bounded excerpts of it to a model."""

    __tablename__ = "source"
    id: Mapped[str] = _pk()
    title: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[str] = mapped_column(String(30))  # txt | md | pdf | docx | pasted
    url: Mapped[str | None] = mapped_column(Text)  # typed by the user; never fetched
    storage_key: Mapped[str | None] = mapped_column(String(80))
    sha256: Mapped[str] = mapped_column(String(64))
    parse_status: Mapped[str] = mapped_column(String(20), default="pending")  # parsed | empty
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    # authoritative: reference material the user trusts for correctness (official docs).
    # user_notes: the user's own notes. Only authoritative sources can confirm an error.
    category: Mapped[str] = mapped_column(String(20), default="user_notes")
    author: Mapped[str] = mapped_column(String(200), default="")
    published: Mapped[str] = mapped_column(String(10), default="")  # date as typed, YYYY-MM-DD
    original_name: Mapped[str] = mapped_column(String(200), default="")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    notes_json: Mapped[list[Any]] = mapped_column(JSON, default=list)


class SourceChunk(Base):
    __tablename__ = "source_chunk"
    id: Mapped[str] = _pk()
    source_id: Mapped[str] = _fk("source.id")
    ordinal: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    locator_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("source_id", "ordinal", name="uq_chunk_ordinal"),)


class SourcePack(Base):
    __tablename__ = "source_pack"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(200))
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    hash: Mapped[str] = mapped_column(String(64))


# --- Planning, jobs, events, usage, settings ---------------------------------------------


class Goal(Base):
    __tablename__ = "goal"
    id: Mapped[str] = _pk()
    criterion_or_topic: Mapped[str] = mapped_column(String(200))
    target: Mapped[str] = mapped_column(String(200))
    priority: Mapped[int] = mapped_column(Integer, default=3)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PracticePlan(Base):
    __tablename__ = "practice_plan"
    id: Mapped[str] = _pk()
    profile_id: Mapped[str] = _fk("profile.id")
    date: Mapped[str] = mapped_column(String(10), index=True)
    items_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="planned")
    minutes: Mapped[int] = mapped_column(Integer, default=45)
    notes_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    __tablename__ = "job"
    id: Mapped[str] = _pk()
    session_id: Mapped[str | None] = _fk("session.id", nullable=True)
    turn_id: Mapped[str | None] = _fk("turn.id", nullable=True)
    type: Mapped[str] = mapped_column(String(40))
    idempotency_key: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("type", "idempotency_key", name="uq_job_idempotency"),
        CheckConstraint(
            "state IN ('queued','running','succeeded','failed','cancelled')", name="ck_job_state"
        ),
    )


class SessionEvent(Base):
    __tablename__ = "session_event"
    id: Mapped[str] = _pk()
    session_id: Mapped[str] = _fk("session.id")
    sequence: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(40))
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    timestamp: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("session_id", "sequence", name="uq_event_sequence"),)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency"
    id: Mapped[str] = _pk()
    scope: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(120))
    response_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("scope", "key", name="uq_idempotency"),)


class UsageEvent(Base):
    """One row per model call. Cost is the SDK's estimate; NULL means not reported."""

    __tablename__ = "usage_event"
    id: Mapped[str] = _pk()
    session_id: Mapped[str | None] = _fk("session.id", nullable=True, ondelete="SET NULL")
    run_id: Mapped[str | None] = _fk("evaluation_run.id", nullable=True, ondelete="SET NULL")
    role: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40), default="claude-agent-sdk")
    model: Mapped[str | None] = mapped_column(String(100))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    reported_cost: Mapped[float | None] = mapped_column(Float)
    reserved_cost: Mapped[float] = mapped_column(Float, default=0.0)
    outcome: Mapped[str] = mapped_column(String(30), default="reserved")
    timestamp: Mapped[datetime] = _created()


class SettingRow(Base):
    """Non-secret settings edited in the UI."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSON)


# --- Audit trail and calibration ---------------------------------------------------------


class AuditEvent(Base):
    """What was changed, and when. Ids, versions, counts and statuses only: never transcript
    text, question text, a dispute's wording, scores or model output."""

    __tablename__ = "audit_event"
    id: Mapped[str] = _pk()
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    subject_type: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[str] = mapped_column(String(80), default="")
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class CalibrationRun(Base):
    """One pass of the calibration cases through the judges, with what it measured.

    ``results_json`` holds scores, statuses and counts per case and repeat; the cases
    themselves are synthetic text from ``config/calibration.json``, never the user's answers.
    """

    __tablename__ = "calibration_run"
    id: Mapped[str] = _pk()
    dataset_version: Mapped[str] = mapped_column(String(20))
    repeats: Mapped[int] = mapped_column(Integer, default=3)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    is_fixture: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    scope_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # cases and rubric versions
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    results_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = _created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','completed','stopped','failed')", name="ck_calibration_status"
        ),
    )
