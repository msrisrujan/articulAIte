"""Ordered per-session event log and live notification (spec 6.2).

Events are persisted in the same transaction as the state change they describe,
then subscribers are woken. They carry ids and statuses only, never content: the
REST API stays the source of truth and the UI re-reads state when an event arrives.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import SessionEvent

EVENT_TYPES = frozenset(
    {
        "job.started",
        "job.failed",
        "transcript.ready",
        "metrics.ready",
        "question.ready",
        "evaluation.scored",  # the judges finished; quick feedback is ready, the coach is writing
        "evaluation.ready",
        "report.ready",
        "session.updated",
    }
)
HEARTBEAT_S = 15.0


def envelope(row: SessionEvent) -> dict[str, Any]:
    data = dict(row.data_json or {})
    return {
        "event_id": row.id,
        "type": row.type,
        "session_id": row.session_id,
        "turn_id": data.pop("turn_id", None),
        "job_id": data.pop("job_id", None),
        "sequence": row.sequence,
        "timestamp": row.timestamp.isoformat(),
        "data": data,
    }


def sse_frame(row: SessionEvent) -> str:
    return f"id: {row.sequence}\nevent: {row.type}\ndata: {json.dumps(envelope(row))}\n\n"


class EventBus:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self._waiters: set[asyncio.Event] = set()

    # --- writing ---------------------------------------------------------------------
    def add(
        self,
        db: Session,
        session_id: str,
        type: str,
        *,
        turn_id: str | None = None,
        job_id: str | None = None,
        **data: Any,
    ) -> None:
        """Append an event inside the caller's transaction and wake subscribers after it."""
        if type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type}")
        last = db.scalar(select(func.max(SessionEvent.sequence)).where(SessionEvent.session_id == session_id))
        payload = {k: v for k, v in {"turn_id": turn_id, "job_id": job_id, **data}.items() if v is not None}
        db.add(SessionEvent(session_id=session_id, sequence=(last or 0) + 1, type=type, data_json=payload))
        db.flush()
        self._notify_soon()

    def _notify_soon(self) -> None:
        # Runs after the current synchronous block, i.e. after the caller commits.
        with contextlib.suppress(RuntimeError):  # no running loop (plain unit tests)
            asyncio.get_running_loop().call_soon(self._notify)

    def _notify(self) -> None:
        for waiter in self._waiters:
            waiter.set()

    # --- reading ---------------------------------------------------------------------
    def since(self, session_id: str, after: int) -> list[SessionEvent]:
        with self._factory() as db:
            return list(
                db.scalars(
                    select(SessionEvent)
                    .where(SessionEvent.session_id == session_id, SessionEvent.sequence > after)
                    .order_by(SessionEvent.sequence)
                )
            )

    async def stream(
        self,
        session_id: str,
        after: int = 0,
        *,
        follow: bool = True,
        is_disconnected: Callable[[], Any] | None = None,
        heartbeat_s: float = HEARTBEAT_S,
    ) -> AsyncIterator[str]:
        """Yield SSE frames for events after ``after``; with ``follow`` keep waiting for more."""
        waiter = asyncio.Event()
        self._waiters.add(waiter)
        try:
            yield "retry: 2000\n\n"
            while True:
                waiter.clear()
                for row in self.since(session_id, after):
                    after = row.sequence
                    yield sse_frame(row)
                if not follow:
                    return
                try:
                    await asyncio.wait_for(waiter.wait(), timeout=heartbeat_s)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                if is_disconnected is not None and await is_disconnected():
                    return
        finally:
            self._waiters.discard(waiter)
