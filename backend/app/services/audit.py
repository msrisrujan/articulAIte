"""The audit trail: what was changed, when, and to what (spec 15, Phase 3).

An entry is written in the same transaction as the change it describes, so the log
never claims something that was rolled back. Entries carry ids, version numbers, counts
and statuses only. Text the user typed (a dispute's wording, a transcript, a rubric's
anchors) and anything a model wrote never go in here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent

# Every action the app records. A name that is not listed here is a programming error.
ACTIONS = frozenset(
    {
        "rubric.draft_created",
        "rubric.draft_saved",
        "rubric.draft_deleted",
        "rubric.published",
        "answer.rescored",
        "dispute.opened",
        "dispute.rescored",
        "dispute.failed",
        "calibration.started",
        "calibration.finished",
        "backup.created",
        "backup.deleted",
        "backup.restored",
        "data.purged",
        "data.cleaned",
        "session.deleted",
        "recording.deleted",
        "settings.changed",
        "topic.created",
        "topic.updated",
        "topic.archived",
        "topic.question_added",
        "topic.question_archived",
    }
)
Scalar = str | int | float | bool | None
MAX_TEXT = 80


def _clean(value: Any) -> Scalar | list[Scalar]:
    """Details are short scalars or short lists of them: there is no room for content."""
    if isinstance(value, bool | int | float) or value is None:
        return value
    if isinstance(value, list | tuple | set | frozenset):
        return [v if isinstance(v, bool | int | float) or v is None else str(v)[:MAX_TEXT] for v in value][
            :20
        ]
    return str(value)[:MAX_TEXT]


def record(db: Session, action: str, subject_type: str, subject_id: str = "", **details: Any) -> AuditEvent:
    if action not in ACTIONS:
        raise ValueError(f"unknown audit action {action}")
    row = AuditEvent(
        action=action,
        subject_type=subject_type,
        subject_id=subject_id[:80],
        details_json={k: _clean(v) for k, v in details.items()},
    )
    db.add(row)
    return row


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def recent(
    db: Session, *, limit: int = 50, offset: int = 0, prefix: str | None = None
) -> list[dict[str, Any]]:
    stmt = select(AuditEvent)
    if prefix:
        stmt = stmt.where(AuditEvent.action.startswith(prefix, autoescape=True))
    rows = db.scalars(stmt.order_by(AuditEvent.at.desc(), AuditEvent.id).limit(limit).offset(offset))
    return [
        {
            "id": r.id,
            "at": aware(r.at).isoformat(),
            "action": r.action,
            "subject_type": r.subject_type,
            "subject_id": r.subject_id,
            "details": dict(r.details_json or {}),
        }
        for r in rows
    ]
