"""Sessions, turns and attempts (spec 6.2, 10). Synchronous database work only."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.audio.transcript import Segment
from app.db.models import (
    Attempt,
    AudioAsset,
    EvaluationRun,
    IdempotencyRecord,
    PracticeSession,
    Rubric,
    RubricVersion,
    Transcript,
    Turn,
)
from app.domain import state
from app.modes import MAX_CONSECUTIVE_FOLLOW_UPS, MODES
from app.personas import PERSONAS
from app.questions import SeedQuestion, find_question, question_bank
from app.rubrics.registry import RubricDefinition, definition_hash, normal_role

MODE_TECHNICAL = "technical_deep_dive"
MODE_INTERVIEW = "mock_interview"
RUBRIC_PRESENTATION = "presentation"
MAX_TEXT_CHARS = 20_000
JOB_PROCESS = "process_attempt"
JOB_EVALUATE = "evaluate_attempt"


class PracticeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def ensure_rubric_version(db: Session, rubric: RubricDefinition) -> RubricVersion:
    """Store the rubric version the first time it is used. Used versions are immutable."""
    digest = definition_hash(rubric)
    row = db.scalar(
        select(RubricVersion).where(
            RubricVersion.rubric_id == rubric.id, RubricVersion.semver == rubric.version
        )
    )
    if row is None:
        if db.get(Rubric, rubric.id) is None:
            db.add(Rubric(id=rubric.id, name=rubric.name))
            db.flush()
        row = RubricVersion(
            rubric_id=rubric.id,
            semver=rubric.version,
            status=rubric.status,
            definition_json=rubric.model_dump(mode="json"),
            hash=digest,
            published_at=datetime.now(UTC) if rubric.status == "published" else None,
        )
        db.add(row)
        db.flush()
        return row
    if row.hash != digest:
        if row.origin == "studio":
            # A version made in the rubric studio is never replaced by a seed with its number.
            raise PracticeError(
                409,
                "rubric_version_taken",
                f"Rubric {rubric.id} {rubric.version} already exists as a version made in the rubric "
                "studio. Give the rubric in config/rubrics.json a different version number.",
            )
        used = db.scalar(
            select(func.count()).select_from(EvaluationRun).where(EvaluationRun.rubric_version_id == row.id)
        )
        if used:
            raise PracticeError(
                409,
                "rubric_changed",
                f"Rubric {rubric.id} {rubric.version} was edited after it was used for scoring. "
                "Increase its version in config/rubrics.json so earlier results stay comparable.",
            )
        row.definition_json = rubric.model_dump(mode="json")
        row.hash = digest
        row.status = rubric.status
    return row


def pick_question(
    pool_mode: str,
    *,
    used: set[str],
    topic: str | None = None,
    difficulty: int | None = None,
    question_id: str | None = None,
) -> SeedQuestion | None:
    pool = [q for q in question_bank() if q.mode == pool_mode and q.id not in used]
    if question_id:
        return next((q for q in pool if q.id == question_id), None)
    if topic:
        pool = [q for q in pool if q.topic == topic] or pool
    if not pool:
        return None
    if difficulty is not None:
        pool.sort(key=lambda q: abs(q.difficulty - difficulty))
    return pool[0]


def add_turn(
    db: Session,
    session: PracticeSession,
    *,
    text: str,
    objectives: list[str],
    difficulty: int,
    rubric_id: str,
    question: SeedQuestion | None = None,
    kind: str | None = None,
    persona: str | None = None,
    slot_id: str | None = None,
    role_level: str | None = None,
) -> Turn:
    last = db.scalar(select(func.max(Turn.ordinal)).where(Turn.session_id == session.id)) or 0
    turn = Turn(
        session_id=session.id,
        ordinal=last + 1,
        question_id=question.id if question else None,
        question_version=question.version if question else None,
        question_text=text,
        question_objectives_json=objectives,
        persona=persona or session.persona,
        difficulty=difficulty,
        rubric_id=rubric_id,
        kind=kind or ("seed" if question else "follow_up"),
        slot_id=slot_id,
        role_level=role_level,
    )
    db.add(turn)
    db.flush()
    return turn


def add_seed_turn(
    db: Session,
    session: PracticeSession,
    question: SeedQuestion,
    *,
    persona: str | None = None,
    slot_id: str | None = None,
) -> Turn:
    # A question with wording for the session's role level is asked in that wording.
    asked, level = question.for_level(session_role_level(session))
    return add_turn(
        db,
        session,
        text=asked.body,
        objectives=list(asked.objectives),
        difficulty=asked.difficulty,
        rubric_id=question.rubric_id,
        question=question,
        persona=persona,
        slot_id=slot_id,
        role_level=level,
    )


def turn_question(turn: Turn) -> SeedQuestion | None:
    """The seed question behind a turn, as it was asked there (in the turn's role wording)."""
    if not (turn.question_id and turn.question_version):
        return None
    question = find_question(turn.question_id, turn.question_version)
    return question.for_level(turn.role_level)[0] if question else None


def presentation_blueprint(setup: dict[str, Any]) -> dict[str, Any]:
    """What the user said they are presenting, as stored on the session."""
    minutes = int(setup["target_minutes"])
    return {
        "title": str(setup["title"]).strip(),
        "purpose": str(setup["purpose"]).strip(),
        "audience": str(setup["audience"]).strip(),
        "outline": str(setup.get("outline") or "").strip(),
        "slide_text": str(setup.get("slide_text") or "").strip(),
        "target_seconds": minutes * 60,
    }


def _presentation_turn(db: Session, session: PracticeSession, p: dict[str, Any]) -> Turn:
    minutes = p["target_seconds"] // 60
    return add_turn(
        db,
        session,
        text=(
            f"Present \u201c{p['title']}\u201d to {p['audience']}. "
            f"You have about {minutes} minute{'' if minutes == 1 else 's'}."
        ),
        objectives=[
            f"Achieve your purpose: {p['purpose']}",
            "Follow the outline you planned" if p["outline"] else "Give the talk a clear shape",
            f"Finish in about {minutes} minute{'' if minutes == 1 else 's'}",
        ],
        difficulty=session.difficulty,
        rubric_id=RUBRIC_PRESENTATION,
        kind="presentation",
    )


def create_session(
    db: Session,
    rubrics: dict[str, RubricDefinition],
    *,
    mode: str,
    topic: str | None,
    difficulty: int,
    question_id: str | None,
    feedback_at_end: bool,
    answer_seconds: int | None,
    usage_cap_usd: float,
    persona: str | None = None,
    presentation: dict[str, Any] | None = None,
    role_level: str | None = None,
) -> PracticeSession:
    spec = MODES.get(mode)
    level = {"role_level": normal_role(role_level)} if normal_role(role_level) else {}
    if spec is None or not spec.listed:
        raise PracticeError(422, "unknown_mode", "That practice mode is not available.")
    if persona is not None and persona not in spec.personas:
        raise PracticeError(422, "unknown_persona", "That interviewer is not available for this mode.")
    if spec.presentation:
        if presentation is None:
            raise PracticeError(
                422, "presentation_required", "Say what you are presenting, to whom and why first."
            )
        version = ensure_rubric_version(db, rubrics[RUBRIC_PRESENTATION])
        setup = presentation_blueprint(presentation)
        session = PracticeSession(
            mode=spec.id,
            persona=spec.persona,
            difficulty=difficulty,
            duration_target_s=setup["target_seconds"],
            feedback_policy="immediate",
            status="ACTIVE",
            rubric_version_id=version.id,
            blueprint_json={
                "topic": None,
                "plan": [],
                "fixed_plan": True,
                "follow_ups": False,
                "answer_seconds": None,
                "presentation": setup,
                **level,
            },
            usage_cap_usd=usage_cap_usd,
        )
        db.add(session)
        db.flush()
        _presentation_turn(db, session, setup)
        return session
    if answer_seconds is not None and answer_seconds not in spec.answer_seconds:
        raise PracticeError(
            422, "invalid_answer_window", "That answer length is not available for this mode."
        )
    if spec.answer_seconds and answer_seconds is None:
        answer_seconds = spec.answer_seconds[len(spec.answer_seconds) // 2]
    question = pick_question(
        spec.plan[0], used=set(), topic=topic, difficulty=difficulty, question_id=question_id
    )
    if question is None:
        raise PracticeError(404, "question_not_found", "No matching question is available.")
    version = ensure_rubric_version(db, rubrics[question.rubric_id])
    delayed = spec.delayed_feedback or (spec.feedback_choice and feedback_at_end)
    session = PracticeSession(
        mode=spec.id,
        persona=persona or spec.persona,
        difficulty=difficulty,
        duration_target_s=spec.default_minutes * 60,
        feedback_policy="end" if delayed else "immediate",
        status="ACTIVE",
        rubric_version_id=version.id,
        blueprint_json={
            "topic": topic,
            "plan": list(spec.plan),
            "fixed_plan": spec.fixed_plan,
            "follow_ups": spec.follow_ups,
            "answer_seconds": answer_seconds,
            **level,
        },
        usage_cap_usd=usage_cap_usd,
    )
    db.add(session)
    db.flush()
    add_seed_turn(db, session, question)
    return session


def create_plan_session(
    db: Session,
    rubrics: dict[str, RubricDefinition],
    *,
    plan_id: str,
    target_role: str,
    slots: list[dict[str, Any]],
    panel: bool,
    difficulty: int,
    minutes: int,
    usage_cap_usd: float,
    role_level: str = "",
) -> PracticeSession:
    """A mock interview that follows an interview plan's question slots, in order.

    Like every full mock interview it holds all feedback until it is finished. The plan's
    role level becomes the session's, so role wording and role weights apply where they exist.
    """
    first = slots[0] if slots else None
    question = latest_question(str(first["question_id"])) if first and first.get("question_id") else None
    level = {"role_level": normal_role(role_level)} if normal_role(role_level) else {}
    if first is None or question is None:
        raise PracticeError(409, "plan_empty", "This interview plan has no question to start with.")
    version = ensure_rubric_version(db, rubrics[question.rubric_id])
    session = PracticeSession(
        mode=MODE_INTERVIEW,
        persona="panel_moderator" if panel else str(first.get("persona") or MODES[MODE_INTERVIEW].persona),
        target_role=target_role[:200],
        difficulty=difficulty,
        duration_target_s=minutes * 60,
        feedback_policy="end",
        status="ACTIVE",
        rubric_version_id=version.id,
        blueprint_json={
            "topic": None,
            "slots": slots,
            "fixed_plan": True,
            "follow_ups": True,
            "answer_seconds": None,
            "panel": panel,
            **level,
        },
        usage_cap_usd=usage_cap_usd,
        plan_id=plan_id,
    )
    db.add(session)
    db.flush()
    add_seed_turn(db, session, question, persona=_slot_persona(first), slot_id=str(first["id"]))
    return session


MODE_BASELINE = "baseline"


def is_baseline(session: PracticeSession) -> bool:
    return session.mode == MODE_BASELINE


def create_baseline_session(
    db: Session, rubrics: dict[str, RubricDefinition], *, usage_cap_usd: float
) -> PracticeSession:
    """The cold-start check: one technical, one leadership and one executive-briefing
    answer, in that order, no follow-ups, all feedback at the end. The questions are
    the same every time, so a later baseline can be compared with an earlier one."""
    spec = MODES[MODE_BASELINE]
    questions = [pick_question(mode, used=set(), difficulty=3) for mode in spec.plan]
    if any(q is None for q in questions):
        raise PracticeError(409, "question_not_found", "The baseline questions are not in the bank.")
    first = questions[0]
    assert first is not None
    version = ensure_rubric_version(db, rubrics[first.rubric_id])
    session = PracticeSession(
        mode=spec.id,
        persona=spec.persona,
        difficulty=3,
        duration_target_s=spec.default_minutes * 60,
        feedback_policy="end",
        status="ACTIVE",
        rubric_version_id=version.id,
        blueprint_json={
            "topic": None,
            "plan": list(spec.plan),
            "fixed_plan": True,
            "follow_ups": False,
            "answer_seconds": None,
            "baseline": True,
            "questions": [q.id for q in questions if q is not None],
        },
        usage_cap_usd=usage_cap_usd,
    )
    db.add(session)
    db.flush()
    add_seed_turn(db, session, first)
    return session


def latest_question(question_id: str) -> SeedQuestion | None:
    matches = [q for q in question_bank() if q.id == question_id]
    return max(matches, key=lambda q: tuple(int(n) for n in q.version.split("."))) if matches else None


def _slot_persona(slot: dict[str, Any]) -> str | None:
    persona = slot.get("persona")
    return str(persona) if persona in PERSONAS else None


def session_slots(session: PracticeSession) -> list[dict[str, Any]] | None:
    """The interview-plan slots this session follows, or None for an ordinary session."""
    slots = (session.blueprint_json or {}).get("slots")
    return list(slots) if isinstance(slots, list) else None


def used_slot_ids(db: Session, session_id: str) -> set[str]:
    rows = db.scalars(select(Turn.slot_id).where(Turn.session_id == session_id))
    return {r for r in rows if r}


def next_slot(db: Session, session: PracticeSession) -> dict[str, Any] | None:
    used = used_slot_ids(db, session.id)
    return next((s for s in session_slots(session) or [] if s.get("id") not in used), None)


def add_slot_turn(
    db: Session, session: PracticeSession, slot: dict[str, Any], rubrics: dict[str, RubricDefinition]
) -> Turn:
    """Add the seed question a plan slot names."""
    question = latest_question(str(slot.get("question_id")))
    if question is None:
        raise PracticeError(409, "question_not_found", "A planned question is no longer in the bank.")
    ensure_rubric_version(db, rubrics[question.rubric_id])
    return add_seed_turn(db, session, question, persona=_slot_persona(slot), slot_id=str(slot["id"]))


def opening_turn(turns: list[Turn], turn: Turn) -> Turn:
    """The question a follow-up chain started from (the turn itself when it is not a follow-up)."""
    opener = turn
    for t in turns:
        if t.ordinal > turn.ordinal:
            break
        if t.kind != "follow_up":
            opener = t
    return opener


def turn_answer_seconds(session: PracticeSession, turn: Turn) -> int | None:
    """How long the answer is meant to take: the question's own time, else the session's."""
    if turn.kind == "presentation":
        return None
    question = turn_question(turn)
    if question is not None and question.answer_seconds:
        return question.answer_seconds
    value = (session.blueprint_json or {}).get("answer_seconds")
    return int(value) if value else None


def session_turns(db: Session, session_id: str) -> list[Turn]:
    return list(db.scalars(select(Turn).where(Turn.session_id == session_id).order_by(Turn.ordinal)))


def used_question_ids(db: Session, session_id: str) -> set[str]:
    rows = db.scalars(select(Turn.question_id).where(Turn.session_id == session_id))
    return {r for r in rows if r}


def _plan(session: PracticeSession) -> tuple[list[str], bool]:
    blueprint = session.blueprint_json or {}
    plan = blueprint.get("plan")
    return list(plan) if plan is not None else [MODE_TECHNICAL], bool(blueprint.get("fixed_plan"))


def next_seed_question(db: Session, session: PracticeSession) -> SeedQuestion | None:
    """The next seed question for this session, or None when its plan is covered.

    Sessions that follow an interview plan use ``next_slot`` instead.
    """
    plan, fixed = _plan(session)
    used = used_question_ids(db, session.id)
    if session_slots(session) is not None or not plan:
        return None
    if fixed:
        if len(used) >= len(plan):
            return None
        pool_mode = plan[len(used)]
    else:
        pool_mode = plan[0]
    return pick_question(
        pool_mode,
        used=used,
        topic=(session.blueprint_json or {}).get("topic"),
        difficulty=session.difficulty,
    )


def questions_remaining(db: Session, session: PracticeSession) -> int:
    slots = session_slots(session)
    if slots is not None:
        used_slots = used_slot_ids(db, session.id)
        return sum(1 for s in slots if s.get("id") not in used_slots)
    plan, fixed = _plan(session)
    used = used_question_ids(db, session.id)
    if fixed or not plan:
        return max(len(plan) - len(used), 0)
    return sum(1 for q in question_bank() if q.mode == plan[0] and q.id not in used)


def trailing_follow_ups(turns: list[Turn]) -> int:
    n = 0
    for t in reversed(turns):
        if t.kind != "follow_up":
            break
        n += 1
    return n


def follow_up_available(session: PracticeSession, turns: list[Turn]) -> bool:
    follow_ups = bool((session.blueprint_json or {}).get("follow_ups", True))
    return follow_ups and bool(turns) and trailing_follow_ups(turns) < MAX_CONSECUTIVE_FOLLOW_UPS


def turn_is_open(db: Session, turn: Turn) -> bool:
    """True while the question still needs an answer: nothing usable was submitted and it
    was not skipped."""
    if turn.status == "SKIPPED":
        return False
    if turn.status == "QUESTION_READY" or not turn.active_attempt_id:
        return True
    attempt = db.get(Attempt, turn.active_attempt_id)
    return attempt is None or attempt.status == "FAILED"


def next_kind(db: Session, session: PracticeSession, turns: list[Turn]) -> str | None:
    """What the next question will be once the current one is answered or skipped.

    A full mock interview alternates a seed question with one follow-up; other modes
    move to the next seed question and offer follow-ups on request.
    """
    if session.status != "ACTIVE" or not turns:
        return None
    _, fixed = _plan(session)
    last = turns[-1]
    if (
        fixed
        and last.kind != "follow_up"
        and last.status != "SKIPPED"
        and follow_up_available(session, turns)
    ):
        return "follow_up"
    return "new" if questions_remaining(db, session) > 0 else None


def require_active(session: PracticeSession) -> None:
    if session.status == "PAUSED":
        raise PracticeError(409, "session_paused", "This session is paused. Resume it to continue.")
    if session.status != "ACTIVE":
        raise PracticeError(409, "session_not_active", "This session has ended.")


def session_role_level(session: PracticeSession) -> str:
    """The role level this session is practised at ("" when none was chosen). It selects a
    rubric's weights for that level and a question's wording for it, where they exist."""
    return normal_role((session.blueprint_json or {}).get("role_level"))


def feedback_deferred(session: PracticeSession) -> bool:
    """True while a delayed-feedback session is still running: nothing is evaluated yet."""
    return session.feedback_policy == "end" and session.status != "COMPLETED"


def pause_session(session: PracticeSession) -> None:
    session.status = _move("session", session.status, "PAUSED")


def resume_session(session: PracticeSession) -> None:
    session.status = _move("session", session.status, "ACTIVE")


def finish_session(db: Session, session: PracticeSession) -> list[Attempt]:
    """End the session and return the answers whose evaluation was deferred until now."""
    session.status = _move("session", session.status, "COMPLETED")
    session.ended_at = datetime.now(UTC)
    deferred: list[Attempt] = []
    for turn in session_turns(db, session.id):
        attempt = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
        if attempt is None or attempt.status != "TRANSCRIBED" or attempt.error_code:
            continue
        done = db.scalar(
            select(func.count())
            .select_from(EvaluationRun)
            .where(EvaluationRun.attempt_id == attempt.id, EvaluationRun.status == "completed")
        )
        if not done:
            begin_evaluation(attempt)
            deferred.append(attempt)
    return deferred


def skip_turn(db: Session, turn: Turn) -> None:
    active = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
    if active is not None and active.status != "FAILED":
        raise PracticeError(409, "already_answered", "This question already has an answer.")
    turn.status = _move("turn", turn.status, "SKIPPED")


def _move(kind: str, current: str, target: str) -> str:
    try:
        return state.check(kind, current, target)
    except state.InvalidTransition as exc:
        raise PracticeError(409, "invalid_state", f"This {kind} cannot do that right now.") from exc


def session_storage_keys(db: Session, session_id: str) -> list[str]:
    rows = db.execute(
        select(AudioAsset.storage_key, AudioAsset.normalized_key)
        .join(Attempt, Attempt.id == AudioAsset.attempt_id)
        .join(Turn, Turn.id == Attempt.turn_id)
        .where(Turn.session_id == session_id)
    ).all()
    return [k for row in rows for k in row if k]


def delete_session_rows(db: Session, session: PracticeSession) -> list[str]:
    """Delete a session and everything derived from it. Returns media keys to remove.

    Foreign keys cascade from the session to turns, attempts, recordings, transcripts,
    metrics, evidence, evaluations, reports, jobs and events.
    """
    keys = session_storage_keys(db, session.id)
    turn_ids = [t.id for t in session_turns(db, session.id)]
    if turn_ids:
        db.execute(
            delete(IdempotencyRecord).where(IdempotencyRecord.scope.in_([f"attempt:{t}" for t in turn_ids]))
        )
    db.delete(session)
    db.flush()
    return keys


# --- Attempts ------------------------------------------------------------------------


def segment_text(text: str) -> list[Segment]:
    """Split a typed answer into sentence-sized segments so evidence can point at them."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip()]
    return [Segment(id=f"seg-{i}", start_ms=None, end_ms=None, text=p) for i, p in enumerate(parts)]


def idempotent_get(db: Session, scope: str, key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    row = db.scalar(
        select(IdempotencyRecord).where(IdempotencyRecord.scope == scope, IdempotencyRecord.key == key)
    )
    return dict(row.response_json) if row else None


def idempotent_put(db: Session, scope: str, key: str | None, response: dict[str, Any]) -> None:
    if key:
        db.add(IdempotencyRecord(scope=scope, key=key[:120], response_json=response))


def _new_attempt(db: Session, turn: Turn, input_mode: str, status: str) -> Attempt:
    previous = turn.active_attempt_id
    attempt = Attempt(turn_id=turn.id, input_mode=input_mode, status=status, parent_attempt_id=previous)
    db.add(attempt)
    db.flush()
    turn.active_attempt_id = attempt.id
    turn.status = state.check("turn", turn.status, "ANSWERED")
    return attempt


def create_text_attempt(
    db: Session, turn: Turn, text: str, *, deferred: bool = False
) -> tuple[Attempt, Transcript]:
    clean = text.strip()
    if not clean:
        raise PracticeError(422, "empty_answer", "The answer is empty.")
    if len(clean) > MAX_TEXT_CHARS:
        raise PracticeError(413, "too_long", "Typed answers are limited to 20,000 characters.")
    segments = segment_text(clean)
    attempt = _new_attempt(db, turn, "text", "TRANSCRIBED" if deferred else "EVALUATING")
    transcript = Transcript(
        attempt_id=attempt.id,
        revision=1,
        origin="text_input",
        text=clean,
        segments_json=[s.model_dump() for s in segments],
    )
    db.add(transcript)
    db.flush()
    attempt.selected_transcript_id = transcript.id
    return attempt, transcript


def create_voice_attempt(
    db: Session, turn: Turn, *, storage_key: str, mime: str, sha256: str, size: int
) -> tuple[Attempt, AudioAsset]:
    attempt = _new_attempt(db, turn, "voice", "UPLOADED")
    audio = AudioAsset(
        attempt_id=attempt.id, storage_key=storage_key, mime=mime[:60], sha256=sha256, bytes=size
    )
    db.add(audio)
    db.flush()
    return attempt, audio


def selected_transcript(db: Session, attempt: Attempt) -> Transcript | None:
    if not attempt.selected_transcript_id:
        return None
    return db.get(Transcript, attempt.selected_transcript_id)


def revise_transcript(db: Session, attempt: Attempt, edits: dict[str, str]) -> Transcript:
    """Create a new transcript revision with corrected segment text.

    The recording, the ASR transcript and the delivery metrics are never changed by
    an edit. Edited segments keep their time range but lose word timings and are
    flagged, so evidence quoting them is shown as corrected text.
    """
    if attempt.status not in ("TRANSCRIBED", "EVALUATED"):
        raise PracticeError(
            409, "attempt_busy", "Wait for processing to finish before correcting the transcript."
        )
    current = selected_transcript(db, attempt)
    if current is None:
        raise PracticeError(409, "no_transcript", "This attempt has no transcript yet.")
    segments = [Segment.model_validate(s) for s in current.segments_json]
    known = {s.id for s in segments}
    unknown = set(edits) - known
    if unknown:
        raise PracticeError(422, "unknown_segment", "A corrected segment does not exist in the transcript.")
    changed = False
    revised: list[Segment] = []
    for s in segments:
        new_text = edits.get(s.id)
        if new_text is not None and new_text.strip() != s.text:
            if len(new_text) > 4000:
                raise PracticeError(413, "too_long", "A corrected segment is too long.")
            revised.append(s.model_copy(update={"text": new_text.strip(), "words": [], "edited": True}))
            changed = True
        else:
            revised.append(s)
    if not changed:
        return current
    last = db.scalar(select(func.max(Transcript.revision)).where(Transcript.attempt_id == attempt.id)) or 0
    row = Transcript(
        attempt_id=attempt.id,
        revision=last + 1,
        parent_id=current.id,
        origin="user_edit",
        text=" ".join(s.text for s in revised if s.text),
        segments_json=[s.model_dump() for s in revised],
    )
    db.add(row)
    db.flush()
    attempt.selected_transcript_id = row.id
    return row


def begin_evaluation(attempt: Attempt) -> None:
    attempt.status = state.check("attempt", attempt.status, "EVALUATING")
    attempt.error_code = None
