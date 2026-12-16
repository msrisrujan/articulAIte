from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.jobs.repository import JobRepository


def test_enqueue_is_idempotent(factory) -> None:  # type: ignore[no-untyped-def]
    repo = JobRepository(factory)
    a, created_a = repo.enqueue(type="transcribe", idempotency_key="att-1")
    b, created_b = repo.enqueue(type="transcribe", idempotency_key="att-1")
    assert a == b and created_a and not created_b


def test_claim_finish_and_lease_recovery(factory) -> None:  # type: ignore[no-untyped-def]
    repo = JobRepository(factory)
    job_id, _ = repo.enqueue(type="evaluate", idempotency_key="k", max_attempts=2)
    now = datetime.now(UTC)
    job = repo.claim("w1", lease_s=10, now=now)
    assert job is not None and job.id == job_id and job.attempts == 1
    assert repo.claim("w2", now=now) is None  # nothing else queued
    # Worker dies; lease expires; job is re-queued, then claimed again.
    assert repo.recover_expired(now + timedelta(seconds=11)) == 1
    job = repo.claim("w2", lease_s=10, now=now + timedelta(seconds=12))
    assert job is not None and job.attempts == 2
    assert not repo.finish(job_id, "w1", ok=True)  # stale worker cannot finish
    # Second expiry exhausts attempts.
    assert repo.recover_expired(now + timedelta(seconds=30)) == 1
    final = repo.get(job_id)
    assert final is not None and final.state == "failed" and final.error_code == "lease_expired"


def test_cancel(factory) -> None:  # type: ignore[no-untyped-def]
    repo = JobRepository(factory)
    job_id, _ = repo.enqueue(type="t", idempotency_key="c")
    assert repo.cancel(job_id)
    assert repo.claim("w") is None
