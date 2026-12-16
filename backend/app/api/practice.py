"""Practice API: modes, sessions, turns, attempts, transcripts, live events, audio
playback (spec 4, 6.2, 11)."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, NamedTuple

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import prompts
from app.agents.gateway import AgentCall, AgentOutcome
from app.agents.runner import USAGE_CAP_ERROR
from app.agents.schemas.base import to_sdk_schema
from app.agents.schemas.interviewer import InterviewerOutput
from app.api import deps
from app.api.errors import ApiError
from app.api.views import (
    AttemptView,
    DomainView,
    ModeView,
    PersonaOption,
    QuestionView,
    RoleLevelView,
    SessionView,
    TopicView,
    attempt_view,
    session_view,
)
from app.audio.media import MAX_UPLOAD_BYTES, MediaError
from app.db.models import (
    Attempt,
    AudioAsset,
    EvaluationRun,
    InterviewPlan,
    PracticeSession,
    Report,
    Transcript,
    Turn,
)
from app.modes import MODES
from app.personas import PERSONAS, persona_label
from app.questions import question_bank, variant_levels
from app.services import pipeline, practice
from app.services.context import AppContext
from app.services.evaluation import MAX_SLIDE_CHARS
from app.services.practice import PracticeError
from app.settings import AgentRole
from app.taxonomy import taxonomy

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=120)]
BUSY = ("UPLOADED", "PROCESSING", "EVALUATING")


def _api(exc: PracticeError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _session(db: Session, session_id: str) -> PracticeSession:
    row = db.get(PracticeSession, session_id)
    if row is None:
        raise ApiError(404, "not_found", "Session not found.")
    return row


def _turn(db: Session, turn_id: str) -> Turn:
    row = db.get(Turn, turn_id)
    if row is None:
        raise ApiError(404, "not_found", "Question not found.")
    return row


def _attempt(db: Session, attempt_id: str) -> Attempt:
    row = db.get(Attempt, attempt_id)
    if row is None:
        raise ApiError(404, "not_found", "Attempt not found.")
    return row


def _require_active(session: PracticeSession) -> None:
    try:
        practice.require_active(session)
    except PracticeError as exc:
        raise _api(exc) from exc


# --- Modes and questions -------------------------------------------------------------


@router.get("/modes")
async def list_modes() -> list[ModeView]:
    bank = question_bank()
    out: list[ModeView] = []
    for m in MODES.values():
        if not m.listed:
            continue
        pool = [q for q in bank if q.mode == m.plan[0]] if not m.fixed_plan else []
        out.append(
            ModeView(
                id=m.id,
                label=m.label,
                summary=m.summary,
                persona_label=m.persona_label,
                personas=[PersonaOption(id=p, label=persona_label(p)) for p in m.personas],
                presentation=m.presentation,
                default_minutes=m.default_minutes,
                delayed_feedback=m.delayed_feedback,
                feedback_choice=m.feedback_choice,
                answer_seconds=list(m.answer_seconds),
                follow_ups=m.follow_ups,
                topics=sorted({q.topic for q in pool}) if m.has_topics else [],
                question_count=len(m.plan) if m.fixed_plan else len(pool),
            )
        )
    return out


@router.get("/questions")
async def list_questions(mode: Annotated[str | None, Query(max_length=40)] = None) -> list[QuestionView]:
    return [
        QuestionView(
            id=q.id,
            version=q.version,
            mode=q.mode,
            topic=q.topic,
            domain=q.domain,
            tags=list(q.tags),
            difficulty=q.difficulty,
            status=q.status,
            basis=q.basis,
            answer_seconds=q.answer_seconds,
            body=q.body,
            role_level=q.role_level,
            role_variants=sorted(q.role_variants),
        )
        for q in question_bank()
        if mode is None or q.mode == mode
    ]


@router.get("/role-levels")
async def list_role_levels(ctx: ContextDep) -> list[RoleLevelView]:
    """Role levels that change something: a question has its own wording for the level, or
    a rubric in use has its own weights for it."""
    questions = variant_levels()
    rubrics: dict[str, list[str]] = {}
    for rubric in ctx.rubrics.values():
        for level in rubric.role_weights:
            rubrics.setdefault(level, []).append(rubric.id)
    return [
        RoleLevelView(level=level, questions=questions.get(level, 0), rubrics=sorted(rubrics.get(level, [])))
        for level in sorted(set(questions) | set(rubrics))
    ]


@router.get("/taxonomy")
async def get_taxonomy() -> list[DomainView]:
    """The topic catalog that questions are tagged with and job descriptions are mapped onto."""
    return [
        DomainView(
            id=d.id, name=d.name, kind=d.kind, topics=[TopicView(id=t.id, name=t.name) for t in d.topics]
        )
        for d in taxonomy().domains
    ]


# --- Sessions ------------------------------------------------------------------------


class PresentationSetup(BaseModel):
    """What the user is about to rehearse. They type all of it; nothing is generated."""

    title: str = Field(min_length=1, max_length=200)
    purpose: str = Field(min_length=1, max_length=1000)
    audience: str = Field(min_length=1, max_length=500)
    outline: str = Field(default="", max_length=4000)
    slide_text: str = Field(default="", max_length=MAX_SLIDE_CHARS)
    target_minutes: int = Field(default=5, ge=1, le=20)


class CreateSession(BaseModel):
    mode: str = Field(default="technical_deep_dive", max_length=40)
    topic: str | None = Field(default=None, max_length=100)
    difficulty: int = Field(default=3, ge=1, le=5)
    question_id: str | None = Field(default=None, max_length=64)
    feedback_at_end: bool = False  # only for modes that offer the choice
    answer_seconds: int | None = Field(default=None, ge=10, le=600)
    persona: str | None = Field(default=None, max_length=60)  # one of the mode's interviewers
    presentation: PresentationSetup | None = None  # required for a presentation rehearsal
    # The role level to practise at. Where a question has wording for it, or the rubric has
    # weights for it, those are used; otherwise it changes nothing.
    role_level: str | None = Field(default=None, max_length=50)


@router.post("/sessions", status_code=201)
async def create_session(body: CreateSession, ctx: ContextDep) -> SessionView:
    with ctx.factory() as db, db.begin():
        try:
            session = practice.create_session(
                db,
                ctx.rubrics,
                mode=body.mode,
                topic=body.topic,
                difficulty=body.difficulty,
                question_id=body.question_id,
                feedback_at_end=body.feedback_at_end,
                answer_seconds=body.answer_seconds,
                usage_cap_usd=ctx.settings.session_usage_cap_usd,
                persona=body.persona,
                presentation=body.presentation.model_dump() if body.presentation else None,
                role_level=body.role_level,
            )
        except PracticeError as exc:
            raise _api(exc) from exc
        first = practice.session_turns(db, session.id)[0]
        ctx.events.add(db, session.id, "session.updated", status=session.status)
        ctx.events.add(db, session.id, "question.ready", turn_id=first.id)
        return session_view(ctx, db, session)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, ctx: ContextDep) -> SessionView:
    with ctx.factory() as db:
        return session_view(ctx, db, _session(db, session_id))


@router.post("/sessions/{session_id}/pause")
async def pause_session(session_id: str, ctx: ContextDep) -> SessionView:
    """Pause is idempotent: pausing a paused session changes nothing."""
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        if session.status != "PAUSED":
            try:
                practice.pause_session(session)
            except PracticeError as exc:
                raise _api(exc) from exc
            ctx.events.add(db, session.id, "session.updated", status=session.status)
        return session_view(ctx, db, session)


@router.post("/sessions/{session_id}/resume")
async def resume_session(session_id: str, ctx: ContextDep) -> SessionView:
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        if session.status != "ACTIVE":
            try:
                practice.resume_session(session)
            except PracticeError as exc:
                raise _api(exc) from exc
            ctx.events.add(db, session.id, "session.updated", status=session.status)
        return session_view(ctx, db, session)


@router.post("/sessions/{session_id}/finish")
async def finish_session(session_id: str, ctx: ContextDep) -> SessionView:
    """End the session. Answers held for feedback at the end are evaluated now."""
    queued: list[tuple[str, str]] = []
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        if session.status != "COMPLETED":
            try:
                deferred = practice.finish_session(db, session)
            except PracticeError as exc:
                raise _api(exc) from exc
            queued = [(a.id, a.turn_id) for a in deferred]
            ctx.events.add(db, session.id, "session.updated", status=session.status)
    for attempt_id, turn_id in queued:
        pipeline.enqueue_evaluate(ctx, attempt_id, session_id, turn_id)
    if queued:
        ctx.wake()
    with ctx.factory() as db:
        return session_view(ctx, db, _session(db, session_id))


@router.get("/sessions/{session_id}/events")
async def session_events(
    session_id: str,
    request: Request,
    ctx: ContextDep,
    after: Annotated[int, Query(ge=0)] = 0,
    follow: bool = True,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", max_length=20)] = None,
) -> StreamingResponse:
    """Ordered server-sent events for one session. They carry ids and statuses only;
    read the session or attempt for content. Reconnect with ``Last-Event-ID``."""
    with ctx.factory() as db:
        _session(db, session_id)
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after
    return StreamingResponse(
        ctx.events.stream(session_id, start, follow=follow, is_disconnected=request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# --- Turns ---------------------------------------------------------------------------


class NextTurn(BaseModel):
    # auto: whatever the mode asks next (a mock interview alternates in follow-ups).
    kind: Literal["auto", "new", "follow_up"] = "auto"


class _NewTurn(NamedTuple):
    """A question the interviewer model is about to write."""

    kind: str
    rubric_id: str
    persona: str
    slot_id: str | None
    difficulty: int  # 0: use the session's


def _add_seed_turn(ctx: AppContext, db: Session, session: PracticeSession) -> None:
    """Add the next question that needs no model: a plan slot's seed question, or the
    next one from the mode's pool."""
    try:
        slot = practice.next_slot(db, session)
        if slot is not None:
            turn = practice.add_slot_turn(db, session, slot, ctx.rubrics)
        else:
            question = practice.next_seed_question(db, session)
            if question is None:
                raise ApiError(409, "no_more_questions", "There are no more questions in this session.")
            practice.ensure_rubric_version(db, ctx.rubrics[question.rubric_id])
            turn = practice.add_seed_turn(db, session, question)
    except PracticeError as exc:
        raise _api(exc) from exc
    ctx.events.add(db, session.id, "question.ready", turn_id=turn.id)


