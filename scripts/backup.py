"""Back up the app's data: `make backup` (add ARGS=--include-media for recordings).

Safe while the app is running. The backup is a folder under data/backups with the
database, optionally the recordings, and a manifest that `make restore` checks.
Nothing is uploaded anywhere.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.backup import BackupError, backups_dir, create_backup  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-media", action="store_true", help="also copy the recordings")
    args = ap.parse_args()
    settings = get_settings()
    try:
        manifest = create_backup(settings, include_recordings=args.include_media)
    except BackupError as exc:
        print(exc.message)
        return 1
    dest = backups_dir(settings) / manifest["name"]
    recordings = len(manifest["files"]) - 1
    print(f"Backup written to {dest}")
    print(
        f"  database schema {manifest['schema_revision']}, "
        + (f"{recordings} recording file(s)" if args.include_media else "recordings not included")
    )
    if manifest["recordings_missing"]:
        print(f"  {manifest['recordings_missing']} recording file(s) were already missing from disk.")
    print(f'Restore it with: make restore ARGS="--from {dest} --to <a new folder>"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
