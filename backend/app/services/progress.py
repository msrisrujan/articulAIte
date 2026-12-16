"""Progress, baseline, goals and the daily plan (spec section 8). Database reads and the
small amount of state a plan needs; every number comes from ``app.domain``.

Nothing here calls a model. Answers from a session that is still holding its feedback,
and feedback that cited a deleted source, are left out everywhere.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Attempt,
    EvaluationRun,
    Goal,
    InterviewPlan,
    PracticePlan,
    PracticeSession,
    Report,
    RubricVersion,
    Turn,
)
from app.domain import planner, progress
from app.domain.planner import GoalInfo, QuestionInfo
from app.domain.progress import AnswerFact
from app.modes import MODES
from app.questions import question_bank
from app.rubrics.registry import RubricDefinition
from app.services import interviews, practice
from app.services.library import active_seconds, aware
from app.services.practice import PracticeError
from app.services.profile import get_profile
from app.taxonomy import taxonomy

PRESENTATION_MODE = "presentation_rehearsal"
PERIODS = (7, 30, 90)


def local_today() -> date:
    """Today on this computer's clock. The app is local and single-user."""
    return datetime.now().astimezone().date()


# --- Facts ---------------------------------------------------------------------------------


def _question_context(
    db: Session, session: PracticeSession, turns: list[Turn], turn: Turn
) -> tuple[str, str | None, str]:
    """(kind of question, main topic, role level) for a turn. A follow-up belongs with the
    question it follows; a generated opener with its plan slot and its plan's role level.
    A rehearsed presentation has no role level."""
    opener = practice.opening_turn(turns, turn)
    if opener.kind == "presentation":
        return PRESENTATION_MODE, None, ""
    q = practice.turn_question(opener)  # in the role wording it was asked in, if any
    if q is not None:
        return q.mode, q.tags[0], progress.normal_level(q.role_level)
    plan = db.get(InterviewPlan, session.plan_id) if session.plan_id else None
    level = progress.normal_level(plan.role_level if plan else "")
    if opener.slot_id:
        slot = next((s for s in practice.session_slots(session) or [] if s.get("id") == opener.slot_id), None)
        if slot is not None:
            topic = str(slot.get("competency_id") or "") or None
            return str(slot.get("question_mode") or session.mode), topic, level
    return session.mode, None, level


def collect_facts(db: Session) -> list[AnswerFact]:
    """Every judged answer that may be shown and compared, oldest first."""
    facts: list[AnswerFact] = []
    versions: dict[str, RubricVersion | None] = {}
    for session in db.scalars(select(PracticeSession).order_by(PracticeSession.created_at)):
        if practice.feedback_deferred(session):
            continue  # nothing judged leaves a session that is holding its feedback
        turns = practice.session_turns(db, session.id)
        for turn in turns:
            mode, topic, level = _question_context(db, session, turns, turn)
            attempts = db.scalars(
                select(Attempt).where(Attempt.turn_id == turn.id).order_by(Attempt.created_at, Attempt.id)
            )
            for attempt in attempts:
                run = db.scalar(
                    select(EvaluationRun)
                    .where(EvaluationRun.attempt_id == attempt.id, EvaluationRun.status == "completed")
                    .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id)
                    .limit(1)
                )
                if run is None or run.invalidated_reason:
                    continue
                if run.rubric_version_id not in versions:
                    versions[run.rubric_version_id] = db.get(RubricVersion, run.rubric_version_id)
                version = versions[run.rubric_version_id]
                row = db.scalar(select(Report).where(Report.run_id == run.id))
                if version is None or row is None:
                    continue
                report = dict(row.content_json)
                score = report.get("score") or {}
                criteria = [c for c in report.get("criteria", []) if c.get("applicable")]
                opener = practice.opening_turn(turns, turn)
                # Role weights change what the overall score means, so answers scored with
                # them are a line of their own, named for the level.
                weights = progress.normal_level((report.get("rubric") or {}).get("role_level"))
                facts.append(
                    AnswerFact(
                        attempt_id=attempt.id,
                        turn_id=turn.id,
                        session_id=session.id,
                        at=aware(attempt.created_at),
                        question_mode=mode,
                        question_id=opener.question_id if turn.kind == "seed" else None,
                        rubric_id=version.rubric_id,
                        rubric_version=f"{version.semver} ({weights} weights)" if weights else version.semver,
                        input_mode=attempt.input_mode,
                        is_fixture=run.is_fixture,
                        final=run.final_score,
                        coverage=run.coverage,
                        cap_applied=bool(score.get("cap_applied")),
                        criteria={str(c["id"]): c.get("score") for c in criteria},
                        criterion_names={str(c["id"]): str(c.get("name", c["id"])) for c in criteria},
                        topic_id=topic,
                        baseline=practice.is_baseline(session),
                        confirmed_errors=sum(
                            1 for e in report.get("critical_errors", []) if e.get("confirmed")
                        ),
                        role_level=level,
                        judge=progress.judge_signature(report.get("models"), report.get("prompt_versions")),
                    )
                )
    return sorted(facts, key=lambda f: (f.at, f.attempt_id))


