"""Usage caps (spec section 13, ADR 0002).

The app runs on the user's Claude plan, so model calls are not billed per call; the
caps keep practice from using up the plan's usage window. Usage is measured with the
SDK's cost *estimate* (``total_cost_usd``). Before each call we reserve a conservative
amount; afterwards we reconcile to the reported estimate, or keep the reservation when
nothing was reported (unknown is never treated as zero).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import UsageEvent
from app.settings import Settings


class CapDecision(StrEnum):
    ALLOW = "allow"
    WARN = "warn"  # allowed, but at or above the warning fraction of a cap
    DENY = "deny"


@dataclass(frozen=True)
class CapCheck:
    decision: CapDecision
    session_used: float
    day_used: float
    reason: str | None = None


def check_caps(
    *,
    session_used: float,
    day_used: float,
    reserve: float,
    session_cap: float,
    day_cap: float,
    warn_fraction: float,
) -> CapCheck:
    """Pure preflight: may a call that might use ``reserve`` start now?"""
    if session_used + reserve > session_cap:
        return CapCheck(CapDecision.DENY, session_used, day_used, "session usage cap reached")
    if day_used + reserve > day_cap:
        return CapCheck(CapDecision.DENY, session_used, day_used, "daily usage cap reached")
    after_s, after_d = session_used + reserve, day_used + reserve
    if after_s >= warn_fraction * session_cap or after_d >= warn_fraction * day_cap:
        return CapCheck(CapDecision.WARN, session_used, day_used, "approaching a usage cap")
    return CapCheck(CapDecision.ALLOW, session_used, day_used)


def _effective_cost() -> ColumnElement[float]:
    return func.coalesce(UsageEvent.reported_cost, UsageEvent.reserved_cost)


class UsageLedger:
    def __init__(self, factory: sessionmaker[Session], settings: Settings) -> None:
        self._factory = factory
        self._settings = settings

    def used(self, session_id: str | None, now: datetime | None = None) -> tuple[float, float]:
        now = now or datetime.now(UTC)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        with self._factory() as db:
            day = db.scalar(
                select(func.coalesce(func.sum(_effective_cost()), 0.0)).where(
                    UsageEvent.timestamp >= day_start,
                    UsageEvent.timestamp < day_start + timedelta(days=1),
                )
            )
            sess = 0.0
            if session_id:
                sess = (
                    db.scalar(
                        select(func.coalesce(func.sum(_effective_cost()), 0.0)).where(
                            UsageEvent.session_id == session_id
                        )
                    )
                    or 0.0
                )
        return float(sess), float(day or 0.0)

    def preflight(self, session_id: str | None, reserve: float | None = None) -> CapCheck:
        s = self._settings
        session_used, day_used = self.used(session_id)
        return check_caps(
            session_used=session_used,
            day_used=day_used,
            reserve=reserve if reserve is not None else s.per_call_reserve_usd,
            session_cap=s.session_usage_cap_usd,
            day_cap=s.daily_usage_cap_usd,
            warn_fraction=s.usage_warn_fraction,
        )

    def reserve(self, *, session_id: str | None, role: str, amount: float) -> str:
        with self._factory() as db, db.begin():
            row = UsageEvent(session_id=session_id, role=role, reserved_cost=amount)
            db.add(row)
            db.flush()
            return row.id

    def reconcile(
        self,
        event_id: str,
        *,
        model: str | None,
        reported_cost: float | None,
        input_tokens: int | None,
        output_tokens: int | None,
        outcome: str,
        release: bool = False,
    ) -> None:
        """Record what the call reported. ``release`` drops the reservation when no
        model was called at all (mock fixtures); reported cost stays unknown."""
        with self._factory() as db, db.begin():
            row = db.get(UsageEvent, event_id)
            if row is None:
                raise KeyError(event_id)
            row.model = model
            row.reported_cost = reported_cost
            row.input_tokens = input_tokens
            row.output_tokens = output_tokens
            row.outcome = outcome
            if release:
                row.reserved_cost = 0.0
