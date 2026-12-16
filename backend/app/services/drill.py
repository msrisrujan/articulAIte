"""The articulation trainer (ADR 0011): one prompt, several rounds, one focus per round.

A drill is an ordinary practice session in mode ``articulation_drill`` with one turn of
kind ``drill``; each round is an attempt at that turn, so recording, transcription,
measurement, judging and coaching are the same pipeline as everywhere else. What is new
lives on the session's blueprint (``blueprint_json["drill"]``): the prompt's origin, the
answer structure, each round's time window and the focus the speaker chose per round.
The focus rules and the checks are pure code in ``app/domain/drill``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Attempt,
    AudioAsset,
    MetricRun,
    PracticeSession,
    Report,
    RubricVersion,
    Transcript,
    Turn,
)
from app.domain import drill as rules
from app.domain import wording
from app.drill_prompts import prompt_deck
from app.modes import MODES
from app.rubrics.registry import RubricDefinition
from app.services import practice
from app.services.library import latest_run
from app.services.practice import PracticeError

MODE = "articulation_drill"
RUBRIC = "impromptu"
KIND = "drill"
BUSY = ("UPLOADED", "PROCESSING", "EVALUATING")
METRICS = ("response_duration", "gross_wpm", "filler_count", "filler_rate", "repetitions", "pause_ratio")


def is_drill(session: PracticeSession) -> bool:
    return session.mode == MODE


def _config(session: PracticeSession) -> dict[str, Any]:
    return dict((session.blueprint_json or {}).get("drill") or {})


def create_drill(
    db: Session,
    rubrics: dict[str, RubricDefinition],
    *,
    prompt_id: str | None,
    prompt_text: str | None,
    framework: str,
    rounds: int,
    first_seconds: int,
    ladder: str,
    usage_cap_usd: float,
) -> PracticeSession:
    """Start a drill on a prompt from the deck (``prompt_id``) or the speaker's own."""
    if framework not in rules.FRAMEWORKS:
        raise PracticeError(422, "unknown_framework", "That answer structure is not available.")
    if ladder not in rules.LADDERS:
        raise PracticeError(422, "unknown_ladder", "That round plan is not available.")
    if first_seconds not in rules.WINDOWS:
        raise PracticeError(422, "invalid_answer_window", "That answer length is not available.")
    if not rules.MIN_ROUNDS <= rounds <= rules.MAX_ROUNDS:
        raise PracticeError(422, "invalid_rounds", "Choose between 2 and 6 rounds.")
    if prompt_id:
        found = prompt_deck().get(prompt_id)
        if found is None:
            raise PracticeError(404, "prompt_not_found", "That prompt is not in the deck.")
        text, source = found.text, "deck"
    else:
        text, source = " ".join((prompt_text or "").split()), "own"
        if len(text) < 5:
            raise PracticeError(422, "prompt_required", "Write the prompt you want to practise.")
    spec = MODES[MODE]
    version = practice.ensure_rubric_version(db, rubrics[RUBRIC])
    windows = rules.round_windows(first_seconds, rounds, ladder)
    session = PracticeSession(
        mode=MODE,
        persona=spec.persona,
        difficulty=3,
        duration_target_s=max(spec.default_minutes * 60, sum(windows) * 3),
        feedback_policy="immediate",
        status="ACTIVE",
        rubric_version_id=version.id,
        blueprint_json={
            "topic": None,
            "plan": [],
            "fixed_plan": True,
            "follow_ups": False,
            "answer_seconds": first_seconds,
            "drill": {
                "prompt_source": source,
                "prompt_id": prompt_id if source == "deck" else None,
                "framework": framework,
                "ladder": ladder,
                "rounds": rounds,
                "windows": windows,
                "focus": {},
            },
        },
        usage_cap_usd=usage_cap_usd,
    )
    db.add(session)
    db.flush()
    practice.add_turn(
        db,
        session,
        text=text,
        objectives=rules.framework_objectives(framework),
        difficulty=3,
        rubric_id=RUBRIC,
        kind=KIND,
    )
    return session


def drill_turn(db: Session, session: PracticeSession) -> Turn:
    turn = practice.session_turns(db, session.id)[0]
    assert turn.kind == KIND
    return turn