# --- Baseline ------------------------------------------------------------------------------


def baseline_sessions(db: Session) -> list[PracticeSession]:
    return list(
        db.scalars(
            select(PracticeSession)
            .where(PracticeSession.mode == practice.MODE_BASELINE)
            .order_by(PracticeSession.created_at.desc(), PracticeSession.id)
        )
    )


def baseline_status(db: Session) -> dict[str, Any]:
    sessions = baseline_sessions(db)
    open_one = next((s for s in sessions if s.status in ("ACTIVE", "PAUSED")), None)
    done = next((s for s in sessions if s.status == "COMPLETED"), None)
    if open_one is not None:
        status, current = "in_progress", open_one
    elif done is not None:
        status, current = "done", done
    else:
        status, current = "none", None
    return {
        "status": status,
        "session_id": current.id if current else None,
        "completed_at": aware(done.ended_at).isoformat() if done and done.ended_at else None,
    }


def start_baseline(
    db: Session, rubrics: dict[str, RubricDefinition], usage_cap_usd: float
) -> tuple[PracticeSession, bool]:
    """(session, created). An unfinished baseline is resumed rather than started twice."""
    open_one = next((s for s in baseline_sessions(db) if s.status in ("ACTIVE", "PAUSED")), None)
    if open_one is not None:
        return open_one, False
    return practice.create_baseline_session(db, rubrics, usage_cap_usd=usage_cap_usd), True


# --- Progress view ---------------------------------------------------------------------------


def _mode_label(mode: str) -> str:
    spec = MODES.get(mode)
    return spec.label if spec else mode.replace("_", " ").capitalize()


