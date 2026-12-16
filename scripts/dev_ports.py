"""Stop `make dev` early, with a plain message, when its ports are already taken.

The usual cause is an earlier `make dev` or `make start` still running in another
Terminal window. Run from backend/ (the Makefile does this).
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.settings import get_settings  # noqa: E402

UI_PORT = int(os.environ.get("ARTICULAITE_UI_PORT", "5173"))  # as in frontend/vite.config.ts


def in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main() -> int:
    settings = get_settings()
    taken = [p for p in (settings.port, UI_PORT) if in_use("127.0.0.1", p)]
    if not taken:
        return 0
    ports = " and ".join(str(p) for p in taken)
    print(f"Port {ports} is already in use, probably by the app running in another Terminal window.")
    print("Press Ctrl+C in that window, or stop it from here with:")
    print(f"  lsof -ti {','.join(f'tcp:{p}' for p in taken)} | xargs kill")
    print("Then run `make dev` again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
