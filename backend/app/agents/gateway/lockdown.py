"""Locked-down Claude Agent SDK options shared by every agent call.

Design (spec section 6 and 13, plan "Standard agent call"):

* No filesystem settings, skills, CLAUDE.md or MCP servers are loaded.
* Every built-in tool is removed from the model's context and also denied by a
  ``PreToolUse`` hook, as defence in depth.
* The one exception is ``StructuredOutput``, the internal tool the SDK uses to return
  ``output_format`` results. Blocking it would break structured output; whether the
  lockdown variants below keep it working is exactly what ``scripts/sdk_spike.py``
  verifies against a live sign-in.
* ``permission_mode="dontAsk"`` turns anything that would prompt into a denial.
* The working directory is an empty, app-owned folder.
* ``ANTHROPIC_API_KEY`` is blanked so the CLI uses the user's Claude plan sign-in
  rather than silently billing a key that happens to be in the environment (ADR 0002).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

from app.agents.gateway.base import AgentCall
from app.settings import Settings

STRUCTURED_OUTPUT_TOOL = "StructuredOutput"

# Built-in Claude Code tools the app never wants an agent to have. Listed by bare
# name so they are removed from the request entirely (docs: "Configure permissions").
BLOCKED_BUILTIN_TOOLS: tuple[str, ...] = (
    "Agent",
    "AskUserQuestion",
    "Bash",
    "BashOutput",
    "Edit",
    "ExitPlanMode",
    "Glob",
    "Grep",
    "KillShell",
    "LS",
    "MultiEdit",
    "NotebookEdit",
    "Read",
    "Skill",
    "SlashCommand",
    "Task",
    "TodoWrite",
    "WebFetch",
    "WebSearch",
    "Write",
)
BLOCKED_TOOL_PATTERNS: tuple[str, ...] = ("mcp__*",)


class LockdownVariant(StrEnum):
    """Alternative ways to express "no tools". The spike picks the one that works."""

    # tools=[] plus explicit deny list plus hook (preferred if structured output survives)
    EMPTY_TOOLS = "empty_tools"
    # leave `tools` unset; rely on deny list plus hook
    DENY_LIST = "deny_list"


HookFn = Callable[[Any, str | None, Any], Awaitable[dict[str, Any]]]


def make_deny_hook(attempts: list[str]) -> HookFn:
    """PreToolUse hook that denies every tool except StructuredOutput.

    Each attempted tool name is appended to ``attempts`` so callers can report and
    test escalation attempts.
    """

    async def deny_all_but_structured_output(
        hook_input: Any, tool_use_id: str | None, context: Any
    ) -> dict[str, Any]:
        tool_name = str(hook_input.get("tool_name", "")) if isinstance(hook_input, dict) else ""
        if tool_name == STRUCTURED_OUTPUT_TOOL:
            return {}
        attempts.append(tool_name or "<unknown>")
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "Tools are disabled for this application.",
            }
        }

    return deny_all_but_structured_output


def sdk_env(settings: Settings) -> dict[str, str]:
    env = {
        # Plan sign-in only: never let a stray key in the environment take over.
        "ANTHROPIC_API_KEY": "",
        # Judges and interviewer turns are rebuilt from app history; don't keep
        # transcript copies we would then have to clean up.
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "DISABLE_AUTOUPDATER": "1",
    }
    if settings.isolate_sdk_config:
        env["CLAUDE_CONFIG_DIR"] = str(settings.sdk_transcript_dir)
    return env


def build_options(
    call: AgentCall,
    settings: Settings,
    attempts: list[str],
    variant: LockdownVariant = LockdownVariant.EMPTY_TOOLS,
) -> ClaudeAgentOptions:
    kwargs: dict[str, Any] = {
        "system_prompt": call.system_prompt,
        "model": settings.model_for(call.role),
        "cwd": str(settings.agent_sandbox_dir),
        "setting_sources": [],
        "strict_mcp_config": True,
        "mcp_servers": {},
        "disallowed_tools": [*BLOCKED_BUILTIN_TOOLS, *BLOCKED_TOOL_PATTERNS],
        "permission_mode": "dontAsk",
        "hooks": {
            "PreToolUse": [HookMatcher(matcher=None, hooks=[make_deny_hook(attempts)])]  # type: ignore[list-item]
        },
        "max_turns": call.max_turns or settings.max_turns_default,
        "max_budget_usd": call.max_budget_usd,
        "output_format": {"type": "json_schema", "schema": call.schema},
        "env": sdk_env(settings),
    }
    if variant is LockdownVariant.EMPTY_TOOLS:
        kwargs["tools"] = []
    return ClaudeAgentOptions(**kwargs)
