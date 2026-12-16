"""Download the natural question voice once (`make voices`).

The Kokoro model files come from the kokoro-onnx project's GitHub release and are
checked against their published SHA-256 before use. About 350 MB, stored under
data/models/kokoro. After this, questions are read on this computer; nothing is sent.
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.audio.voice import VoiceError, download  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> int:
    settings = get_settings()
    settings.ensure_dirs()
    try:
        folder = download(settings, fetch=lambda url: urllib.request.urlopen(url, timeout=60))  # noqa: S310
    except VoiceError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    print(f"Ready: {folder}")
    print("Restart the app; the natural voice is used automatically (Settings, Voice, to pick one).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
