"""Durable job queue in SQLite with leases (spec section 6.2, 14).

Jobs survive restarts: a worker claims a queued job by taking a time-limited lease;
if the process dies, the lease expires and ``recover_expired`` re-queues the job
(or fails it once ``max_attempts`` is used up). Enqueueing is idempotent on
``(type, idempotency_key)`` so a retried request never creates a second job.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import CursorResult, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Job


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; everything we store is UTC.
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


class JobRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def enqueue(
        self,
        *,
        type: str,
        idempotency_key: str,
        payload: dict[str, Any] | None = None,
        session_id: str | None = None,
        turn_id: str | None = None,
        max_attempts: int = 3,
    ) -> tuple[str, bool]:
        """Return ``(job_id, created)``. An existing job with the same key is reused."""
        with self._factory() as db:
            try:
                with db.begin():
                    job = Job(
                        type=type,
                        idempotency_key=idempotency_key,
                        payload_json=payload or {},
                        session_id=session_id,
                        turn_id=turn_id,
                        max_attempts=max_attempts,
                    )
                    db.add(job)
                    db.flush()
                    return job.id, True
            except IntegrityError:
                pass
        with self._factory() as db:
            existing = db.scalar(
                select(Job.id).where(Job.type == type, Job.idempotency_key == idempotency_key)
            )
            assert existing is not None
            return existing, False

    def claim(self, worker: str, lease_s: float = 60.0, now: datetime | None = None) -> Job | None:
        """Atomically claim the oldest queued job."""
        now = now or _now()
        with self._factory() as db, db.begin():
            candidate = db.scalar(
                select(Job.id).where(Job.state == "queued").order_by(Job.created_at).limit(1)
            )
            if candidate is None:
                return None
            claimed: CursorResult[Any] = db.execute(  # type: ignore[assignment]
                update(Job)
                .where(Job.id == candidate, Job.state == "queued")
                .values(
                    state="running",
                    lease_owner=worker,
                    lease_expires_at=now + timedelta(seconds=lease_s),
                    attempts=Job.attempts + 1,
                    updated_at=now,
                )
            )
            if claimed.rowcount != 1:
                return None  # another worker won the race
            return db.get(Job, candidate)

    def finish(self, job_id: str, worker: str, *, ok: bool, error_code: str | None = None) -> bool:
        with self._factory() as db, db.begin():
            done: CursorResult[Any] = db.execute(  # type: ignore[assignment]
                update(Job)
                .where(Job.id == job_id, Job.state == "running", Job.lease_owner == worker)
                .values(
                    state="succeeded" if ok else "failed",
                    error_code=error_code,
                    lease_owner=None,
                    lease_expires_at=None,
                    updated_at=_now(),
                )
            )
            return bool(done.rowcount == 1)

    def cancel(self, job_id: str) -> bool:
        with self._factory() as db, db.begin():
            done: CursorResult[Any] = db.execute(  # type: ignore[assignment]
                update(Job)
                .where(Job.id == job_id, Job.state.in_(("queued", "running")))
                .values(state="cancelled", lease_owner=None, lease_expires_at=None, updated_at=_now())
            )
            return bool(done.rowcount == 1)

    def recover_expired(self, now: datetime | None = None) -> int:
        """Re-queue running jobs whose lease expired; fail ones out of attempts."""
        now = now or _now()
        recovered = 0
        with self._factory() as db, db.begin():
            for job in db.scalars(select(Job).where(Job.state == "running")):
                expires = _aware(job.lease_expires_at)
                if expires is None or expires > now:
                    continue
                job.lease_owner = None
                job.lease_expires_at = None
                job.updated_at = now
                if job.attempts >= job.max_attempts:
                    job.state = "failed"
                    job.error_code = "lease_expired"
                else:
                    job.state = "queued"
                recovered += 1
        return recovered

    def get(self, job_id: str) -> Job | None:
        with self._factory() as db:
            return db.get(Job, job_id)
