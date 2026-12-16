"""Deleting recordings: on request and by age (spec 12, 13).

Only the audio files go. The transcript, the delivery measurements already taken from
the recording and the feedback stay, and the recording is marked deleted so the UI
can say why playback is unavailable.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Attempt, AudioAsset
from app.services.context import AppContext

BUSY = ("UPLOADED", "PROCESSING", "EVALUATING")
CHECK_EVERY_S = 6 * 3600


def delete_recording(ctx: AppContext, db: Session, audio: AudioAsset) -> None:
    """Mark the recording deleted and remove its files, inside the caller's transaction.

    Files go last: if the database change fails nothing is removed, and if a file
    cannot be removed the change is rolled back and the delete can be repeated.
    """
    keys = [k for k in (audio.storage_key, audio.normalized_key) if k]
    audio.retention_state = "deleted"
    audio.normalized_key = None
    db.flush()
    for key in keys:
        ctx.store.delete(key)


def apply_audio_retention(ctx: AppContext, now: datetime | None = None) -> int:
    """Delete recordings older than the retention setting. Returns how many were deleted."""
    days = ctx.settings.audio_retention_days
    if not days:
        return 0
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).astimezone(UTC)
    with ctx.factory() as db, db.begin():
        rows = list(
            db.scalars(
                select(AudioAsset)
                .join(Attempt, Attempt.id == AudioAsset.attempt_id)
                .where(
                    AudioAsset.retention_state == "kept",
                    Attempt.created_at < cutoff,
                    Attempt.status.not_in(BUSY),
                )
            )
        )
        for audio in rows:
            delete_recording(ctx, db, audio)
    return len(rows)


async def run_daily(ctx: AppContext) -> None:
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        apply_audio_retention(ctx)
