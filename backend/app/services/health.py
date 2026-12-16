"""Readiness checks for /health (spec section 11).

Each check reports ``ok`` / ``warn`` / ``fail`` / ``not_configured`` plus a short,
secret-free detail. The Claude sign-in check runs the SDK's bundled Claude Code
binary with a fixed argv (``auth status``) and keeps only non-secret fields.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.agents.gateway.lockdown import sdk_env
from app.settings import ApiProvider, GatewayMode, Settings

Status = Literal["ok", "warn", "fail", "not_configured"]
SIGN_IN_FIELDS = ("loggedIn", "authMethod", "apiProvider", "configDirectory", "projectsDirectory")


@dataclass
class Check:
    name: str
    status: Status
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


def bundled_cli_path() -> Path | None:
    try:
        import claude_agent_sdk
    except ImportError:  # pragma: no cover
        return None
    path = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    return path if path.exists() else None


def sdk_versions() -> dict[str, str | None]:
    try:
        from claude_agent_sdk import _version

        sdk = getattr(_version, "__version__", None)
    except ImportError:  # pragma: no cover
        sdk = None
    cli = bundled_cli_path()
    cli_version = None
    if cli and (cli.parent / "claude.version").exists():
        cli_version = (cli.parent / "claude.version").read_text().split()[0]
    return {"sdk": sdk, "cli": cli_version}


def parse_auth_status(raw: str) -> dict[str, Any]:
    """Keep only non-secret fields from ``claude auth status`` JSON."""
    data = json.loads(raw)
    return {k: data.get(k) for k in SIGN_IN_FIELDS}


def check_model_api(settings: Settings) -> Check:
    """The `api` gateway's configuration, checked without calling it. Never shows the key."""
    provider = settings.api_provider
    detail = {"provider": provider.value, "host": settings.api_host(), "model": settings.api_model or None}
    if not settings.api_model:
        return Check("model_api", "fail", "No model set. Put ARTICULAITE_API_MODEL in backend/.env.", detail)
    env_name = "ANTHROPIC_API_KEY" if provider is ApiProvider.ANTHROPIC else "OPENAI_API_KEY"
    has_key = settings.api_key is not None or bool(os.environ.get(env_name))
    local = bool(settings.api_base_url.strip())
    if not has_key and not local:
        note = " (or sign in with `ant auth login`)" if provider is ApiProvider.ANTHROPIC else ""
        return Check(
            "model_api",
            "warn",
            f"No API key found. Set ARTICULAITE_API_KEY or {env_name} in backend/.env{note}.",
            {**detail, "key": "missing"},
        )
    return Check(
        "model_api",
        "ok",
        f"Model {settings.api_model} at {settings.api_host()} (not called by this check).",
        {**detail, "key": "set" if has_key else "not needed"},
    )