@router.post("/sessions/{session_id}/turns", status_code=201)
async def next_turn(session_id: str, body: NextTurn, ctx: ContextDep) -> SessionView:
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        _require_active(session)
        turns = practice.session_turns(db, session_id)
        last = turns[-1]
        if practice.turn_is_open(db, last):
            raise ApiError(409, "turn_open", "Answer or skip the current question first.")
        kind: str = body.kind
        if kind == "auto":
            kind = practice.next_kind(db, session, turns) or "new"
        slot = practice.next_slot(db, session) if kind != "follow_up" else None
        if kind == "follow_up":
            if not practice.follow_up_available(session, turns):
                raise ApiError(
                    409, "follow_up_limit", "No more follow-ups on this question. Move to the next one."
                )
            payload = _follow_up_payload(db, session, turns, last)
            system, version = prompts.INTERVIEWER_PROMPT, prompts.INTERVIEWER_VERSION
            new = _NewTurn("follow_up", last.rubric_id or "technical", last.persona, last.slot_id, 0)
        elif slot is not None and slot.get("kind") == "generated":
            # The plan has no seed question for this competency: the interviewer writes one.
            payload = _opener_payload(db, session, turns, slot)
            system, version = prompts.OPENER_PROMPT, prompts.OPENER_VERSION
            new = _NewTurn(
                "generated",
                str(slot.get("rubric_id") or "technical"),
                str(slot.get("persona") or session.persona),
                str(slot["id"]),
                int(slot.get("difficulty") or 0),
            )
            if new.rubric_id not in ctx.rubrics:
                raise ApiError(409, "question_not_found", "A planned question cannot be asked.")
        else:
            _add_seed_turn(ctx, db, session)
            return session_view(ctx, db, session)
        last_id = last.id

    # The model call happens outside any database transaction.
    out, failure = await _ask_interviewer(ctx, session_id, system, version, payload)
    with ctx.factory() as db, db.begin():
        session = _session(db, session_id)
        turns = practice.session_turns(db, session_id)
        if session.status != "ACTIVE" or turns[-1].id != last_id:
            # The session moved on while the question was being written (for example a
            # repeated click): never advance twice.
            return session_view(ctx, db, session)
        if out is None:
            more = practice.next_slot(db, session) or practice.next_seed_question(db, session)
            if new.kind != "follow_up" or body.kind != "auto" or more is None:
                assert failure is not None
                raise failure
            _add_seed_turn(ctx, db, session)  # the interview continues without the follow-up
        else:
            try:
                practice.ensure_rubric_version(db, ctx.rubrics[new.rubric_id])
            except PracticeError as exc:
                raise _api(exc) from exc
            turn = practice.add_turn(
                db,
                session,
                text=out.question[:1000],
                objectives=[o[:300] for o in out.objectives[:4]],
                difficulty=new.difficulty or session.difficulty,
                rubric_id=new.rubric_id,
                kind=new.kind,
                persona=new.persona,
                slot_id=new.slot_id,
            )
            ctx.events.add(db, session.id, "question.ready", turn_id=turn.id)
        return session_view(ctx, db, session)