def progress_view(
    db: Session, *, days: int | None, mode: str | None, sample: bool, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    every = collect_facts(db)
    real = [f for f in every if not f.is_fixture]
    fixture = [f for f in every if f.is_fixture]
    chosen = fixture if sample else real
    since = now - timedelta(days=days) if days else None
    shown = [
        f for f in chosen if (since is None or f.at >= since) and (mode is None or f.question_mode == mode)
    ]
    sessions = [
        s for s in db.scalars(select(PracticeSession)) if since is None or aware(s.created_at) >= since
    ]
    stats = progress.topic_stats(shown)
    bank = question_bank()
    domains = []
    for d in taxonomy().domains:
        topics = [
            {
                "id": t.id,
                "name": t.name,
                "bank_questions": sum(1 for q in bank if q.tags[0] == t.id),
                "answers": stats.get(t.id, {}).get("answers", 0),
                "assessed": stats.get(t.id, {}).get("assessed", 0),
                "latest_score": (stats.get(t.id, {}).get("latest") or {}).get("final"),
                "latest_rubric_id": (stats.get(t.id, {}).get("latest") or {}).get("rubric_id"),
                "best_score": stats.get(t.id, {}).get("best"),
                "last_at": stats.get(t.id, {}).get("last_at"),
            }
            for t in d.topics
        ]
        domains.append(
            {
                "id": d.id,
                "name": d.name,
                "kind": d.kind,
                "practiced_topics": sum(1 for t in topics if t["answers"]),
                "topics": topics,
            }
        )
    lines = progress.series(shown)
    for line in lines:
        line["question_mode_label"] = _mode_label(line["question_mode"])
    comparison = progress.baseline_comparison(chosen)
    for row in comparison:
        row["question_mode_label"] = _mode_label(row["question_mode"])
    return {
        "sample": sample,
        "days": days,
        "mode": mode,
        "min_trend": progress.MIN_TREND,
        "hidden_answers": len(real) if sample else len(fixture),  # the other kind, never mixed in
        "totals": {
            **progress.totals(shown),
            "practice_minutes": sum(active_seconds(db, s, now) for s in sessions) // 60,
            "practice_sessions": len(sessions),
        },
        "series": lines,
        "criteria": progress.criterion_means(shown),
        "recurring_gaps": progress.recurring_gaps(shown),
        "domains": domains,
        "modes": [{"id": m, "label": _mode_label(m)} for m in sorted({f.question_mode for f in chosen})],
        "baseline": {**baseline_status(db), "comparison": comparison},
        "goals": goal_summary(db, real),
    }


# --- Goals -----------------------------------------------------------------------------------

GOAL_KINDS = ("topic", "domain")


def goal_target(kind: str, ref: str) -> str:
    """The name of what a goal points at. Raises when it is not in the catalog."""
    known = taxonomy()
    if kind == "topic":
        topic = known.topic(ref)
        if topic is not None:
            return topic.name
    elif kind == "domain":
        domain = known.domain(ref)
        if domain is not None:
            return domain.name
    raise PracticeError(422, "unknown_goal_target", "Choose a topic or an area from the catalog.")


def _goal_topics(kind: str, ref: str, stats: dict[str, dict[str, Any]]) -> list[str]:
    """The topics a goal is measured on. An area counts the topics the question bank can
    give you, plus any other topic of that area you have already practised."""
    if kind == "topic":
        return [ref] if taxonomy().topic(ref) is not None else []
    domain = taxonomy().domain(ref) if kind == "domain" else None
    if domain is None:
        return []
    in_bank = {q.tags[0] for q in question_bank()}
    return [t.id for t in domain.topics if t.id in in_bank or stats.get(t.id, {}).get("answers")]


def real_topic_stats(db: Session) -> dict[str, dict[str, Any]]:
    """Per topic, over every real (not sample) answer. Goals are measured on these only."""
    return progress.topic_stats([f for f in collect_facts(db) if not f.is_fixture])


def goal_dict(goal: Goal, stats: dict[str, dict[str, Any]]) -> dict[str, Any]:
    kind, _, ref = goal.criterion_or_topic.partition(":")
    try:
        name = goal_target(kind, ref)
    except PracticeError:
        name = ref  # the catalog changed since the goal was set
    return {
        "id": goal.id,
        "kind": kind,
        "ref": ref,
        "name": name,
        "target": goal.target,
        "priority": goal.priority,
        "due_date": aware(goal.due_date).date().isoformat() if goal.due_date else None,
        "progress": progress.goal_progress(_goal_topics(kind, ref, stats), stats),
    }


def list_goals(db: Session) -> list[Goal]:
    return list(db.scalars(select(Goal).order_by(Goal.priority.desc(), Goal.id)))


def goal_summary(db: Session, real: list[AnswerFact]) -> dict[str, int]:
    """Goals set and goals reached, from real answers over all time (never a period)."""
    stats = progress.topic_stats(real)
    rows = [goal_dict(g, stats) for g in list_goals(db)]
    return {"total": len(rows), "reached": sum(1 for r in rows if r["progress"]["status"] == "reached")}


def _goal_infos(db: Session) -> list[GoalInfo]:
    out = []
    for g in list_goals(db):
        kind, _, ref = g.criterion_or_topic.partition(":")
        if kind in GOAL_KINDS and ref:
            out.append(GoalInfo(kind=kind, ref=ref, priority=g.priority))
    return out


def purge_goals(db: Session) -> int:
    goals = list_goals(db)
    for g in goals:
        db.delete(g)
    db.flush()
    return len(goals)


# --- Daily plan --------------------------------------------------------------------------------


def _question_infos() -> list[QuestionInfo]:
    known = taxonomy()
    out = []
    for q in question_bank():
        topic = known.topic(q.tags[0])
        out.append(
            QuestionInfo(
                id=q.id,
                mode=q.mode,
                topic_id=q.tags[0],
                topic_name=topic.name if topic else q.topic,
                domain_id=q.domain,
                difficulty=q.difficulty,
            )
        )
    return out


def _gap_topics(db: Session) -> list[str]:
    """Open gaps in the most recent interview plan that has a finished interview."""
    plans = db.scalars(select(InterviewPlan).order_by(InterviewPlan.created_at.desc(), InterviewPlan.id))
    for plan in plans:
        detail = interviews.plan_detail(db, plan)
        if detail["readiness"]["finished_sessions"]:
            return [str(g["topic_id"]) for g in detail["readiness"]["gaps"]]
    return []


def _link_baseline(db: Session, plan: PracticePlan) -> None:
    """A baseline started from another page is still the plan's baseline item. (A plan only
    holds a baseline item when no baseline existed when the plan was built, so any baseline
    there is now was started after it.)"""
    for index, raw in enumerate(plan.items_json or []):
        if raw.get("block") != "baseline":
            continue
        linked = db.get(PracticeSession, raw["session_id"]) if raw.get("session_id") else None
        current = baseline_status(db)["session_id"]
        if linked is None and current:
            update_item(plan, index, {**raw, "session_id": current, "skipped": False})
        return


def _started(db: Session, plan: PracticePlan | None) -> list[dict[str, Any]]:
    """Items of a plan whose practice session still exists (in progress or finished)."""
    if plan is None:
        return []
    _link_baseline(db, plan)
    out = []
    for raw in plan.items_json or []:
        if raw.get("session_id") and db.get(PracticeSession, raw["session_id"]) is not None:
            out.append(dict(raw))
    return out


def build_today(db: Session, *, today: date, minutes: int) -> PracticePlan:
    """Build (or rebuild) the plan for ``today`` from the real results stored right now.

    Items the user has already started today stay exactly as they are: a rebuild plans
    the rest of the day, it does not take away what was done or plan the same block twice.
    """
    every = collect_facts(db)
    facts = [f for f in every if not f.is_fixture]
    sample_only = bool(every) and not facts
    plan = db.scalar(select(PracticePlan).where(PracticePlan.date == today.isoformat()))
    kept = _started(db, plan)
    kept_questions = {str(i["question_id"]) for i in kept if i.get("question_id")}
    items, notes = planner.build_plan(
        today=today,
        minutes=minutes,
        facts=facts,
        questions=[q for q in _question_infos() if q.id not in kept_questions],
        goals=_goal_infos(db),
        baseline_done=baseline_status(db)["status"] == "done",
        gap_topics=_gap_topics(db),
    )
    kept_blocks = {i["block"] for i in kept}
    items = kept + [i for i in items if i["block"] not in kept_blocks]
    if sample_only:
        notes.insert(0, "Only sample (mock mode) results exist. They are not used for planning.")
    profile = get_profile(db, create=True)
    assert profile is not None
    if plan is None:
        plan = PracticePlan(profile_id=profile.id, date=today.isoformat())
        db.add(plan)
    plan.items_json = items
    plan.notes_json = notes
    plan.minutes = max(planner.MIN_MINUTES, min(planner.MAX_MINUTES, minutes))
    plan.status = "planned"
    plan.created_at = datetime.now(UTC)
    db.flush()
    return plan


def today_plan(db: Session, *, today: date) -> PracticePlan:
    plan = db.scalar(select(PracticePlan).where(PracticePlan.date == today.isoformat()))
    if plan is None:
        return build_today(db, today=today, minutes=planner.DEFAULT_MINUTES)
    _link_baseline(db, plan)
    items = plan.items_json or []
    only_baseline = len(items) == 1 and items[0].get("block") == "baseline"
    if only_baseline and baseline_status(db)["status"] == "done":
        # The day started with nothing to plan from. Now the baseline is finished, so the
        # rest of the day can be planned (the finished baseline item stays in the plan).
        return build_today(db, today=today, minutes=plan.minutes or planner.DEFAULT_MINUTES)
    return plan


def _item_status(db: Session, item: dict[str, Any]) -> tuple[str, str | None]:
    if item.get("skipped"):
        return "skipped", None
    session = db.get(PracticeSession, item["session_id"]) if item.get("session_id") else None
    if session is None:
        return "todo", None
    return ("done" if session.status == "COMPLETED" else "in_progress"), session.id


def plan_dict(db: Session, plan: PracticePlan) -> dict[str, Any]:
    items = []
    for raw in plan.items_json or []:
        item = dict(raw)
        status, session_id = _item_status(db, item)
        spec = MODES.get(str(item.get("mode")))
        question = practice.latest_question(str(item["question_id"])) if item.get("question_id") else None
        items.append(
            {
                **{k: item.get(k) for k in ("id", "block", "label", "minutes", "mode", "question_id")},
                "mode_label": spec.label if spec else str(item.get("mode")),
                "question_text": question.body if question else None,
                "topic_id": item.get("topic_id"),
                "topic_name": item.get("topic_name"),
                "purpose": item.get("purpose"),
                "reason": item.get("reason"),
                "evidence": item.get("evidence"),
                "confidence": item.get("confidence"),
                "new_topic": bool(item.get("new_topic")),
                "status": status,
                "session_id": session_id,
            }
        )
    facts = [f for f in collect_facts(db) if not f.is_fixture]
    names = {t.id: t.name for d in taxonomy().domains for t in d.topics}
    return {
        "date": plan.date,
        "minutes": plan.minutes,
        "planned_minutes": sum(int(i["minutes"] or 0) for i in items if i["status"] != "skipped"),
        "remaining_minutes": sum(
            int(i["minutes"] or 0) for i in items if i["status"] in ("todo", "in_progress")
        ),
        "items": items,
        "notes": list(plan.notes_json or []),
        "priorities": planner.priorities(facts, names),
        "real_answers": len(facts),
        "baseline": baseline_status(db),
    }


def find_item(plan: PracticePlan, item_id: str) -> tuple[int, dict[str, Any]]:
    for i, raw in enumerate(plan.items_json or []):
        if raw.get("id") == item_id:
            return i, dict(raw)
    raise PracticeError(404, "not_found", "That item is not in today's plan.")


def update_item(plan: PracticePlan, index: int, item: dict[str, Any]) -> None:
    items = [dict(i) for i in plan.items_json or []]
    items[index] = item
    plan.items_json = items  # a new list, so the change is saved


def start_item(
    db: Session,
    plan: PracticePlan,
    item_id: str,
    rubrics: dict[str, RubricDefinition],
    usage_cap_usd: float,
) -> tuple[PracticeSession, bool]:
    """(session, created). Starting an item twice returns the session it already has."""
    index, item = find_item(plan, item_id)
    existing = db.get(PracticeSession, item["session_id"]) if item.get("session_id") else None
    if existing is not None and existing.status != "COMPLETED":
        return existing, False
    if item.get("block") == "baseline":
        session, created = start_baseline(db, rubrics, usage_cap_usd)
    else:
        question = practice.latest_question(str(item.get("question_id")))
        if question is None:
            raise PracticeError(409, "question_not_found", "That question is no longer in the bank.")
        session = practice.create_session(
            db,
            rubrics,
            mode=question.mode,
            topic=None,
            difficulty=question.difficulty,
            question_id=question.id,
            feedback_at_end=False,
            answer_seconds=None,
            usage_cap_usd=usage_cap_usd,
        )
        created = True
    item["session_id"], item["skipped"] = session.id, False
    update_item(plan, index, item)
    return session, created


def skip_item(plan: PracticePlan, item_id: str) -> None:
    index, item = find_item(plan, item_id)
    item["skipped"] = True
    update_item(plan, index, item)
