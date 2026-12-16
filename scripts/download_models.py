"""Download the local speech-to-text model once (`make models`)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.audio.stt import download_model  # noqa: E402
from app.db.session import make_engine, make_session_factory  # noqa: E402
from app.services.runtime_settings import load_overrides  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> int:
    settings = get_settings()
    settings.ensure_dirs()
    # Use the model chosen on the Settings page, if one was saved.
    load_overrides(make_session_factory(make_engine(settings.db_path)), settings)
    print(f"Downloading speech model {settings.stt_model} to {settings.models_dir} ...")
    path = download_model(settings.stt_model, settings.models_dir)
    print(f"Ready: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