async def _ask_interviewer(
    ctx: AppContext, session_id: str, system: str, version: str, payload: str
) -> tuple[InterviewerOutput | None, ApiError | None]:
    result = await ctx.runner.run(
        AgentCall(
            role=AgentRole.INTERVIEWER,
            system_prompt=system,
            user_payload=payload,
            schema=to_sdk_schema(InterviewerOutput),
            prompt_version=version,
        ),
        session_id,
    )
    if result.error == USAGE_CAP_ERROR:
        return None, ApiError(429, "usage_cap", "The usage cap for this session or day was reached.")
    if result.outcome is AgentOutcome.USAGE_LIMITED:
        return None, ApiError(
            503,
            "plan_usage_limited",
            "Claude plan usage limit reached; try again after it resets.",
            retryable=True,
            details={"resets_at": result.usage.rate_limit_resets_at},
        )
    try:
        out = InterviewerOutput.model_validate(result.output) if result.ok else None
    except ValidationError:
        out = None
    if out is None:
        return None, ApiError(
            502, "interviewer_unavailable", "Could not write the next question.", retryable=True
        )
    return out, None


def _persona_brief(persona_id: str) -> dict[str, str]:
    persona = PERSONAS.get(persona_id)
    return persona.brief() if persona else {"role": persona_label(persona_id)}


