"""App-owned SDK session transcripts (ADR 0002).

Every agent call runs with ``cwd`` = the app's empty sandbox folder, so any
transcript the SDK writes lands under that folder's project key in the normal
Claude config dir. We list and delete only sessions whose ``cwd`` is that sandbox,
never the user's other Claude Code history.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import claude_agent_sdk

from app.settings import Settings

ListFn = Callable[..., list[Any]]
DeleteFn = Callable[..., None]


def _is_app_session(info: Any, sandbox: Path) -> bool:
    cwd = getattr(info, "cwd", None)
    return cwd is not None and Path(cwd).resolve() == sandbox.resolve()


def list_app_sessions(settings: Settings, list_fn: ListFn | None = None) -> list[Any]:
    list_fn = list_fn or claude_agent_sdk.list_sessions
    sandbox = settings.agent_sandbox_dir
    infos = list_fn(directory=str(sandbox), include_worktrees=False)
    return [i for i in infos if _is_app_session(i, sandbox)]


def purge_app_sessions(
    settings: Settings, list_fn: ListFn | None = None, delete_fn: DeleteFn | None = None
) -> int:
    delete_fn = delete_fn or claude_agent_sdk.delete_session
    sessions = list_app_sessions(settings, list_fn)
    for info in sessions:
        delete_fn(info.session_id, directory=str(settings.agent_sandbox_dir))
    return len(sessions)