def _attempts(db: Session, turn_id: str) -> list[Attempt]:
    """The rounds so far: every attempt that did not fail, oldest first."""
    rows = db.scalars(
        select(Attempt).where(Attempt.turn_id == turn_id).order_by(Attempt.created_at, Attempt.id)
    )
    return [a for a in rows if a.status != "FAILED"]


def windows(session: PracticeSession) -> list[int]:
    cfg = _config(session)
    return [
        int(w)
        for w in cfg.get("windows") or [int((session.blueprint_json or {}).get("answer_seconds") or 60)]
    ]


def attempt_window(db: Session, session: PracticeSession, turn: Turn, attempt_id: str) -> int | None:
    """The time window of the round an attempt belongs to (what the judges are told)."""
    ids = [a.id for a in _attempts(db, turn.id)]
    number = ids.index(attempt_id) + 1 if attempt_id in ids else len(ids) + 1
    return rules.window_for(windows(session), number)


def set_focus(db: Session, session: PracticeSession, number: int, focus_id: str | None) -> None:
    """Choose the focus for the next round, before it is recorded."""
    practice.require_active(session)
    turn = drill_turn(db, session)
    done = _attempts(db, turn.id)
    if number != len(done) + 1 or number < 2:
        raise PracticeError(409, "not_next_round", "A focus can only be chosen for the next round.")
    if focus_id is not None and focus_id not in rules.FOCI:
        raise PracticeError(422, "unknown_focus", "That focus is not available.")
    cfg = _config(session)
    focus = dict(cfg.get("focus") or {})
    if focus_id is None:
        focus.pop(str(number), None)
    else:
        focus[str(number)] = focus_id
    cfg["focus"] = focus
    session.blueprint_json = {**(session.blueprint_json or {}), "drill": cfg}


def add_round(session: PracticeSession) -> None:
    practice.require_active(session)
    cfg = _config(session)
    if int(cfg.get("rounds", 0)) >= rules.MAX_EXTRA_ROUNDS:
        raise PracticeError(409, "too_many_rounds", f"A drill has at most {rules.MAX_EXTRA_ROUNDS} rounds.")
    cfg["rounds"] = int(cfg.get("rounds", 0)) + 1
    session.blueprint_json = {**(session.blueprint_json or {}), "drill": cfg}


# --- Read model -------------------------------------------------------------------------


def _facts(
    db: Session, attempt: Attempt, number: int, window: int
) -> tuple[rules.RoundFacts, dict[str, Any]]:
    """What was stored for one judged round, and the parts of its report the screen shows."""
    run = latest_run(db, attempt.id)
    report: dict[str, Any] = {}
    rubric = ""
    if run is not None:
        row = db.scalar(select(Report).where(Report.run_id == run.id))
        report = dict(row.content_json) if row else {}
        version = db.get(RubricVersion, run.rubric_version_id)
        rubric = f"{version.rubric_id}@{version.semver}" if version else run.rubric_version_id
    audio = db.scalar(select(AudioAsset).where(AudioAsset.attempt_id == attempt.id))
    mrun = db.scalar(select(MetricRun).where(MetricRun.audio_id == audio.id)) if audio else None
    stored = dict(mrun.values_json) if mrun else {}
    metrics: dict[str, float | None] = {}
    for m in METRICS:
        v = (stored.get(m) or {}).get("value")
        metrics[m] = float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None
    # Word choice is counted in the transcript the judges read (a corrected one if the
    # speaker fixed recognition mistakes), so it matches the feedback beside it.
    tid = (run.transcript_id if run else None) or attempt.selected_transcript_id
    transcript = db.get(Transcript, tid) if tid else None
    words = wording.analyze(transcript.text) if transcript else None
    wjson = words.as_json() if words else {}
    if words:
        wjson["top_opener_count"] = words.top_opener_count
    criteria = {str(c["id"]): c.get("score") for c in report.get("criteria", []) if c.get("applicable")}
    facts = rules.RoundFacts(
        number=number,
        window_s=window,
        input_mode=attempt.input_mode,
        is_fixture=bool(run.is_fixture) if run else False,
        rubric=rubric,
        final=run.final_score if run else None,
        criteria=criteria,
        metrics=metrics,
        wording=wjson,
    )
    return facts, report


def _focus_json(focus_id: str | None) -> dict[str, Any] | None:
    f = rules.FOCI.get(focus_id or "")
    return {"id": f.id, "label": f.label, "instruction": f.instruction} if f else None


