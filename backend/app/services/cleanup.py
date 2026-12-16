"""Cleaning up what the app owns outside the database (spec 10, 13, 15 Phase 3).

Two kinds of leftovers can exist after a delete:

* recording files in ``data/media`` that no database row refers to any more (a crash
  between the two steps of a delete, or a file left by an older version), and
* the Claude Agent SDK's own transcripts of this app's model calls, which the SDK
  writes outside the app's data folder.

Only files the app itself created are ever touched: media files with the app's own
key pattern, and SDK sessions whose working directory is the app's empty sandbox
folder. Nothing else under ``~/.claude`` is read or removed.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio.storage import KEY_RE
from app.db.models import AudioAsset
from app.services.context import AppContext
from app.services.sdk_sessions import purge_app_sessions

log = logging.getLogger("articulaite.cleanup")
# An upload is written to disk before its database row exists. A file younger than this
# may be one of those, so it is left for the next sweep.
MIN_ORPHAN_AGE_S = 300.0


def referenced_keys(db: Session) -> set[str]:
    rows = db.execute(select(AudioAsset.storage_key, AudioAsset.normalized_key)).all()
    return {k for row in rows for k in row if k}


def sweep_orphan_media(ctx: AppContext, db: Session, *, min_age_s: float = MIN_ORPHAN_AGE_S) -> int:
    """Delete recording files no database row refers to. Returns how many were removed."""
    known = referenced_keys(db)
    cutoff = time.time() - min_age_s
    removed = 0
    for path in ctx.store.root.iterdir():
        if path.is_symlink() or not path.is_file() or not KEY_RE.fullmatch(path.name):
            continue  # not a file this app wrote
        if path.name in known or path.stat().st_mtime > cutoff:
            continue
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def purge_sdk_transcripts(ctx: AppContext) -> int | None:
    """Delete the SDK's transcripts of this app's model calls. Returns how many, or None
    when they could not be listed (which is reported as unknown, never as zero)."""
    try:
        return purge_app_sessions(ctx.settings, ctx.sdk_list_sessions, ctx.sdk_delete_session)
    except Exception as exc:  # noqa: BLE001 - cleanup must never fail the delete it follows
        log.warning("could not clean SDK transcripts: %s", type(exc).__name__)
        return None


def clean(ctx: AppContext, db: Session, *, min_age_s: float = MIN_ORPHAN_AGE_S) -> dict[str, Any]:
    return {
        "orphan_files_deleted": sweep_orphan_media(ctx, db, min_age_s=min_age_s),
        "sdk_transcripts_deleted": purge_sdk_transcripts(ctx),
        # Spoken questions are made again when needed; they can hold a question written
        # for one of your interview plans, so they go with everything else.
        "voice_clips_deleted": ctx.voice.clear_cache() if ctx.voice else 0,
    }
