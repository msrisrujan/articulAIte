"""Topics and questions the user adds (ADR 0013).

Everything here is typed by the user; no model writes a topic or a question. The rows
live in the database. A snapshot of them is kept in memory so the question bank and the
taxonomy (both used by plain functions all over the app) can include them without a
database session. The snapshot is rebuilt at startup and after every change.

A user question joins the bank as an ordinary draft question: its answer key never caps
a score, the same as any draft key. An archived topic or question leaves every list and
every new plan, but stays readable so earlier answers keep their wording and topic.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import UserQuestion, UserTopic
from app.questions import AnswerKey, KeyEntry, SeedQuestion
from app.taxonomy import Domain, Topic

Kind = Literal["technical", "leadership", "behavioral"]
KINDS: tuple[Kind, ...] = ("technical", "leadership", "behavioral")
DOMAIN_NAMES: dict[str, str] = {
    "technical": "Your technical topics",
    "leadership": "Your leadership topics",
    "behavioral": "Your behavioral topics",
}
# The rubric each question mode is judged with, as for the seed questions.
RUBRIC_FOR_MODE: dict[str, str] = {
    "technical_deep_dive": "technical",
    "technical_teach_back": "technical",
    "system_design_defense": "technical",
    "impromptu": "impromptu",
    "leadership_scenario": "leadership",
    "behavioral_interview": "behavioral",
    "executive_briefing": "briefing",
}
USER_VERSION = "1.0.0"
ROLE_LEVEL = "senior"
MAX_TOPICS = 200
MAX_QUESTIONS_PER_TOPIC = 50


class LibraryError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def domain_id(kind: str) -> str:
    return f"your_{kind}"


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


# --- The in-memory snapshot -------------------------------------------------------------


@dataclass(frozen=True)
class Snapshot:
    domains: tuple[Domain, ...] = ()  # active topics only, grouped by kind
    active: tuple[SeedQuestion, ...] = ()  # questions on active topics, not archived
    archived: tuple[SeedQuestion, ...] = ()  # still found by id for earlier answers
    names: dict[str, str] = field(default_factory=dict)  # every topic id -> name, archived too


_snapshot = Snapshot()


def snapshot() -> Snapshot:
    return _snapshot


def reset() -> None:
    """Forget every user topic (tests, and a database that is not migrated yet)."""
    global _snapshot
    _snapshot = Snapshot()


def _keywords(topic: UserTopic) -> tuple[str, ...]:
    words = [topic.name, *(topic.keywords_json or [])]
    seen: list[str] = []
    for w in words:
        w = " ".join(str(w).lower().split())
        if len(w) >= 2 and w not in seen:
            seen.append(w)
    return tuple(seen)


def to_question(row: UserQuestion, topic: UserTopic) -> SeedQuestion:
    points = [str(p) for p in row.points_json or []]
    mistakes = [str(m) for m in row.mistakes_json or []]
    return SeedQuestion(
        id=row.id,
        version=USER_VERSION,
        status="draft",
        mode=row.mode,
        topic=topic.name,
        domain=domain_id(topic.kind),
        tags=[topic.id],
        difficulty=row.difficulty,
        role_level=ROLE_LEVEL,
        rubric_id=RUBRIC_FOR_MODE[row.mode],
        body=row.body,
        objectives=points,
        answer_key=AnswerKey(
            key_points=[KeyEntry(id=f"kp{i}", text=p) for i, p in enumerate(points, start=1)],
            common_errors=[KeyEntry(id=f"ce{i}", text=m) for i, m in enumerate(mistakes, start=1)],
        ),
        answer_seconds=row.answer_seconds,
        basis="conceptual",
    )


def refresh(db: Session) -> Snapshot:
    """Rebuild the snapshot from the database."""
    global _snapshot
    topics = {t.id: t for t in db.scalars(select(UserTopic).order_by(UserTopic.created_at, UserTopic.id))}
    by_kind: dict[str, list[Topic]] = {k: [] for k in KINDS}
    for t in topics.values():
        if t.archived_at is None:
            by_kind[t.kind].append(Topic(id=t.id, name=t.name, keywords=_keywords(t)))
    domains = tuple(
        Domain(id=domain_id(k), name=DOMAIN_NAMES[k], kind=k, topics=tuple(by_kind[k]))
        for k in KINDS
        if by_kind[k]
    )
    active: list[SeedQuestion] = []
    archived: list[SeedQuestion] = []
    rows = db.scalars(select(UserQuestion).order_by(UserQuestion.created_at, UserQuestion.id))
    for q in rows:
        topic = topics.get(q.topic_id)
        if topic is None or q.mode not in RUBRIC_FOR_MODE:
            continue
        live = q.archived_at is None and topic.archived_at is None
        (active if live else archived).append(to_question(q, topic))
    _snapshot = Snapshot(domains, tuple(active), tuple(archived), {t.id: t.name for t in topics.values()})
    return _snapshot


def refresh_from(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        refresh(db)


# --- Changes ----------------------------------------------------------------------------


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


def _clean_list(items: list[str]) -> list[str]:
    return [c for c in (_clean(i) for i in items) if c]


def _reserved_names() -> set[str]:
    from app.taxonomy import seed_taxonomy

    return {t.name.lower() for d in seed_taxonomy().domains for t in d.topics}


def _active_topic(db: Session, topic_id: str) -> UserTopic:
    topic = db.get(UserTopic, topic_id)
    if topic is None or topic.archived_at is not None:
        raise LibraryError(404, "not_found", "Topic not found.")
    return topic


def _check_name(db: Session, name: str, kind: str, exclude: str | None = None) -> None:
    lowered = name.lower()
    taken = db.scalar(
        select(func.count())
        .select_from(UserTopic)
        .where(
            func.lower(UserTopic.name) == lowered,
            UserTopic.archived_at.is_(None),
            UserTopic.id != (exclude or ""),
        )
    )
    if taken or lowered in _reserved_names():
        raise LibraryError(409, "topic_exists", "You already have a topic with that name.")


def create_topic(db: Session, *, name: str, kind: str, description: str, keywords: list[str]) -> UserTopic:
    if kind not in KINDS:
        raise LibraryError(422, "invalid_kind", "Choose technical, leadership or behavioral.")
    name = _clean(name)
    count = db.scalar(select(func.count()).select_from(UserTopic).where(UserTopic.archived_at.is_(None)))
    if (count or 0) >= MAX_TOPICS:
        raise LibraryError(409, "too_many_topics", f"You can keep up to {MAX_TOPICS} topics.")
    _check_name(db, name, kind)
    topic = UserTopic(
        id=new_id("ut"),
        name=name,
        kind=kind,
        description=_clean(description),
        keywords_json=_clean_list(keywords),
    )
    db.add(topic)
    db.flush()
    return topic


def update_topic(
    db: Session, topic_id: str, *, name: str | None, description: str | None, keywords: list[str] | None
) -> UserTopic:
    topic = _active_topic(db, topic_id)
    if name is not None and _clean(name) != topic.name:
        _check_name(db, _clean(name), topic.kind, exclude=topic.id)
        topic.name = _clean(name)
    if description is not None:
        topic.description = _clean(description)
    if keywords is not None:
        topic.keywords_json = _clean_list(keywords)
    db.flush()
    return topic


def archive_topic(db: Session, topic_id: str) -> UserTopic:
    topic = _active_topic(db, topic_id)
    topic.archived_at = datetime.now(UTC)
    db.flush()
    return topic


def add_question(
    db: Session,
    topic_id: str,
    *,
    mode: str,
    body: str,
    points: list[str],
    mistakes: list[str],
    difficulty: int,
    answer_seconds: int | None,
) -> UserQuestion:
    topic = _active_topic(db, topic_id)
    if mode not in RUBRIC_FOR_MODE:
        raise LibraryError(422, "invalid_mode", "That kind of question is not available.")
    points = _clean_list(points)
    if not points:
        raise LibraryError(422, "points_required", "Say at least one thing a strong answer covers.")
    live = db.scalar(
        select(func.count())
        .select_from(UserQuestion)
        .where(UserQuestion.topic_id == topic.id, UserQuestion.archived_at.is_(None))
    )
    if (live or 0) >= MAX_QUESTIONS_PER_TOPIC:
        raise LibraryError(
            409, "too_many_questions", f"A topic can hold up to {MAX_QUESTIONS_PER_TOPIC} questions."
        )
    row = UserQuestion(
        id=new_id("uq"),
        topic_id=topic.id,
        mode=mode,
        body=_clean(body),
        points_json=points,
        mistakes_json=_clean_list(mistakes),
        difficulty=difficulty,
        answer_seconds=answer_seconds,
    )
    db.add(row)
    db.flush()
    return row


def archive_question(db: Session, question_id: str) -> UserQuestion:
    row = db.get(UserQuestion, question_id)
    if row is None or row.archived_at is not None:
        raise LibraryError(404, "not_found", "Question not found.")
    row.archived_at = datetime.now(UTC)
    db.flush()
    return row


def active_topics(db: Session) -> list[tuple[UserTopic, list[UserQuestion]]]:
    topics = list(
        db.scalars(select(UserTopic).where(UserTopic.archived_at.is_(None)).order_by(UserTopic.created_at))
    )
    out = []
    for t in topics:
        questions = list(
            db.scalars(
                select(UserQuestion)
                .where(UserQuestion.topic_id == t.id, UserQuestion.archived_at.is_(None))
                .order_by(UserQuestion.created_at)
            )
        )
        out.append((t, questions))
    return out


def purge(db: Session) -> int:
    """Delete every topic and question the user added (their questions cascade)."""
    db.execute(delete(UserQuestion))
    rows = list(db.scalars(select(UserTopic)))
    for row in rows:
        db.delete(row)
    return len(rows)