def drill_view(db: Session, session: PracticeSession) -> dict[str, Any]:
    if practice.feedback_deferred(session):  # never the case for a drill; never leak if it were
        raise PracticeError(409, "feedback_deferred", "Feedback for this session is held until it ends.")
    cfg = _config(session)
    turn = drill_turn(db, session)
    plan = windows(session)
    framework = rules.FRAMEWORKS[cfg.get("framework", "free")]
    chosen: dict[str, str] = dict(cfg.get("focus") or {})
    rounds: list[dict[str, Any]] = []
    judged: list[rules.RoundFacts] = []
    names: dict[str, str] = {}
    for number, attempt in enumerate(_attempts(db, turn.id), start=1):
        window = rules.window_for(plan, number)
        focus_id = chosen.get(str(number))
        item: dict[str, Any] = {
            "number": number,
            "attempt_id": attempt.id,
            "status": attempt.status,
            "input_mode": attempt.input_mode,
            "window_s": window,
            "focus": _focus_json(focus_id),
            "focus_result": None,
            "is_fixture": False,
            "final_score": None,
            "criteria": {},
            "metrics": {},
            "wording": None,
            "outline": [],
            "headline": None,
        }
        if attempt.status == "EVALUATED":
            facts, report = _facts(db, attempt, number, window)
            names.update({str(c["id"]): str(c.get("name", c["id"])) for c in report.get("criteria", [])})
            coach = report.get("coach") or {}
            item.update(
                is_fixture=facts.is_fixture,
                final_score=facts.final,
                criteria=facts.criteria,
                metrics=facts.metrics,
                wording=facts.wording or None,
                outline=list(coach.get("stronger_answer_outline") or []),
                headline=coach.get("headline"),
            )
            prev = judged[-1] if judged and judged[-1].number == number - 1 else None
            if focus_id and prev is not None:
                r = rules.check(focus_id, prev, facts)
                item["focus_result"] = {
                    "status": r.status,
                    "before": r.before,
                    "after": r.after,
                    "detail": r.detail,
                }
            judged.append(facts)
        rounds.append(item)
    planned = int(cfg.get("rounds", len(plan)))
    last = rounds[-1] if rounds else None
    settled = last is None or last["status"] not in BUSY
    next_round: dict[str, Any] | None = None
    if session.status == "ACTIVE" and settled and len(rounds) < planned:
        number = len(rounds) + 1
        last_facts = judged[-1] if judged and judged[-1].number == number - 1 else None
        next_round = {
            "number": number,
            "window_s": rules.window_for(plan, number),
            "chosen_focus": chosen.get(str(number)),
            "suggestions": [
                {
                    "id": s.focus.id,
                    "label": s.focus.label,
                    "instruction": s.focus.instruction,
                    "reason": s.reason,
                    "recommended": s.recommended,
                }
                for s in rules.suggest(last_facts)
            ],
        }
    cfg_source = cfg.get("prompt_source", "own")
    return {
        "session_id": session.id,
        "turn_id": turn.id,
        "status": session.status,
        "prompt": turn.question_text,
        "prompt_source": cfg_source,
        "framework": {
            "id": framework.id,
            "name": framework.name,
            "best_for": framework.best_for,
            "steps": [{"label": label, "hint": hint} for label, hint in framework.steps],
        },
        "ladder": cfg.get("ladder", "steady"),
        "planned_rounds": planned,
        "can_add_round": session.status == "ACTIVE" and planned < rules.MAX_EXTRA_ROUNDS,
        "rounds": rounds,
        "next_round": next_round,
        "criterion_names": names,
    }


def recent_drills(db: Session, limit: int = 10) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(PracticeSession)
        .where(PracticeSession.mode == MODE)
        .order_by(PracticeSession.created_at.desc())
        .limit(limit)
    )
    out = []
    for s in rows:
        turn = practice.session_turns(db, s.id)
        if not turn:
            continue
        out.append(
            {
                "session_id": s.id,
                "prompt": turn[0].question_text,
                "status": s.status,
                "rounds": len(_attempts(db, turn[0].id)),
                "planned_rounds": int(_config(s).get("rounds", 0)),
                "created_at": s.created_at.isoformat(),
            }
        )
    return out