def _opener_payload(db: Session, session: PracticeSession, turns: list[Turn], slot: dict[str, Any]) -> str:
    topic_id = str(slot.get("competency_id") or "")
    topic, domain = taxonomy().topic(topic_id), taxonomy().domain_of(topic_id)
    # The line a requirement was quoted from is job description text. It goes to the
    # interviewer only when the user chose to send that job description to Claude and
    # Claude's reading of it is the plan's mapping. Otherwise the pasted text stays local
    # and the question is written from the catalog topic alone (ADR 0006).
    plan = db.get(InterviewPlan, session.plan_id) if session.plan_id else None
    shared = plan is not None and plan.mapper == "model"
    return json.dumps(
        {
            "persona": _persona_brief(str(slot.get("persona") or session.persona)),
            "competency": {
                "id": topic_id,
                "name": topic.name if topic else topic_id,
                "domain": domain.name if domain else "",
            },
            "requirement": str(slot.get("requirement") or "")[:600] if shared else "",
            "role_level": session.target_role,
            "difficulty": int(slot.get("difficulty") or session.difficulty),
            "already_asked": [t.question_text for t in turns],
        },
        ensure_ascii=False,
    )


def _follow_up_payload(db: Session, session: PracticeSession, turns: list[Turn], turn: Turn) -> str:
    attempt = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
    if attempt is None or turn.status == "SKIPPED":
        raise ApiError(409, "not_answered", "A follow-up needs an answer to the current question.")
    if attempt.status in BUSY:
        raise ApiError(409, "attempt_busy", "Your previous answer is still being processed.")
    transcript = (
        db.get(Transcript, attempt.selected_transcript_id) if attempt.selected_transcript_id else None
    )
    if transcript is None:
        raise ApiError(409, "not_answered", "A follow-up needs an answer to the current question.")
    run = db.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.attempt_id == attempt.id, EvaluationRun.status == "completed")
        .order_by(EvaluationRun.created_at.desc())
        .limit(1)
    )
    report = db.scalar(select(Report).where(Report.run_id == run.id)) if run else None
    criteria = report.content_json.get("criteria", []) if report else []
    weakest = sorted((c for c in criteria if c.get("score") is not None), key=lambda c: c["score"])[:3]
    spec = MODES.get(session.mode)
    opener = practice.opening_turn(turns, turn)
    seed = practice.turn_question(opener)
    return json.dumps(
        {
            "persona": _persona_brief(turn.persona),
            "mode": spec.label if spec else session.mode,
            "question": turn.question_text,
            "objectives": list(turn.question_objectives_json),
            "follow_up_triggers": list(seed.follow_up_triggers) if seed else [],
            "transcript_segments": [
                {"id": s.get("id"), "text": s.get("text")} for s in transcript.segments_json
            ],
            "weakest_areas": [{"criterion": c["name"], "missing": c.get("missing", [])} for c in weakest],
        },
        ensure_ascii=False,
    )


