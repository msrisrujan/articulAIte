"""Backups and restore (spec 13, 15 Phase 3).

A backup is a folder under ``data/backups`` holding a consistent copy of the database
(SQLite's online backup, safe while the app runs), optionally the recordings, and a
manifest with the app version, the database schema, counts, and the size and SHA-256
of every file. Nothing is ever uploaded, and a backup is made only when asked for.

Restore never touches the data folder in use. It rebuilds a backup into a fresh, empty
folder, after checking every file against the manifest, and the app is then started on
that folder. Recordings a backup left out are marked as not kept, so nothing offers to
play a file that is not there.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app import __version__
from app.audio.storage import KEY_RE
from app.db.models import AudioAsset
from app.db.session import make_engine, make_session_factory
from app.services import audit
from app.services.health import known_schemas
from app.settings import Settings

FORMAT = 1
APP_NAME = "articulaite"
DB_NAME = "articulaite.sqlite3"
MANIFEST = "manifest.json"
MEDIA_DIR = "media"
NAME_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")
COUNTS = {
    "sessions": "SELECT COUNT(*) FROM session",
    "answers": "SELECT COUNT(*) FROM attempt",
    "evaluations": "SELECT COUNT(*) FROM evaluation_run",
    "sources": "SELECT COUNT(*) FROM source",
    "rubric_versions": "SELECT COUNT(*) FROM rubric_version",
    "recordings": "SELECT COUNT(*) FROM audio_asset WHERE retention_state = 'kept'",
}


class BackupError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def backups_dir(settings: Settings) -> Path:
    return settings.data_dir / "backups"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_entry(root: Path, path: Path) -> dict[str, Any]:
    return {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size, "sha256": _sha256(path)}


def _schema(con: sqlite3.Connection) -> str | None:
    try:
        row = con.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row else None


def _counts(con: sqlite3.Connection) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for name, sql in COUNTS.items():
        try:
            out[name] = int(con.execute(sql).fetchone()[0])
        except sqlite3.Error:
            out[name] = None  # an older schema without that table: unknown, not zero
    return out


def _kept_keys(con: sqlite3.Connection) -> list[str]:
    rows = con.execute(
        "SELECT storage_key, normalized_key FROM audio_asset WHERE retention_state = 'kept'"
    ).fetchall()
    return sorted({k for row in rows for k in row if k and KEY_RE.fullmatch(k)})


def create_backup(
    settings: Settings, *, include_recordings: bool, now: datetime | None = None
) -> dict[str, Any]:
    """Write a new backup folder and return its manifest (with its ``name``)."""
    if not settings.db_path.exists():
        raise BackupError("no_database", "There is no database to back up yet.")
    root = backups_dir(settings)
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    base = stamp.strftime("%Y%m%d-%H%M%S")
    name, n = base, 1
    while (root / name).exists():
        n += 1
        name = f"{base}-{n}"
    dest = root / name
    dest.mkdir(mode=0o700)
    try:
        db_copy = dest / DB_NAME
        src = sqlite3.connect(f"{settings.db_path.as_uri()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(db_copy)
            try:
                with dst:
                    src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        db_copy.chmod(0o600)
        con = sqlite3.connect(f"{db_copy.as_uri()}?mode=ro", uri=True)
        try:
            schema, counts = _schema(con), _counts(con)
            keys = _kept_keys(con) if include_recordings else []
        finally:
            con.close()
        files = [_file_entry(dest, db_copy)]
        missing = 0
        if include_recordings:
            media = dest / MEDIA_DIR
            media.mkdir(mode=0o700)
            # Only recordings the copied database refers to: the two always agree.
            for key in keys:
                source = settings.media_dir / key
                if not source.is_file() or source.is_symlink():
                    missing += 1
                    continue
                target = media / key
                shutil.copyfile(source, target)
                target.chmod(0o600)
                files.append(_file_entry(dest, target))
        manifest: dict[str, Any] = {
            "format": FORMAT,
            "app": APP_NAME,
            "app_version": __version__,
            "created_at": stamp.isoformat(),
            "schema_revision": schema,
            "recordings_included": include_recordings,
            "recordings_missing": missing,
            "counts": counts,
            "files": files,
        }
        path = dest / MANIFEST
        path.write_text(json.dumps(manifest, indent=2) + "\n")
        path.chmod(0o600)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return {**manifest, "name": name}


def _summary(name: str, manifest: dict[str, Any]) -> dict[str, Any]:
    files = manifest.get("files")
    listed = files if isinstance(files, list) else []
    known = manifest.get("format") == FORMAT and bool(listed)
    return {
        "name": name,
        "created_at": str(manifest.get("created_at") or ""),
        "app_version": str(manifest.get("app_version") or ""),
        "schema_revision": manifest.get("schema_revision"),
        "recordings_included": bool(
            manifest.get("recordings_included", manifest.get("media_included", False))
        ),
        "recordings_missing": int(manifest.get("recordings_missing") or 0),
        "counts": dict(manifest.get("counts") or {}),
        "files": len(listed),
        "bytes": sum(int(f.get("bytes") or 0) for f in listed if isinstance(f, dict)) if known else None,
        # False for a folder written before backups carried file checksums: it can be kept,
        # but `make restore` cannot check it and refuses it.
        "restorable": known,
    }


def list_backups(settings: Settings) -> list[dict[str, Any]]:
    """Backups in the data folder, newest first. Folders that are not backups are ignored."""
    root = backups_dir(settings)
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name, reverse=True):
        if not NAME_RE.fullmatch(entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        try:
            manifest = json.loads((entry / MANIFEST).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict):
            out.append(_summary(entry.name, manifest))
    return out


def delete_backup(settings: Settings, name: str) -> None:
    """Remove one backup folder. The name must be a backup's own name: no path is accepted."""
    if not NAME_RE.fullmatch(name):
        raise BackupError("not_found", "Backup not found.")
    root = backups_dir(settings)
    target = root / name
    if target.is_symlink() or not target.is_dir() or target.resolve().parent != root.resolve():
        raise BackupError("not_found", "Backup not found.")
    shutil.rmtree(target)


