"""What the usage log says about model calls, by day and by role (spec 13, 15 Phase 3).

Costs are the SDK's estimates under the user's Claude plan, not bills. A call that
reported no cost is counted as a call with an unknown cost: it is never added up as
zero. Calls answered by the mock gateway reached no model and are counted apart.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import UsageEvent

MOCK_MODEL = "mock"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class _Bucket:
    def __init__(self) -> None:
        self.calls = self.sample_calls = self.unknown = 0
        self.reported = 0.0
        self.any_reported = False
        self.counted = 0.0

    def add(self, e: UsageEvent) -> None:
        if e.model == MOCK_MODEL:
            self.sample_calls += 1
            return
        self.calls += 1
        if e.reported_cost is None:
            self.unknown += 1
            self.counted += e.reserved_cost or 0.0  # what the usage guard holds for it
        else:
            self.reported += e.reported_cost
            self.any_reported = True
            self.counted += e.reported_cost

    def view(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "sample_calls": self.sample_calls,
            "calls_without_cost": self.unknown,
            # None: no call in this row reported a cost, so there is nothing to add up.
            "reported_usd_estimate": round(self.reported, 4) if self.any_reported else None,
            "counted_usd_estimate": round(self.counted, 4),
        }


def summary(db: Session, *, days: int, now: datetime | None = None) -> dict[str, Any]:
    """Usage per UTC day (newest first) and per role over the last ``days`` days."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    by_day: dict[str, _Bucket] = {}
    by_role: dict[str, _Bucket] = {}
    total = _Bucket()
    for e in db.scalars(select(UsageEvent).where(UsageEvent.timestamp >= start)):
        day = _aware(e.timestamp).astimezone(UTC).date().isoformat()
        for bucket in (by_day.setdefault(day, _Bucket()), by_role.setdefault(e.role, _Bucket()), total):
            bucket.add(e)
    return {
        "days": days,
        "from_date": start.date().isoformat(),
        "to_date": now.date().isoformat(),
        "total": total.view(),
        "by_day": [{"date": d, **b.view()} for d, b in sorted(by_day.items(), reverse=True)],
        "by_role": [{"role": r, **b.view()} for r, b in sorted(by_role.items())],
    }
