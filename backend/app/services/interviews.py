"""Interview lab: job description mapping, interview plans, coverage and readiness
(spec 4, 9, 15 Phase 2). The rules live in ``app.domain.blueprint``; this module does
the model call and the database work.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import prompts
from app.agents.gateway import AgentCall, AgentOutcome
from app.agents.runner import USAGE_CAP_ERROR
from app.agents.schemas.base import to_sdk_schema
from app.agents.schemas.planner import PlannerOutput
from app.db.models import Attempt, InterviewPlan, PracticeSession, Story, Turn
from app.domain import blueprint
from app.domain.blueprint import Competency, TurnFact
from app.personas import persona_label
from app.questions import question_bank
from app.services.context import AppContext
from app.services.library import aware, latest_run
from app.services.practice import feedback_deferred
from app.settings import AgentRole
from app.taxonomy import taxonomy

MAX_JD_CHARS = 20_000


async def map_job_description(
    ctx: AppContext, text: str, *, use_model: bool
) -> tuple[list[Competency], str, bool, list[str]]:
    """Returns (competencies, mapper, is_fixture, notes).

    The keyword mapping is always available. When the model is asked, only items the
    application can verify are kept; if none survive, the keyword mapping is used.
    """
    notes: list[str] = []
    if use_model:
        topics = [
            {"id": t.id, "name": t.name, "domain": d.name} for d in taxonomy().domains for t in d.topics
        ]
        result = await ctx.runner.run(
            AgentCall(
                role=AgentRole.SESSION_PLANNER,
                system_prompt=prompts.PLANNER_PROMPT,
                user_payload=json.dumps({"topics": topics, "job_description": text}, ensure_ascii=False),
                schema=to_sdk_schema(PlannerOutput),
                prompt_version=prompts.PLANNER_VERSION,
            ),
            None,
        )
        try:
            parsed = PlannerOutput.model_validate(result.output) if result.ok else None
        except ValidationError:
            parsed = None
        if parsed is None:
            if result.error == USAGE_CAP_ERROR:
                notes.append("Claude was not asked: the daily usage guard was reached.")
            elif result.outcome is AgentOutcome.USAGE_LIMITED:
                notes.append("Claude was not asked: your Claude plan usage limit was reached.")
            else:
                notes.append("Claude did not return a usable mapping.")
        else:
            kept, rejected = blueprint.verify_model_items(
                [(i.topic_id, i.requirement, i.importance) for i in parsed.items], text, taxonomy()
            )
            if rejected:
                notes.append(
                    f"{rejected} suggested requirement(s) were dropped: the topic is not in the catalog "
                    "or the quote is not in the job description word for word."
                )
            if result.tool_attempts:
                notes.append("The planner tried to use tools; the attempts were blocked.")
            if kept:
                return kept, "model", result.is_fixture, notes
        notes.append("The built-in keyword mapping was used instead.")
    return blueprint.map_keywords(text, taxonomy()), "keywords", False, notes


def create_plan(
    db: Session,
    *,
    target_role: str,
    role_level: str,
    style: str,
    minutes: int,
    difficulty: int,
    text: str,
    competencies: list[Competency],
    mapper: str,
    is_fixture: bool,
    notes: list[str],
) -> InterviewPlan:
    slots = blueprint.build_blueprint(
        competencies, question_bank(), minutes=minutes, difficulty=difficulty, panel=style == "panel"
    )
    plan = InterviewPlan(
        target_role=target_role.strip(),
        role_level=role_level.strip(),
        style=style,
        minutes=minutes,
        difficulty=difficulty,
        jd_text=text,
        jd_sha256=hashlib.sha256(text.encode()).hexdigest(),
        mapper=mapper,
        is_fixture=is_fixture,
        mapping_json=[c.as_json() for c in competencies],
        blueprint_json=slots,
        notes_json=notes,
    )
    db.add(plan)
    db.flush()
    return plan


def plan_sessions(db: Session, plan_id: str) -> list[PracticeSession]:
    return list(
        db.scalars(
            select(PracticeSession)
            .where(PracticeSession.plan_id == plan_id)
            .order_by(PracticeSession.created_at, PracticeSession.id)
        )
    )


def _turn_facts(db: Session, sessions: list[PracticeSession]) -> tuple[list[TurnFact], dict[str, int]]:
    facts: list[TurnFact] = []
    answered_by_session: dict[str, int] = {}
    for session in sessions:
        # While this session holds its feedback, nothing a judge produced leaves the server.
        hidden = feedback_deferred(session)
        answered_by_session[session.id] = 0
        for turn in db.scalars(select(Turn).where(Turn.session_id == session.id).order_by(Turn.ordinal)):
            attempt = db.get(Attempt, turn.active_attempt_id) if turn.active_attempt_id else None
            answered = attempt is not None and attempt.status != "FAILED"
            answered_by_session[session.id] += int(answered)
            if not turn.slot_id:
                continue
            run = latest_run(db, attempt.id) if attempt is not None and answered and not hidden else None
            if run is not None and run.invalidated_reason:
                run = None  # feedback that cited a deleted source does not count toward readiness
            facts.append(
                TurnFact(
                    slot_id=turn.slot_id,
                    kind=turn.kind,
                    skipped=turn.status == "SKIPPED",
                    answered=answered,
                    evaluated=run is not None,
                    score=run.final_score if run is not None else None,
                    is_fixture=bool(run and run.is_fixture),
                )
            )
    return facts, answered_by_session


def plan_summary(db: Session, plan: InterviewPlan) -> dict[str, Any]:
    sessions = plan_sessions(db, plan.id)
    return {
        "id": plan.id,
        "target_role": plan.target_role,
        "role_level": plan.role_level,
        "style": plan.style,
        "minutes": plan.minutes,
        "created_at": aware(plan.created_at).isoformat(),
        "competency_count": len(plan.mapping_json or []),
        "question_count": len(plan.blueprint_json or []),
        "session_count": len(sessions),
    }


def plan_detail(db: Session, plan: InterviewPlan) -> dict[str, Any]:
    competencies = [dict(c) for c in plan.mapping_json or []]
    slots = [dict(s) for s in plan.blueprint_json or []]
    sessions = plan_sessions(db, plan.id)
    facts, answered = _turn_facts(db, sessions)
    rows = {r["topic_id"]: r for r in blueprint.coverage(competencies, slots, facts)}
    stories = list(db.scalars(select(Story).order_by(Story.title, Story.id)))
    names = {c["topic_id"]: c["name"] for c in competencies}
    bank = question_bank()
    finished = [s for s in sessions if s.status == "COMPLETED"]
    return {
        **plan_summary(db, plan),
        "difficulty": plan.difficulty,
        "mapper": plan.mapper,
        "is_fixture": plan.is_fixture,
        "notes": list(plan.notes_json or []),
        "job_description": plan.jd_text,
        "competencies": [
            {
                **c,
                "bank_questions": sum(
                    1
                    for q in bank
                    if c["topic_id"] in q.tags and q.mode in blueprint.INTERVIEW_QUESTION_MODES
                ),
                "stories": [
                    {"id": s.id, "title": s.title} for s in stories if c["topic_id"] in (s.tags_json or [])
                ],
                "coverage": rows[c["topic_id"]],
            }
            for c in competencies
        ],
        "slots": [
            {
                "id": s["id"],
                "kind": s["kind"],
                "competency_id": s.get("competency_id"),
                "competency_name": names.get(s.get("competency_id"), "General opener"),
                "persona_label": persona_label(str(s.get("persona") or "")),
                "question_mode": s.get("question_mode"),
                "difficulty": s.get("difficulty"),
                "rubric_id": s.get("rubric_id"),
            }
            for s in slots
        ],
        "sessions": [
            {
                "id": s.id,
                "status": s.status,
                "created_at": aware(s.created_at).isoformat(),
                "ended_at": aware(s.ended_at).isoformat() if s.ended_at else None,
                "answered_count": answered.get(s.id, 0),
            }
            for s in sessions
        ],
        "readiness": {
            "finished_sessions": len(finished),
            # Gaps are only meaningful once an interview has been finished and judged.
            "gaps": blueprint.readiness_gaps(competencies, list(rows.values())) if finished else [],
        },
    }


def delete_plan(db: Session, plan: InterviewPlan) -> int:
    """Delete a plan and its pasted job description. Sessions already run are kept."""
    sessions = plan_sessions(db, plan.id)
    for session in sessions:
        session.plan_id = None
    db.delete(plan)
    db.flush()
    return len(sessions)
