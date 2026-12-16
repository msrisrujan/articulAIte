"""Delete SDK transcripts written by this app's agents: `make purge-sdk-sessions`.

Only sessions whose working directory is the app's agent sandbox are touched.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.sdk_sessions import purge_app_sessions  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> int:
    n = purge_app_sessions(get_settings())
    print(f"Deleted {n} app-owned SDK session transcript(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