@router.post("/turns/{turn_id}/skip")
async def skip_turn(turn_id: str, ctx: ContextDep) -> SessionView:
    with ctx.factory() as db, db.begin():
        turn = _turn(db, turn_id)
        session = _session(db, turn.session_id)
        _require_active(session)
        if turn.status != "SKIPPED":
            active = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
            if active is not None and active.status in BUSY:
                raise ApiError(409, "attempt_busy", "Your answer is still being processed.")
            try:
                practice.skip_turn(db, turn)
            except PracticeError as exc:
                raise _api(exc) from exc
            ctx.events.add(
                db,
                session.id,
                "session.updated",
                turn_id=turn.id,
                status=session.status,
                turn_status=turn.status,
            )
        return session_view(ctx, db, session)


# --- Attempts ------------------------------------------------------------------------


class TextAnswer(BaseModel):
    text: str = Field(min_length=1, max_length=practice.MAX_TEXT_CHARS)


def _open_turn(db: Session, turn_id: str) -> tuple[Turn, PracticeSession]:
    """A turn that can take an answer now. A finished session still accepts retakes."""
    turn = _turn(db, turn_id)
    session = _session(db, turn.session_id)
    if session.status != "COMPLETED":
        _require_active(session)
    if turn.status == "SKIPPED":
        raise ApiError(409, "turn_skipped", "This question was skipped.")
    active = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
    if active is not None and active.status in BUSY:
        raise ApiError(409, "attempt_busy", "Your previous answer is still being processed.")
    return turn, session


@router.post("/turns/{turn_id}/attempts/text", status_code=202)
async def submit_text(
    turn_id: str, body: TextAnswer, ctx: ContextDep, key: IdempotencyKey = None
) -> AttemptView:
    scope = f"attempt:{turn_id}"
    with ctx.factory() as db, db.begin():
        seen = practice.idempotent_get(db, scope, key)
        if seen:
            return attempt_view(db, _attempt(db, seen["attempt_id"]))
        turn, session = _open_turn(db, turn_id)
        deferred = practice.feedback_deferred(session)
        try:
            attempt, _ = practice.create_text_attempt(db, turn, body.text, deferred=deferred)
        except PracticeError as exc:
            raise _api(exc) from exc
        practice.idempotent_put(db, scope, key, {"attempt_id": attempt.id})
        attempt_id, session_id = attempt.id, session.id
        ctx.events.add(db, session_id, "transcript.ready", turn_id=turn_id, attempt_id=attempt_id)
    if not deferred:
        pipeline.enqueue_evaluate(ctx, attempt_id, session_id, turn_id)
        ctx.wake()
    with ctx.factory() as db:
        return attempt_view(db, _attempt(db, attempt_id))


