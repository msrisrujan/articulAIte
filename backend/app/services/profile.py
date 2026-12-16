"""Career profile, facts and story bank (spec 1, 9). Synchronous database work only.

Nothing here is ever filled in by a model. A fact is a statement the user typed; it is
``draft`` until the user confirms it, and changing its wording makes it a draft again.
A story is the user's own account and links to the facts that support it.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CareerFact, Profile, Story
from app.domain.facts import figures
from app.taxonomy import taxonomy

FACT_STATUSES = ("draft", "confirmed", "rejected")
STAR_FIELDS = ("situation", "task", "action", "result")
_PLACEHOLDER = re.compile(r"\[[^\]\n]{1,60}\]")  # e.g. [your result], [team size]


class ProfileError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def get_profile(db: Session, *, create: bool = False) -> Profile | None:
    """The single user's profile. There is at most one row."""
    profile = db.scalar(select(Profile).order_by(Profile.updated_at).limit(1))
    if profile is None and create:
        profile = Profile()
        db.add(profile)
        db.flush()
    return profile


def aware_iso(value: datetime | None) -> str | None:
    """SQLite returns naive datetimes; everything stored is UTC."""
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def touch(profile: Profile) -> None:
    profile.updated_at = datetime.now(UTC)


def fact_counts(db: Session, profile: Profile | None) -> dict[str, int]:
    counts = dict.fromkeys(FACT_STATUSES, 0)
    if profile is not None:
        rows = db.execute(
            select(CareerFact.verification_status, func.count())
            .where(CareerFact.profile_id == profile.id)
            .group_by(CareerFact.verification_status)
        )
        counts.update({status: int(n) for status, n in rows})
    return counts


def list_facts(db: Session, profile: Profile | None) -> list[CareerFact]:
    if profile is None:
        return []
    return list(
        db.scalars(select(CareerFact).where(CareerFact.profile_id == profile.id).order_by(CareerFact.id))
    )


def set_fact_status(fact: CareerFact, status: str) -> None:
    fact.verification_status = status
    fact.confirmed_at = datetime.now(UTC) if status == "confirmed" else None


def edit_fact(fact: CareerFact, statement: str | None, status: str | None) -> None:
    """Changing the wording of a fact always returns it to draft: the user confirmed
    the old sentence, not the new one."""
    if statement is not None and statement.strip() != fact.statement:
        fact.statement = statement.strip()
        set_fact_status(fact, "draft")
        return
    if status is not None and status != fact.verification_status:
        set_fact_status(fact, status)


def delete_fact(db: Session, fact: CareerFact) -> None:
    for story in db.scalars(select(Story).where(Story.profile_id == fact.profile_id)):
        if fact.id in (story.fact_ids_json or []):
            story.fact_ids_json = [f for f in story.fact_ids_json if f != fact.id]
    db.delete(fact)


def confirmed_facts_for_coach(db: Session) -> list[tuple[str, str]]:
    """Confirmed facts, only when the user has agreed to share them with the coach."""
    profile = get_profile(db)
    if profile is None or not profile.share_with_coach:
        return []
    rows = db.scalars(
        select(CareerFact)
        .where(CareerFact.profile_id == profile.id, CareerFact.verification_status == "confirmed")
        .order_by(CareerFact.confirmed_at, CareerFact.id)
    )
    return [(f.id, f.statement) for f in rows]


def list_stories(db: Session, profile: Profile | None) -> list[Story]:
    if profile is None:
        return []
    return list(
        db.scalars(select(Story).where(Story.profile_id == profile.id).order_by(Story.title, Story.id))
    )


def check_story_links(db: Session, profile: Profile, fact_ids: list[str], tags: list[str]) -> None:
    known = {f.id for f in list_facts(db, profile)}
    if any(f not in known for f in fact_ids):
        raise ProfileError(422, "unknown_fact", "A linked fact does not exist.")
    topics = taxonomy().topic_ids()
    if any(t not in topics for t in tags):
        raise ProfileError(422, "unknown_topic", "A story tag is not a known topic.")


def story_gaps(story: Story, facts: dict[str, CareerFact]) -> list[str]:
    """What is still open in a story. These are prompts for the user; the app never
    fills a gap in, and a missing result or figure stays missing until the user adds it."""
    gaps: list[str] = []
    for name in STAR_FIELDS:
        text = str(getattr(story, name) or "").strip()
        if not text:
            gaps.append(f"The {name} is not written yet.")
        elif _PLACEHOLDER.search(text):
            gaps.append(f"The {name} still has a placeholder to replace with your own detail.")
    result = str(story.result or "").strip()
    if result and not _PLACEHOLDER.search(result) and not figures(result):
        gaps.append("The result has no measured outcome. Add a figure only if you have a real one.")
    linked = [facts[f] for f in story.fact_ids_json or [] if f in facts]
    if not linked:
        gaps.append("No fact is linked to this story yet.")
    unconfirmed = sum(1 for f in linked if f.verification_status != "confirmed")
    if unconfirmed:
        gaps.append(f"{unconfirmed} linked fact(s) are not confirmed.")
    return gaps


def story_dict(story: Story, facts: dict[str, CareerFact]) -> dict[str, Any]:
    return {
        "id": story.id,
        "title": story.title,
        "situation": story.situation,
        "task": story.task,
        "action": story.action,
        "result": story.result,
        "fact_ids": [f for f in story.fact_ids_json or [] if f in facts],
        "tags": list(story.tags_json or []),
        "revision": story.revision,
        "gaps": story_gaps(story, facts),
    }


def purge(db: Session) -> tuple[int, int]:
    """Delete the profile with every fact and story. Returns (facts, stories) deleted."""
    facts = int(db.scalar(select(func.count()).select_from(CareerFact)) or 0)
    stories = int(db.scalar(select(func.count()).select_from(Story)) or 0)
    for profile in db.scalars(select(Profile)):
        db.delete(profile)  # facts and stories cascade
    db.flush()
    return facts, stories