# --- Restore ------------------------------------------------------------------------------


def _safe_member(path: str) -> bool:
    """A manifest may name the database copy and recordings by key, nothing else."""
    if path == DB_NAME:
        return True
    parts = path.split("/")
    return len(parts) == 2 and parts[0] == MEDIA_DIR and KEY_RE.fullmatch(parts[1]) is not None


def verify_backup(src: Path) -> dict[str, Any]:
    """Check a backup folder against its manifest. Raises ``BackupError`` on any mismatch."""
    if not src.is_dir():
        raise BackupError("not_found", f"{src} is not a backup folder.")
    try:
        manifest = json.loads((src / MANIFEST).read_text())
    except (OSError, ValueError) as exc:
        raise BackupError("bad_manifest", "This folder has no readable manifest.json.") from exc
    if not isinstance(manifest, dict) or manifest.get("app") != APP_NAME:
        raise BackupError("bad_manifest", "This folder is not a backup made by this app.")
    if manifest.get("format") != FORMAT:
        raise BackupError(
            "unsupported_format",
            "This backup was written in a format this version cannot check. Make a new backup "
            "with the version of the app that wrote it.",
        )
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise BackupError("bad_manifest", "The manifest lists no files.")
    seen: set[str] = set()
    for entry in files:
        path = str(entry.get("path", "")) if isinstance(entry, dict) else ""
        if not _safe_member(path) or path in seen:
            raise BackupError("bad_manifest", "The manifest names a file a backup cannot contain.")
        seen.add(path)
        member = src / path
        if member.is_symlink() or not member.is_file():
            raise BackupError("file_missing", f"A file the manifest lists is missing: {path}")
        if member.stat().st_size != entry.get("bytes") or _sha256(member) != entry.get("sha256"):
            raise BackupError("file_changed", f"A file does not match the manifest: {path}")
    if DB_NAME not in seen:
        raise BackupError("bad_manifest", "The manifest does not list the database.")
    return manifest


def _upgrade(db_path: Path) -> None:
    from alembic import command
    from alembic.config import Config

    backend = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.attributes["db_path"] = str(db_path)
    command.upgrade(cfg, "head")


def restore_backup(src: Path, dest: Path) -> dict[str, Any]:
    """Rebuild a backup into ``dest``, a data folder that does not exist yet or is empty.

    The database is checked, brought up to this version's schema, and recordings the
    backup does not contain are marked as not kept.
    """
    manifest = verify_backup(src)
    head, known = known_schemas()
    schema = manifest.get("schema_revision")
    if schema is not None and known and schema not in known:
        raise BackupError(
            "newer_backup",
            f"This backup (schema {schema}) was made by a newer version of the app than this one "
            f"(schema {head}). Update the app, then restore.",
        )
    dest = dest.expanduser()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise BackupError(
            "destination_not_empty",
            f"{dest} already has files in it. Restore needs a new or empty folder, so nothing is "
            "overwritten.",
        )
    dest.mkdir(parents=True, exist_ok=True)
    dest.chmod(0o700)
    media = dest / MEDIA_DIR
    media.mkdir(mode=0o700)
    restored = 0
    for entry in manifest["files"]:
        path = str(entry["path"])
        target = dest / DB_NAME if path == DB_NAME else media / path.split("/")[1]
        shutil.copyfile(src / path, target)
        target.chmod(0o600)
        restored += path != DB_NAME
    db_path = dest / DB_NAME
    con = sqlite3.connect(db_path)
    try:
        check = con.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise BackupError("database_damaged", "The database in this backup failed its integrity check.")
        con.execute("PRAGMA journal_mode=WAL")
    finally:
        con.close()
    _upgrade(db_path)
    engine = make_engine(db_path)
    try:
        with make_session_factory(engine)() as db, db.begin():
            marked = 0
            for audio in db.scalars(select(AudioAsset).where(AudioAsset.retention_state == "kept")):
                key = audio.normalized_key
                if not key or not (media / key).is_file():
                    # No playable file came with the backup: say so instead of offering playback.
                    audio.retention_state, audio.normalized_key = "deleted", None
                    marked += 1
            audit.record(
                db,
                "backup.restored",
                "backup",
                src.name,
                from_app_version=str(manifest.get("app_version") or ""),
                from_schema=schema,
                recordings_restored=restored,
                recordings_not_in_backup=marked,
            )
    finally:
        engine.dispose()
    con = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
    try:
        counts, now_schema = _counts(con), _schema(con)
    finally:
        con.close()
    return {
        "destination": str(dest),
        "schema_revision": now_schema,
        "from_schema_revision": schema,
        "from_app_version": manifest.get("app_version"),
        "recordings_restored": restored,
        "recordings_not_in_backup": marked,
        "counts": counts,
    }
