"""Print readiness checks without starting the server: `make doctor`."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.session import make_engine, make_session_factory  # noqa: E402
from app.services.health import run_all  # noqa: E402
from app.settings import get_settings  # noqa: E402

ICON = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "not_configured": "--  "}


def main() -> int:
    settings = get_settings()
    settings.ensure_dirs()
    report = asyncio.run(run_all(settings, make_session_factory(make_engine(settings.db_path))))
    print(
        f"gateway: {report['gateway_mode']}  sdk: {report['versions']['sdk']}  "
        f"claude code: {report['versions']['cli']}"
    )
    for c in report["checks"]:
        print(f"[{ICON[c['status']]}] {c['name']:<16} {c['detail']}")
    return 1 if report["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