async def check_sign_in(settings: Settings) -> Check:
    if settings.gateway_mode is GatewayMode.MOCK:
        return Check("claude_sign_in", "not_configured", "Mock mode: no model calls are made.")
    if settings.gateway_mode is GatewayMode.API:
        return check_model_api(settings)
    cli = bundled_cli_path()
    if cli is None:
        return Check("claude_sign_in", "fail", "Bundled Claude Code binary not found.")
    env = {**os.environ, **sdk_env(settings)}
    try:
        proc = await asyncio.create_subprocess_exec(
            str(cli),
            "auth",
            "status",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
        info = parse_auth_status(out.decode())
    except (TimeoutError, ValueError, OSError) as exc:
        return Check("claude_sign_in", "fail", f"Could not read sign-in status ({type(exc).__name__}).")
    if not info.get("loggedIn"):
        return Check(
            "claude_sign_in",
            "fail",
            "Not signed in. Run `make signin` in a terminal and sign in with your Claude plan.",
            info,
        )
    if info.get("authMethod") not in ("claude.ai", "oauth", "subscription"):
        return Check(
            "claude_sign_in",
            "warn",
            f"Signed in with method '{info.get('authMethod')}'. "
            "This app is meant to run on your Claude plan sign-in.",
            info,
        )
    return Check("claude_sign_in", "ok", "Signed in with your Claude plan.", info)


def known_schemas() -> tuple[str | None, frozenset[str]]:
    """The newest migration this code ships with, and every revision it knows."""
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        backend = Path(__file__).resolve().parents[2]
        cfg = Config(str(backend / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend / "migrations"))
        script = ScriptDirectory.from_config(cfg)
        return script.get_current_head(), frozenset(r.revision for r in script.walk_revisions())
    except Exception:  # noqa: BLE001 - a packaging problem must not take /health down
        return None, frozenset()


def _schema_message(current: str | None) -> str | None:
    """Why this database cannot be used by this version of the app, or None if it can."""
    expected, known = known_schemas()
    if expected is None or current == expected:
        return None
    if current is None:
        return "The database has not been set up. Run `make migrate`."
    if current not in known:
        return (
            f"The database (schema {current}) was written by a newer version of the app than this "
            f"one (schema {expected}). Update the app with `git pull` and `make setup`."
        )
    return (
        f"The database is at schema {current} and this version of the app needs {expected}. "
        "Run `make migrate`. Your sessions and recordings are kept."
    )


def schema_problem(settings: Settings) -> str | None:
    """Checked before the server starts, so an out-of-date database gives one clear line
    instead of a failed startup."""
    if not settings.db_path.exists():
        return "There is no database yet. Run `make setup`, then start the app again."
    try:
        con = sqlite3.connect(f"{settings.db_path.as_uri()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        row = None
    message = _schema_message(row[0] if row else None)
    return f"{message} Then start the app again." if message else None


def check_db(factory: sessionmaker[Session]) -> Check:
    try:
        with factory() as db:
            version = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
            journal = db.execute(text("PRAGMA journal_mode")).scalar()
    except Exception as exc:  # noqa: BLE001
        return Check("database", "fail", f"Database not ready ({type(exc).__name__}). Run `make migrate`.")
    message = _schema_message(version)
    if message:
        return Check("database", "fail", message, {"schema": version})
    return Check("database", "ok", f"Schema {version}, journal {journal}.", {"schema": version})


def check_ffmpeg() -> Check:
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ff and fp:
        return Check("ffmpeg", "ok", "ffmpeg and ffprobe found.")
    return Check("ffmpeg", "fail", "ffmpeg/ffprobe not on PATH. Install with `brew install ffmpeg`.")


def check_stt(settings: Settings) -> Check:
    if settings.stt_provider == "fixture":
        return Check(
            "speech_to_text",
            "warn",
            "Test speech provider is active: transcripts are sample text, not your speech. "
            "Unset ARTICULAITE_STT_PROVIDER for real transcription.",
        )
    try:
        from app.audio.stt import model_is_downloaded
    except ImportError:
        return Check("speech_to_text", "fail", "faster-whisper is not installed. Run `make setup`.")
    if model_is_downloaded(settings.stt_model, settings.models_dir):
        return Check("speech_to_text", "ok", f"Local model {settings.stt_model} ready.")
    return Check(
        "speech_to_text",
        "not_configured",
        f"Speech model {settings.stt_model} not downloaded. Run `make models` (one-time, about 500 MB).",
    )


def check_tts(settings: Settings) -> Check:
    from app.audio import voice

    if settings.tts_provider == "fixture":
        return Check("text_to_speech", "warn", "Test voice is active: questions play as silence.")
    if voice.installed(settings):
        if settings.voice_engine == "browser":
            return Check("text_to_speech", "ok", "Natural voice downloaded; Settings uses browser voices.")
        return Check("text_to_speech", "ok", "Natural voice ready (made on this computer).")
    return Check(
        "text_to_speech",
        "warn",
        "Questions use the browser's built-in voices. "
        "For a natural voice run `make voices` (about 350 MB, once).",
    )


def check_sdk_transcripts(settings: Settings) -> Check:
    """Count transcripts the SDK kept for app calls (should stay 0 with history skipped)."""
    try:
        from app.services.sdk_sessions import list_app_sessions

        n = len(list_app_sessions(settings))
    except Exception as exc:  # noqa: BLE001
        return Check("sdk_transcripts", "warn", f"Could not list SDK sessions ({type(exc).__name__}).")
    if n == 0:
        return Check("sdk_transcripts", "ok", "No app transcripts kept by the SDK.", {"count": 0})
    return Check(
        "sdk_transcripts",
        "warn",
        f"{n} app transcript(s) kept by the SDK. Run `make purge-sdk-sessions` to delete them.",
        {"count": n},
    )


async def run_all(settings: Settings, factory: sessionmaker[Session]) -> dict[str, Any]:
    checks = [
        check_db(factory),
        check_ffmpeg(),
        check_stt(settings),
        check_tts(settings),
        await check_sign_in(settings),
        check_sdk_transcripts(settings),
    ]
    worst = "ok"
    for c in checks:
        if c.status == "fail":
            worst = "fail"
        elif c.status == "warn" and worst == "ok":
            worst = "warn"
    return {
        "status": worst,
        "gateway_mode": settings.gateway_mode.value,
        "versions": sdk_versions(),
        "checks": [asdict(c) for c in checks],
    }
