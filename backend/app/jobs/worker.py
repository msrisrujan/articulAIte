"""In-process job worker (spec 6.2). One job at a time is plenty for a single user.

Handlers are async callables keyed by job type. A handler that raises fails the job;
expected problems (bad audio, a usage cap) are recorded on the attempt by the
handler itself and the job still succeeds.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from app.db.models import Job
from app.jobs.repository import JobRepository

log = logging.getLogger("articulaite.worker")
Handler = Callable[[Job], Awaitable[None]]


class Worker:
    def __init__(
        self,
        jobs: JobRepository,
        handlers: dict[str, Handler],
        *,
        lease_s: float = 900.0,
        poll_s: float = 0.5,
    ) -> None:
        self._jobs = jobs
        self._handlers = handlers
        self._lease_s = lease_s
        self._poll_s = poll_s
        self._name = f"worker-{uuid.uuid4().hex[:8]}"
        self._wake = asyncio.Event()

    def wake(self) -> None:
        self._wake.set()

    async def run_once(self) -> bool:
        """Run at most one job. Returns False when the queue is empty."""
        self._jobs.recover_expired()
        job = self._jobs.claim(self._name, lease_s=self._lease_s)
        if job is None:
            return False
        handler = self._handlers.get(job.type)
        if handler is None:
            self._jobs.finish(job.id, self._name, ok=False, error_code="unknown_job_type")
            return True
        try:
            await handler(job)
        except asyncio.CancelledError:
            raise  # lease expiry re-queues the job after a shutdown
        except Exception as exc:  # noqa: BLE001 - a job must never take the worker down
            # Type name only: exception text could contain user content.
            log.error("job %s (%s) failed: %s", job.id, job.type, type(exc).__name__)
            self._jobs.finish(job.id, self._name, ok=False, error_code="handler_error")
        else:
            self._jobs.finish(job.id, self._name, ok=True)
        return True

    async def drain(self) -> int:
        n = 0
        while await self.run_once():
            n += 1
        return n

    async def run_forever(self) -> None:
        while True:
            if not await self.run_once():
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=self._poll_s)
                except TimeoutError:
                    pass
