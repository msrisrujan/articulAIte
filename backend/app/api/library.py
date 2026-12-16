"""History, session report, retake comparison, export, deletion and editable settings
(spec 8, 11, 12)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.api.errors import ApiError
from app.api.views import AttemptView, attempt_view
from app.audio import voice
from app.audio.stt import build_transcriber
from app.db.models import Attempt, AudioAsset, InterviewPlan, PracticeSession, Turn
from app.modes import MODES
from app.services import (
    audit,
    calibration,
    cleanup,
    library,
    practice,
    retention,
    runtime_settings,
    user_library,
)
from app.services import backup as backup_service
from app.services import knowledge as knowledge_service
from app.services import profile as profile_service
from app.services import progress as progress_service
from app.services.context import AppContext
from app.services.runtime_settings import STT_MODELS, SettingsUpdate
from app.settings import AgentRole, ApiProvider, GatewayMode, Settings

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
BUSY = ("UPLOADED", "PROCESSING", "EVALUATING")
PURGE_PHRASE = "DELETE ALL"


# --- Response models ---------------------------------------------------------------------


class RubricRef(BaseModel):
    id: str
    version: str
    status: str
    role_level: str | None = None  # the role level whose weights were used, if any


class ScoreSummary(BaseModel):
    final: float | None
    raw: float | None
    coverage: float | None
    published: bool
    cap_applied: bool
    readiness: str | None
    assessed_count: int | None
    applicable_count: int | None


class HistoryScore(BaseModel):
    final: float | None
    coverage: float | None


class HistoryItem(BaseModel):
    id: str
    mode: str
    mode_label: str
    status: str
    created_at: str
    ended_at: str | None
    first_question: str
    turn_count: int
    answered_count: int
    scores: list[HistoryScore]  # one per evaluated answer; never averaged across rubrics
    awaiting_feedback: int
    is_fixture: bool
    feedback_policy: str


class HistoryPage(BaseModel):
    items: list[HistoryItem]
    total: int


class ReportSession(BaseModel):
    id: str
    mode: str
    mode_label: str
    status: str
    feedback_policy: str
    difficulty: int
    created_at: str
    ended_at: str | None
    active_seconds: int


class ReportTurn(BaseModel):
    turn_id: str
    ordinal: int
    status: str
    question_text: str
    is_follow_up: bool
    attempt_id: str | None
    attempt_status: str | None
    attempt_count: int
    input_mode: str | None
    rubric: RubricRef | None
    is_fixture: bool
    invalidated_reason: str | None  # a source this feedback cited was deleted
    score: ScoreSummary | None
    report: dict[str, Any] | None


class CriterionMean(BaseModel):
    id: str
    name: str
    mean: float
    count: int


class CriteriaGroup(BaseModel):
    """Criterion means over answers that are comparable: same rubric version and input mode."""

    rubric_id: str
    rubric_version: str
    input_mode: str
    is_fixture: bool
    criteria: list[CriterionMean]


class SessionReport(BaseModel):
    session: ReportSession
    feedback_deferred: bool
    turns: list[ReportTurn]
    criteria_summary: list[CriteriaGroup]
    awaiting_feedback: int


class ComparisonDelta(BaseModel):
    final: float | None
    criteria: dict[str, float | None]
    metrics: dict[str, float | None]


class ComparisonAttempt(BaseModel):
    attempt_id: str
    turn_id: str
    session_id: str
    created_at: str
    input_mode: str
    rubric: RubricRef
    is_fixture: bool
    score: ScoreSummary | None
    criteria: dict[str, int | None]
    metrics: dict[str, float | None]
    comparable_with_previous: bool
    delta: ComparisonDelta | None  # null when the previous attempt is not comparable


class TurnComparison(BaseModel):
    turn_id: str
    question_text: str
    criterion_names: dict[str, str]
    attempts: list[ComparisonAttempt]


class Deleted(BaseModel):
    deleted_sessions: int
    deleted_recordings: int


class Purged(Deleted):
    deleted_plans: int
    deleted_facts: int
    deleted_stories: int
    deleted_sources: int
    deleted_goals: int
    deleted_topics: int  # topics you added, with their questions
    # Left over outside the database and removed with it: recording files nothing referred
    # to, and the SDK's transcripts of this app's model calls (None: could not be listed).
    deleted_orphan_files: int
    deleted_sdk_transcripts: int | None
    # Kept on purpose: backups are separate copies, and are deleted one by one in Settings.
    backups_kept: int


class UsageCapsView(BaseModel):
    session_usd_estimate: float
    daily_usd_estimate: float
    warn_fraction: float
    note: str


class SpeechView(BaseModel):
    provider: str
    model: str
    models: list[str]


class NaturalVoice(BaseModel):
    id: str
    label: str


class PlaybackView(BaseModel):
    auto_read_questions: bool
    voice: str
    rate: float
    hands_free: bool  # read the question, listen by itself, end the answer on a pause
    hands_free_pause_s: float  # seconds of silence that end an answer
    engine: Literal["browser", "local"]  # what reads questions now
    voice_engine: Literal["auto", "browser", "local"]  # what the user chose
    natural_voice: str
    natural_voices: list[NaturalVoice]
    natural_installed: bool  # the model files are downloaded (`make voices`)


class ProviderView(BaseModel):
    """Where model calls go. Never carries a key or a full URL (a URL may hold a password)."""

    kind: Literal["mock", "claude_agent_sdk", "anthropic", "openai_compatible"]
    label: str
    host: str | None
    model: str | None


class SettingsView(BaseModel):
    """Non-secret settings. An API key, if one is set, is never part of this view."""

    auth: Literal["none", "claude_plan_sign_in", "api"]
    gateway_mode: str
    provider: ProviderView
    models: dict[str, str | None]
    usage_caps: UsageCapsView
    isolate_sdk_config: bool
    speech: SpeechView
    playback: PlaybackView
    audio_retention_days: int | None


# --- Helpers -----------------------------------------------------------------------------


def _session(db: Session, session_id: str) -> PracticeSession:
    row = db.get(PracticeSession, session_id)
    if row is None:
        raise ApiError(404, "not_found", "Session not found.")
    return row


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC)


def _busy_count(db: Session, session_id: str | None = None) -> int:
    stmt = select(func.count()).select_from(Attempt).where(Attempt.status.in_(BUSY))
    if session_id is not None:
        stmt = stmt.join(Turn, Turn.id == Attempt.turn_id).where(Turn.session_id == session_id)
    return int(db.scalar(stmt) or 0)


AUTH_BY_MODE: dict[GatewayMode, Literal["none", "claude_plan_sign_in", "api"]] = {
    GatewayMode.MOCK: "none",
    GatewayMode.SDK: "claude_plan_sign_in",
    GatewayMode.API: "api",
}
CAPS_NOTE = {
    GatewayMode.MOCK: "Caps apply once model calls are turned on. Mock mode makes none.",
    GatewayMode.SDK: "Caps are usage guards on the Claude plan, measured with the SDK's cost estimate.",
    GatewayMode.API: "Caps count the cost from the prices you set for your model API; "
    "without prices each call counts its whole reservation.",
}


def provider_view(s: Settings) -> ProviderView:
    if s.gateway_mode is GatewayMode.MOCK:
        return ProviderView(kind="mock", label="Mock (no model calls)", host=None, model=None)
    if s.gateway_mode is GatewayMode.SDK:
        return ProviderView(
            kind="claude_agent_sdk", label="Claude Agent SDK", host=None, model=s.model_for(AgentRole.COACH)
        )
    label = "Anthropic API" if s.api_provider is ApiProvider.ANTHROPIC else "OpenAI-compatible API"
    return ProviderView(kind=s.api_provider.value, label=label, host=s.api_host(), model=s.api_model or None)


def settings_view(ctx: AppContext) -> SettingsView:
    s = ctx.settings
    return SettingsView(
        auth=AUTH_BY_MODE[s.gateway_mode],
        gateway_mode=s.gateway_mode.value,
        provider=provider_view(s),
        models={role.value: s.model_for(role) for role in AgentRole if role is not AgentRole.SMOKE},
        usage_caps=UsageCapsView(
            session_usd_estimate=s.session_usage_cap_usd,
            daily_usd_estimate=s.daily_usage_cap_usd,
            warn_fraction=s.usage_warn_fraction,
            note=CAPS_NOTE[s.gateway_mode],
        ),
        isolate_sdk_config=s.isolate_sdk_config,
        speech=SpeechView(provider=s.stt_provider, model=s.stt_model, models=list(STT_MODELS)),
        playback=PlaybackView(
            auto_read_questions=s.auto_read_questions,
            voice=s.tts_voice,
            rate=s.tts_rate,
            hands_free=s.hands_free,
            hands_free_pause_s=s.hands_free_pause_s,
            engine=voice.engine(s),
            voice_engine=s.voice_engine,
            natural_voice=s.tts_kokoro_voice if s.tts_kokoro_voice in voice.VOICES else voice.DEFAULT_VOICE,
            natural_voices=[NaturalVoice(id=k, label=v) for k, v in voice.VOICES.items()],
            natural_installed=voice.installed(s),
        ),
        audio_retention_days=s.audio_retention_days,
    )


# --- History, report, comparison -----------------------------------------------------------


@router.get("/history")
async def get_history(
    ctx: ContextDep,
    mode: Annotated[str | None, Query(max_length=40)] = None,
    status: Annotated[Literal["ACTIVE", "PAUSED", "COMPLETED"] | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HistoryPage:
    if mode is not None and mode not in MODES:
        raise ApiError(422, "unknown_mode", "That practice mode is not available.")
    with ctx.factory() as db:
        items, total = library.history(
            db,
            mode=mode,
            status=status,
            query=q.strip() if q and q.strip() else None,
            since=_utc(since),
            until=_utc(until),
            limit=limit,
            offset=offset,
        )
    return HistoryPage(items=[HistoryItem.model_validate(i) for i in items], total=total)


@router.get("/sessions/{session_id}/report")
async def get_session_report(session_id: str, ctx: ContextDep) -> SessionReport:
    with ctx.factory() as db:
        return SessionReport.model_validate(library.session_report(db, _session(db, session_id)))


@router.get("/turns/{turn_id}/comparison")
async def get_turn_comparison(turn_id: str, ctx: ContextDep) -> TurnComparison:
    with ctx.factory() as db:
        turn = db.get(Turn, turn_id)
        if turn is None:
            raise ApiError(404, "not_found", "Question not found.")
        return TurnComparison.model_validate(library.turn_comparison(db, turn))


@router.get("/sessions/{session_id}/export")
async def export_session(
    session_id: str, ctx: ContextDep, format: Annotated[Literal["md", "json"], Query()] = "md"
) -> Response:
    """Download one session as Markdown (to read) or JSON (to process). No audio."""
    with ctx.factory() as db:
        session = _session(db, session_id)
        if practice.feedback_deferred(session):
            raise ApiError(409, "feedback_deferred", "Finish the session before exporting it.")
        data = library.export_json(db, session)
    name = f"practice-{data['session']['created_at'][:10]}-{session_id[:8]}"
    if format == "json":
        body, media, ext = json.dumps(data, ensure_ascii=False, indent=2), "application/json", "json"
    else:
        body, media, ext = library.export_markdown(data), "text/markdown; charset=utf-8", "md"
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}.{ext}"',
            "Cache-Control": "private, no-store",
        },
    )


# --- Deletion ------------------------------------------------------------------------------


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, ctx: ContextDep, confirm: bool = False) -> Deleted:
    """Delete a session with its recordings, transcripts, measurements and feedback.
    This cannot be undone, so it must be confirmed explicitly."""
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        if _busy_count(db, session_id):
            raise ApiError(
                409,
                "session_busy",
                "An answer is still being processed. Try again in a moment.",
                retryable=True,
            )
        recordings = _kept_recordings(db, session_id)
        keys = practice.delete_session_rows(db, session)
        audit.record(db, "session.deleted", "session", session_id, recordings=recordings)
        for key in keys:
            ctx.store.delete(key)
        if not _busy_count(db) and calibration.active_run(db) is None:
            # The SDK's transcripts of this app's model calls go too. They are only removed
            # while nothing is calling a model; "Clean up" in Settings removes them otherwise.
            cleanup.purge_sdk_transcripts(ctx)
    return Deleted(deleted_sessions=1, deleted_recordings=recordings)


def _kept_recordings(db: Session, session_id: str | None = None) -> int:
    stmt = select(func.count()).select_from(AudioAsset).where(AudioAsset.retention_state == "kept")
    if session_id is not None:
        stmt = (
            stmt.join(Attempt, Attempt.id == AudioAsset.attempt_id)
            .join(Turn, Turn.id == Attempt.turn_id)
            .where(Turn.session_id == session_id)
        )
    return int(db.scalar(stmt) or 0)


@router.delete("/attempts/{attempt_id}/audio")
async def delete_attempt_audio(attempt_id: str, ctx: ContextDep, confirm: bool = False) -> AttemptView:
    """Delete one recording. Its transcript, measurements and feedback are kept."""
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm the deletion to continue.")
    with ctx.factory() as db, db.begin():
        attempt = db.get(Attempt, attempt_id)
        if attempt is None:
            raise ApiError(404, "not_found", "Attempt not found.")
        if attempt.status in BUSY:
            raise ApiError(
                409,
                "attempt_busy",
                "This answer is still being processed. Try again in a moment.",
                retryable=True,
            )
        audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt_id))
        if audio is None:
            raise ApiError(404, "not_found", "This answer has no recording.")
        if audio.retention_state != "deleted":
            retention.delete_recording(ctx, db, audio)
            audit.record(db, "recording.deleted", "attempt", attempt_id)
        return attempt_view(db, attempt)


class PurgeRequest(BaseModel):
    confirm: str  # must be exactly "DELETE ALL"


@router.post("/data/purge")
async def purge_data(body: PurgeRequest, ctx: ContextDep) -> Purged:
    """Delete every practice session, recording, interview plan (with its pasted job
    description), career fact, story, imported source, goal, daily plan and topic you
    added (with its questions), and the
    profile, together with what the app left outside its database: recording files
    nothing refers to and the SDK's transcripts of this app's model calls.

    Kept: settings, the usage log, the activity log (ids and counts only), rubric
    versions made in the rubric studio, calibration runs (synthetic cases only), and
    backups, which are separate copies deleted one at a time."""
    if body.confirm != PURGE_PHRASE:
        raise ApiError(400, "confirmation_required", f"Type {PURGE_PHRASE} to confirm.")
    with ctx.factory() as db, db.begin():
        if _busy_count(db) or calibration.active_run(db) is not None:
            raise ApiError(
                409,
                "session_busy",
                "An answer is still being processed. Try again in a moment.",
                retryable=True,
            )
        recordings = _kept_recordings(db)
        sessions = list(db.scalars(select(PracticeSession)))
        keys: list[str] = []
        for session in sessions:
            keys += practice.delete_session_rows(db, session)
        plans = list(db.scalars(select(InterviewPlan)))
        for plan in plans:
            db.delete(plan)
        facts, stories = profile_service.purge(db)  # daily plans go with the profile
        sources = knowledge_service.purge(db)
        goals = progress_service.purge_goals(db)
        topics = user_library.purge(db)
        db.flush()
        user_library.refresh(db)
        for key in keys:
            ctx.store.delete(key)
        # Everything is gone from the database, so any recording file still on disk is an
        # orphan whatever its age. The SDK's transcripts of this app's calls go as well.
        extra = cleanup.clean(ctx, db, min_age_s=0)
        audit.record(
            db,
            "data.purged",
            "data",
            sessions=len(sessions),
            recordings=recordings,
            plans=len(plans),
            facts=facts,
            stories=stories,
            sources=sources,
            goals=goals,
            topics=topics,
            **extra,
        )
    return Purged(
        deleted_sessions=len(sessions),
        deleted_recordings=recordings,
        deleted_plans=len(plans),
        deleted_facts=facts,
        deleted_stories=stories,
        deleted_sources=sources,
        deleted_goals=goals,
        deleted_topics=topics,
        deleted_orphan_files=extra["orphan_files_deleted"],
        deleted_sdk_transcripts=extra["sdk_transcripts_deleted"],
        backups_kept=len(backup_service.list_backups(ctx.settings)),
    )


# --- Settings ------------------------------------------------------------------------------


@router.get("/settings")
async def get_settings_view(ctx: ContextDep) -> SettingsView:
    return settings_view(ctx)


@router.put("/settings")
async def put_settings(body: SettingsUpdate, ctx: ContextDep) -> SettingsView:
    if body.tts_kokoro_voice is not None and body.tts_kokoro_voice not in voice.VOICES:
        raise ApiError(422, "invalid_settings", "That voice is not one of the natural voices.")
    try:
        changed = runtime_settings.save(ctx.factory, ctx.settings, body)
    except ValueError as exc:
        raise ApiError(422, "invalid_settings", str(exc)) from exc
    if "stt_model" in changed:
        s = ctx.settings
        ctx.stt = build_transcriber(s.stt_provider, s.stt_model, s.models_dir, s.stt_compute_type)
    if "audio_retention_days" in changed:
        retention.apply_audio_retention(ctx)
    if changed:
        with ctx.factory() as db, db.begin():
            audit.record(db, "settings.changed", "settings", fields=changed)
    return settings_view(ctx)
