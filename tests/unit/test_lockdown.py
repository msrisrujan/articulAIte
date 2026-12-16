from __future__ import annotations

import pytest

from app.agents.gateway.base import AgentCall
from app.agents.gateway.lockdown import (
    BLOCKED_BUILTIN_TOOLS,
    STRUCTURED_OUTPUT_TOOL,
    LockdownVariant,
    build_options,
    make_deny_hook,
)
from app.settings import AgentRole, Settings

pytestmark = pytest.mark.security

CALL = AgentCall(AgentRole.DOMAIN_JUDGE, "sys", "payload", {"type": "object"}, "p1", 0.1, 3)


def test_options_are_locked_down(settings: Settings) -> None:
    opts = build_options(CALL, settings, [])
    assert opts.setting_sources == []
    assert opts.strict_mcp_config is True
    assert opts.mcp_servers == {}
    assert opts.permission_mode == "dontAsk"
    assert opts.tools == []
    assert opts.cwd == str(settings.agent_sandbox_dir)
    for name in ("Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Agent"):
        assert name in opts.disallowed_tools
    assert "mcp__*" in opts.disallowed_tools
    assert STRUCTURED_OUTPUT_TOOL not in opts.disallowed_tools
    assert "*" not in opts.disallowed_tools  # would also block structured output
    assert opts.allowed_tools == []
    assert opts.output_format == {"type": "json_schema", "schema": {"type": "object"}}
    assert opts.max_budget_usd == 0.1 and opts.max_turns == 3
    assert opts.system_prompt == "sys"


def test_env_forces_plan_sign_in_and_skips_history(settings: Settings) -> None:
    env = build_options(CALL, settings, []).env
    assert env["ANTHROPIC_API_KEY"] == ""
    assert env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1"
    assert "CLAUDE_CONFIG_DIR" not in env
    settings.isolate_sdk_config = True
    env = build_options(CALL, settings, []).env
    assert env["CLAUDE_CONFIG_DIR"] == str(settings.sdk_transcript_dir)


def test_deny_list_variant_leaves_tools_unset(settings: Settings) -> None:
    opts = build_options(CALL, settings, [], LockdownVariant.DENY_LIST)
    assert opts.tools is None


def test_model_override_per_role(settings: Settings) -> None:
    assert build_options(CALL, settings, []).model is None  # SDK default, never guessed
    settings.model_overrides = {"domain_judge": "some-model"}
    assert build_options(CALL, settings, []).model == "some-model"


async def test_hook_denies_every_tool_but_structured_output() -> None:
    attempts: list[str] = []
    hook = make_deny_hook(attempts)
    assert await hook({"tool_name": STRUCTURED_OUTPUT_TOOL}, "t0", None) == {}
    for name in (*BLOCKED_BUILTIN_TOOLS, "mcp__evil__exfiltrate", "SomethingNew"):
        out = await hook({"tool_name": name}, "t1", None)
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "mcp__evil__exfiltrate" in attempts and "SomethingNew" in attempts
    assert STRUCTURED_OUTPUT_TOOL not in attempts
