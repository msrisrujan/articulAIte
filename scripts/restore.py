"""Restore a backup into a new data folder:

    make restore ARGS="--from data/backups/20261210-120000 --to ~/articulaite-restored"

The folder you restore into must be new or empty, so the data the app is using now is
never overwritten. Every file is checked against the backup's manifest first. Then
start the app on the restored folder:

    ARTICULAITE_DATA_DIR=~/articulaite-restored make start
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.backup import BackupError, restore_backup  # noqa: E402


def _path(text: str) -> Path:
    """A path as typed where `make` was run (the Makefile runs this script from backend/)."""
    path = Path(text).expanduser()
    return path if path.is_absolute() else Path(os.environ.get("ARTICULAITE_INVOKE_DIR") or Path.cwd()) / path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", required=True, help="the backup folder")
    ap.add_argument("--to", dest="dest", required=True, help="a new or empty folder to restore into")
    args = ap.parse_args()
    try:
        result = restore_backup(_path(args.src), _path(args.dest))
    except BackupError as exc:
        print(f"Not restored: {exc.message}")
        return 1
    counts = result["counts"]
    print(f"Restored into {result['destination']}")
    print(
        f"  {counts.get('sessions')} session(s), {counts.get('answers')} answer(s), "
        f"{result['recordings_restored']} recording file(s); database schema {result['schema_revision']}"
    )
    if result["recordings_not_in_backup"]:
        print(
            f"  {result['recordings_not_in_backup']} recording(s) were not in this backup. Their "
            "transcripts and feedback are restored; playback is marked unavailable."
        )
    print("The speech model is not part of a backup: run `make models` once for the restored folder,")
    print("or copy the old data folder's `models` directory into it.")
    print(f"Start the app on it with: ARTICULAITE_DATA_DIR={result['destination']} make start")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
