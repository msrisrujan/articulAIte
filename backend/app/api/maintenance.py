"""Backups, cleanup and the usage summary (spec 11, 13, 15 Phase 3).

A backup is made only when asked for and stays on this computer. Restoring is a
Terminal command, on purpose: it builds a separate data folder and never overwrites
the one in use, so there is nothing here that could replace live data from a browser.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api import deps
from app.api.errors import ApiError
from app.db.models import Attempt
from app.services import audit, backup, calibration, cleanup, usage_summary
from app.services.backup import BackupError
from app.services.context import AppContext

router = APIRouter(prefix="/api/v1")
ContextDep = Annotated[AppContext, Depends(deps.context)]
BackupName = Annotated[str, Path(pattern=r"^\d{8}-\d{6}(-\d{1,3})?$")]
BUSY = ("UPLOADED", "PROCESSING", "EVALUATING")


class BackupView(BaseModel):
    name: str
    created_at: str
    app_version: str
    schema_revision: str | None
    recordings_included: bool
    recordings_missing: int  # recording files that were already gone when the backup was made
    counts: dict[str, int | None]
    files: int
    bytes: int | None  # None: an older backup without a file list
    restorable: bool


class BackupList(BaseModel):
    folder: str  # where backups are on this computer
    backups: list[BackupView]
    restore_command: str  # the Terminal command, with the newest backup filled in when there is one
    start_command: str


class BackupRequest(BaseModel):
    include_recordings: bool = False


class BackupDeleted(BaseModel):
    deleted: bool


class CleanupResult(BaseModel):
    orphan_files_deleted: int
    # None: the SDK's transcripts could not be listed, so how many there are is unknown.
    sdk_transcripts_deleted: int | None
    voice_clips_deleted: int = 0  # spoken questions kept to save making them again


class UsageRow(BaseModel):
    calls: int  # calls that reached a model
    sample_calls: int  # calls answered by the mock gateway; no model was used
    calls_without_cost: int  # the SDK reported no estimate for these
    reported_usd_estimate: float | None  # None when no call reported one
    counted_usd_estimate: float  # what the usage guard counts, reservations included


class UsageDay(UsageRow):
    date: str  # UTC


class UsageRole(UsageRow):
    role: str


class UsageSummary(BaseModel):
    days: int
    from_date: str
    to_date: str
    total: UsageRow
    by_day: list[UsageDay]
    by_role: list[UsageRole]
    session_cap_usd_estimate: float
    day_cap_usd_estimate: float
    gateway_mode: str


def _listing(ctx: AppContext) -> BackupList:
    folder = backup.backups_dir(ctx.settings)
    backups = backup.list_backups(ctx.settings)
    newest = next((b["name"] for b in backups if b["restorable"]), "<backup name>")
    return BackupList(
        folder=str(folder),
        backups=[BackupView.model_validate(b) for b in backups],
        restore_command=f'make restore ARGS="--from {folder / newest} --to ~/articulaite-restored"',
        start_command="ARTICULAITE_DATA_DIR=~/articulaite-restored make start",
    )


@router.get("/backups")
async def list_backups(ctx: ContextDep) -> BackupList:
    return _listing(ctx)


@router.post("/backups", status_code=201)
async def create_backup(body: BackupRequest, ctx: ContextDep) -> BackupList:
    """Copy the database (and the recordings, when asked) into a new backup folder."""
    try:
        manifest = await asyncio.to_thread(
            backup.create_backup, ctx.settings, include_recordings=body.include_recordings
        )
    except BackupError as exc:
        raise ApiError(409, exc.code, exc.message) from exc
    with ctx.factory() as db, db.begin():
        audit.record(
            db,
            "backup.created",
            "backup",
            manifest["name"],
            recordings_included=body.include_recordings,
            files=len(manifest["files"]),
            schema=manifest["schema_revision"],
        )
    return _listing(ctx)


@router.delete("/backups/{name}")
async def delete_backup(name: BackupName, ctx: ContextDep, confirm: bool = False) -> BackupDeleted:
    if not confirm:
        raise ApiError(400, "confirmation_required", "Confirm that this backup should be deleted.")
    try:
        await asyncio.to_thread(backup.delete_backup, ctx.settings, name)
    except BackupError as exc:
        raise ApiError(404, exc.code, exc.message) from exc
    with ctx.factory() as db, db.begin():
        audit.record(db, "backup.deleted", "backup", name)
    return BackupDeleted(deleted=True)


def busy(ctx: AppContext, db: Any) -> bool:
    """True while an answer is being processed or a calibration run is under way."""
    answers = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.status.in_(BUSY)))
    return bool(answers) or calibration.active_run(db) is not None


@router.post("/data/cleanup")
async def clean_up(ctx: ContextDep) -> CleanupResult:
    """Remove what the app left outside its database: recording files nothing refers to,
    and the SDK's transcripts of this app's own model calls. Nothing else is touched."""
    with ctx.factory() as db, db.begin():
        if busy(ctx, db):
            raise ApiError(
                409, "busy", "Something is still being processed. Try again in a moment.", retryable=True
            )
        result = cleanup.clean(ctx, db)
        audit.record(db, "data.cleaned", "data", **result)
    return CleanupResult.model_validate(result)


@router.get("/usage")
async def get_usage(ctx: ContextDep, days: Annotated[int, Query(ge=1, le=365)] = 30) -> UsageSummary:
    """Model calls and the SDK's cost estimates by day and by role. Estimates under your
    Claude plan, not bills; a call with no estimate is shown as unknown, never as zero."""
    with ctx.factory() as db:
        data = usage_summary.summary(db, days=days)
    return UsageSummary(
        **data,
        session_cap_usd_estimate=ctx.settings.session_usage_cap_usd,
        day_cap_usd_estimate=ctx.settings.daily_usage_cap_usd,
        gateway_mode=ctx.settings.gateway_mode.value,
    )