@router.post("/turns/{turn_id}/attempts/audio", status_code=202)
async def submit_audio(
    turn_id: str, request: Request, ctx: ContextDep, key: IdempotencyKey = None
) -> AttemptView:
    """Raw request body is the recording (any container ffmpeg can read)."""
    scope = f"attempt:{turn_id}"
    with ctx.factory() as db:
        seen = practice.idempotent_get(db, scope, key)
        if seen:
            return attempt_view(db, _attempt(db, seen["attempt_id"]))
        _open_turn(db, turn_id)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "too_large", "Recording is larger than 100 MB.")
    try:
        stored = await ctx.store.save_stream(request.stream())
    except MediaError as exc:
        raise ApiError(413 if exc.code == "too_large" else 422, exc.code, str(exc)) from exc
    try:
        with ctx.factory() as db, db.begin():
            turn, session = _open_turn(db, turn_id)
            attempt, _ = practice.create_voice_attempt(
                db,
                turn,
                storage_key=stored.key,
                mime=request.headers.get("content-type", "application/octet-stream").split(";")[0],
                sha256=stored.sha256,
                size=stored.bytes,
            )
            practice.idempotent_put(db, scope, key, {"attempt_id": attempt.id})
            attempt_id, session_id = attempt.id, session.id
    except BaseException:
        ctx.store.delete(stored.key)
        raise
    pipeline.enqueue_process(ctx, attempt_id, session_id, turn_id)
    ctx.wake()
    with ctx.factory() as db:
        return attempt_view(db, _attempt(db, attempt_id))


@router.get("/attempts/{attempt_id}")
async def get_attempt(attempt_id: str, ctx: ContextDep) -> AttemptView:
    with ctx.factory() as db:
        return attempt_view(db, _attempt(db, attempt_id))


class SegmentEdit(BaseModel):
    id: str = Field(pattern=r"^seg-\d+$")
    text: str = Field(max_length=4000)


class TranscriptEdit(BaseModel):
    segments: list[SegmentEdit] = Field(min_length=1, max_length=2000)


@router.post("/attempts/{attempt_id}/transcript")
async def correct_transcript(attempt_id: str, body: TranscriptEdit, ctx: ContextDep) -> AttemptView:
    """Save a corrected transcript as a new revision. Metrics and audio are untouched."""
    with ctx.factory() as db, db.begin():
        attempt = _attempt(db, attempt_id)
        try:
            practice.revise_transcript(db, attempt, {s.id: s.text for s in body.segments})
        except PracticeError as exc:
            raise _api(exc) from exc
        return attempt_view(db, attempt)


@router.post("/attempts/{attempt_id}/evaluate", status_code=202)
async def evaluate_again(attempt_id: str, ctx: ContextDep) -> AttemptView:
    with ctx.factory() as db, db.begin():
        attempt = _attempt(db, attempt_id)
        if attempt.status not in ("TRANSCRIBED", "EVALUATED"):
            raise ApiError(409, "attempt_busy", "This answer cannot be evaluated right now.")
        turn = _turn(db, attempt.turn_id)
        if practice.feedback_deferred(_session(db, turn.session_id)):
            raise ApiError(409, "feedback_deferred", "Feedback for this session comes when you finish it.")
        practice.begin_evaluation(attempt)
        session_id, turn_id = turn.session_id, turn.id
    pipeline.enqueue_evaluate(ctx, attempt_id, session_id, turn_id)
    ctx.wake()
    with ctx.factory() as db:
        return attempt_view(db, _attempt(db, attempt_id))


@router.get("/audio/{audio_id}")
async def get_audio(audio_id: str, ctx: ContextDep) -> FileResponse:
    """Normalized recording for playback. Looked up by id; paths never leave the server."""
    with ctx.factory() as db:
        audio = db.get(AudioAsset, audio_id)
        key = audio.normalized_key if audio else None
    if not key:
        raise ApiError(404, "not_found", "Recording not found.")
    path = ctx.store.path_for(key)
    if not path.is_file():
        raise ApiError(404, "not_found", "Recording not found.")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})
