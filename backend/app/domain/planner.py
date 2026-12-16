"""The daily practice plan (spec section 8). Pure functions, no I/O, no model.

A plan is a fixed mix of practice blocks scaled to the time available. Inside each
block the question is chosen by a rule anyone can read: a low score on a topic, a
goal the user set, a gap seen more than once, and how long ago the topic was last
practiced. Every item says why it was chosen and how much evidence stands behind
that reason. With no real results there is nothing to plan from, so the plan is the
baseline check; nothing is made up.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.domain.blueprint import READY_SCORE
from app.domain.progress import MIN_TREND, AnswerFact

DEFAULT_MINUTES = 45
MIN_MINUTES, MAX_MINUTES = 15, 120
MAX_NEW_TOPICS = 2
REVIEW_AFTER_DAYS = 3
DRILL_WINDOW_DAYS = 30
DRILL_BELOW = 80.0
BASELINE_MINUTES = 12

# block id, label, minutes out of 45, question modes to draw from (first that has questions)
BLOCKS: tuple[tuple[str, str, int, tuple[str, ...]], ...] = (
    ("impromptu", "Impromptu", 5, ("impromptu",)),
    ("technical", "Technical teach-back", 15, ("technical_teach_back", "technical_deep_dive")),
    ("leadership", "Leadership", 10, ("leadership_scenario",)),
    ("interview", "Interview", 10, ("behavioral_interview", "executive_briefing")),
    ("corrective", "Corrective repetition", 5, ()),
)


@dataclass(frozen=True)
class QuestionInfo:
    id: str
    mode: str
    topic_id: str
    topic_name: str
    domain_id: str
    difficulty: int


@dataclass(frozen=True)
class GoalInfo:
    kind: str  # topic | domain
    ref: str
    priority: int  # 1 (low) to 5 (high)


def block_minutes(total: int) -> dict[str, int]:
    """Scale the 45-minute mix to ``total`` minutes; every block keeps at least 2."""
    total = max(MIN_MINUTES, min(MAX_MINUTES, total))
    out = {block: max(2, round(share * total / DEFAULT_MINUTES)) for block, _, share, _ in BLOCKS}
    out["technical"] += total - sum(out.values())  # rounding lands on the largest block
    return out


def _days(today: date, at: datetime | None) -> int | None:
    return (today - at.date()).days if at is not None else None


@dataclass
class _Topic:
    answers: int = 0
    assessed: int = 0
    latest: float | None = None
    below_ready: int = 0
    last_at: datetime | None = None


def _topics(facts: list[AnswerFact]) -> dict[str, _Topic]:
    out: dict[str, _Topic] = {}
    for f in sorted(facts, key=lambda f: (f.at, f.attempt_id)):
        if not f.topic_id:
            continue
        t = out.setdefault(f.topic_id, _Topic())
        t.answers += 1
        t.last_at = f.at
        if f.final is not None:
            t.assessed += 1
            t.latest = f.final
            t.below_ready += int(f.final < READY_SCORE)
    return out


def _confidence(assessed: int) -> str:
    if assessed == 0:
        return "none"
    return "ok" if assessed >= MIN_TREND else "low"


def _goal_for(q: QuestionInfo, goals: list[GoalInfo]) -> GoalInfo | None:
    hits = [
        g
        for g in goals
        if (g.kind == "topic" and g.ref == q.topic_id) or (g.kind == "domain" and g.ref == q.domain_id)
    ]
    return max(hits, key=lambda g: g.priority) if hits else None


def _priority(
    q: QuestionInfo,
    topic: _Topic | None,
    goal: GoalInfo | None,
    last_asked: datetime | None,
    today: date,
    gap_topics: set[str],
    interview_block: bool,
    difficulty: int,
) -> float:
    score = 0.0
    if topic is None or topic.assessed == 0:
        score += 1.5  # not assessed yet
    elif topic.latest is not None:
        score += (100.0 - topic.latest) / 100.0 * 3.0  # low score
    if goal is not None:
        score += goal.priority / 5.0 * 2.0  # goal importance
    if topic is not None and topic.below_ready >= 2:
        score += 1.0  # repeated gap
    since = _days(today, topic.last_at if topic else None)
    score += min(since, 14) / 14.0 if since is not None else 0.5  # recency
    asked = _days(today, last_asked)
    if asked is not None and asked <= 0:
        score -= 3.0  # already answered today
    if q.topic_id in gap_topics:
        score += 1.5 if interview_block else 0.5  # an open gap in the interview plan
    return score - abs(q.difficulty - difficulty) * 0.1


def _reason(
    q: QuestionInfo, topic: _Topic | None, goal: GoalInfo | None, today: date, in_gaps: bool
) -> tuple[str, str]:
    """(purpose, sentence). The sentence states only what the stored results show."""
    parts: list[str] = []
    purpose = "routine"
    if topic is None or topic.answers == 0:
        purpose = "new_topic"
        parts.append(f"You have not practiced {q.topic_name} yet.")
    elif topic.assessed == 0 or topic.latest is None:
        parts.append(f"You have practiced {q.topic_name}, but no answer on it has a score yet.")
    else:
        n = topic.assessed
        parts.append(
            f"Your latest score on {q.topic_name} is {topic.latest:.0f}, from {n} scored "
            f"answer{'' if n == 1 else 's'}."
        )
        if topic.latest < READY_SCORE:
            purpose = "weakness"
        if topic.below_ready >= 2:
            parts.append(f"{topic.below_ready} of them were below {READY_SCORE:.0f}.")
        if n < MIN_TREND:
            parts.append(f"Fewer than {MIN_TREND} answers, so treat this as an early signal.")
    if goal is not None:
        purpose = "goal" if purpose in ("routine", "new_topic") else purpose
        parts.append(f"You set a goal on this (priority {goal.priority}).")
    if in_gaps:
        parts.append("It is an open gap in your latest interview plan.")
    since = _days(today, topic.last_at if topic else None)
    if since is not None and since >= REVIEW_AFTER_DAYS:
        parts.append(f"Last practiced {since} days ago.")
    return purpose, " ".join(parts)


def _item(
    block: str,
    label: str,
    minutes: int,
    q: QuestionInfo,
    topic: _Topic | None,
    purpose: str,
    reason: str,
) -> dict[str, Any]:
    assessed = topic.assessed if topic else 0
    return {
        "id": block,
        "block": block,
        "label": label,
        "minutes": minutes,
        "mode": q.mode,
        "question_id": q.id,
        "topic_id": q.topic_id,
        "topic_name": q.topic_name,
        "purpose": purpose,
        "reason": reason,
        "evidence": {
            "answers": topic.answers if topic else 0,
            "scored_answers": assessed,
            "latest_score": topic.latest if topic else None,
        },
        "confidence": _confidence(assessed),
        "new_topic": topic is None or topic.answers == 0,
        "session_id": None,
        "skipped": False,
    }


def baseline_item() -> dict[str, Any]:
    return {
        "id": "baseline",
        "block": "baseline",
        "label": "Baseline check",
        "minutes": BASELINE_MINUTES,
        "mode": "baseline",
        "question_id": None,
        "topic_id": None,
        "topic_name": None,
        "purpose": "baseline",
        "reason": (
            "There are no real results to plan from yet. The baseline is three short answers "
            "(one technical, one leadership, one executive briefing) with feedback at the end."
        ),
        "evidence": {"answers": 0, "scored_answers": 0, "latest_score": None},
        "confidence": "none",
        "new_topic": False,
        "session_id": None,
        "skipped": False,
    }


def build_plan(
    *,
    today: date,
    minutes: int,
    facts: list[AnswerFact],
    questions: list[QuestionInfo],
    goals: list[GoalInfo],
    baseline_done: bool,
    gap_topics: list[str] | None = None,
    difficulty: int = 3,
) -> tuple[list[dict[str, Any]], list[str]]:
    """(items, notes). ``facts`` must be real, comparable-safe results only."""
    notes: list[str] = []
    if not baseline_done and not facts:
        return [baseline_item()], notes
    if not facts:
        notes.append("No real results yet, so each block starts with a topic you have not practiced.")
    topics = _topics(facts)
    gaps = set(gap_topics or [])
    last_asked: dict[str, datetime] = {}
    last_score: dict[str, float | None] = {}
    for f in sorted(facts, key=lambda f: (f.at, f.attempt_id)):
        if f.question_id:
            last_asked[f.question_id] = f.at
            last_score[f.question_id] = f.final
    by_id = {q.id: q for q in questions}
    shares = block_minutes(minutes)
    items: list[dict[str, Any]] = []
    used: set[str] = set()
    new_topics = 0

    for block, label, _, modes in BLOCKS:
        if block == "corrective":
            continue
        pool: list[QuestionInfo] = []
        for mode in modes:
            pool = [q for q in questions if q.mode == mode and q.id not in used]
            if pool:
                break
        if not pool:
            continue
        if facts and new_topics >= MAX_NEW_TOPICS:
            # Cap on new topics per plan. A topic the user asked for (a goal, or an open gap
            # in their interview plan) is not the planner introducing something new.
            familiar = [
                q
                for q in pool
                if (topics.get(q.topic_id) and topics[q.topic_id].answers)
                or q.topic_id in gaps
                or _goal_for(q, goals) is not None
            ]
            pool = familiar or pool

        def rank(q: QuestionInfo, _block: str = block) -> tuple[float, str]:
            p = _priority(
                q,
                topics.get(q.topic_id),
                _goal_for(q, goals),
                last_asked.get(q.id),
                today,
                gaps,
                _block == "interview",
                difficulty,
            )
            return (-p, q.id)

        choice = min(pool, key=rank)
        topic = topics.get(choice.topic_id)
        purpose, reason = _reason(choice, topic, _goal_for(choice, goals), today, choice.topic_id in gaps)
        items.append(_item(block, label, shares[block], choice, topic, purpose, reason))
        used.add(choice.id)
        new_topics += int(topic is None or topic.answers == 0)

    # Spaced review: the weakest question answered a few days ago and not since. If it is
    # already in the plan it is marked as the review; otherwise it takes the place of the
    # block that draws on the same kind of question.
    due = [
        (last_score[qid] if last_score[qid] is not None else 0.0, at, qid)
        for qid, at in last_asked.items()
        if qid in by_id and (_days(today, at) or 0) >= REVIEW_AFTER_DAYS
    ]
    if due:
        score, at, qid = min(due, key=lambda d: (d[0], d[1], d[2]))
        q = by_id[qid]
        shown = "no score" if last_score[qid] is None else f"a score of {score:.0f}"
        reason = (
            f"Spaced review: you answered this question {_days(today, at)} days ago "
            f"({shown}) and have not returned to it."
        )
        planned = next((i for i, item in enumerate(items) if item["question_id"] == qid), None)
        if planned is None:
            planned = next(
                (
                    i
                    for i, item in enumerate(items)
                    if q.mode in next(m for b, _, _, m in BLOCKS if b == item["block"])
                ),
                None,
            )
        if planned is not None:
            old = items[planned]
            used.discard(old["question_id"])
            used.add(qid)
            items[planned] = _item(
                old["block"], old["label"], old["minutes"], q, topics.get(q.topic_id), "spaced_review", reason
            )

    # Corrective repetition: the weakest recent answer, same question again.
    recent = [
        f
        for f in facts
        if f.question_id in by_id
        and f.final is not None
        and f.final < DRILL_BELOW
        and (_days(today, f.at) or 0) <= DRILL_WINDOW_DAYS
        and last_asked.get(f.question_id) == f.at  # only the latest answer to each question
        and f.question_id not in used
    ]
    if recent:
        worst = min(recent, key=lambda f: (f.final if f.final is not None else 0.0, f.at, f.attempt_id))
        q = by_id[str(worst.question_id)]
        reason = (
            f"Your lowest recent score ({worst.final:.0f}) was on this question. Answer it again "
            "with one thing changed, then compare the two attempts."
        )
        items.append(
            _item(
                "corrective",
                "Corrective repetition",
                shares["corrective"],
                q,
                topics.get(q.topic_id),
                "weakness",
                reason,
            )
        )
    else:
        notes.append("No scored answer below 80 in the last 30 days, so there is no repetition drill today.")
        for item in items:
            if item["block"] == "technical":
                item["minutes"] += shares["corrective"]
    return items, notes


def priorities(
    facts: list[AnswerFact], topic_names: dict[str, str], *, limit: int = 3
) -> list[dict[str, Any]]:
    """The weakest assessed topics, for the Today page. Empty until something real is scored."""
    rows = [
        {
            "topic_id": topic_id,
            "topic_name": topic_names.get(topic_id, topic_id),
            "latest_score": t.latest,
            "scored_answers": t.assessed,
            "confidence": _confidence(t.assessed),
        }
        for topic_id, t in _topics(facts).items()
        if t.latest is not None and t.latest < READY_SCORE
    ]
    return sorted(rows, key=lambda r: (r["latest_score"], r["topic_id"]))[:limit]
