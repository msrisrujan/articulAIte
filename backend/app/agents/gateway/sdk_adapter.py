"""Real gateway backed by the Claude Agent SDK.

One isolated ``query()`` per call (spec section 6: judges are one-shot; the plan makes
interviewer turns stateless too, rebuilt from app history). We consume the message
stream to the end rather than ``break`` out of it, as the SDK docs advise.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    RateLimitEvent,
    ResultMessage,
    SystemMessage,
    ToolUseBlock,
    query,
)

from app.agents.gateway.base import AgentCall, AgentOutcome, AgentResult, UsageReport
from app.agents.gateway.lockdown import STRUCTURED_OUTPUT_TOOL, LockdownVariant, build_options
from app.settings import Settings

QueryFn = Callable[..., AsyncIterator[Any]]

_SUBTYPE_OUTCOME = {
    "error_max_structured_output_retries": AgentOutcome.SCHEMA_FAILED,
    "error_max_budget_usd": AgentOutcome.BUDGET_EXCEEDED,
    "error_max_turns": AgentOutcome.MAX_TURNS,
    "error_during_execution": AgentOutcome.ERROR,
}


def result_to_outcome(result: ResultMessage, rate_limited: bool) -> tuple[AgentOutcome, str | None]:
    """Map an SDK ResultMessage to an app outcome. Pure; unit tested."""
    if result.subtype in _SUBTYPE_OUTCOME:
        outcome = _SUBTYPE_OUTCOME[result.subtype]
        if outcome is AgentOutcome.ERROR and rate_limited:
            outcome = AgentOutcome.USAGE_LIMITED
        return outcome, result.subtype
    if result.stop_reason == "refusal":
        return AgentOutcome.REFUSED, "refusal"
    if result.is_error:
        if rate_limited:
            return AgentOutcome.USAGE_LIMITED, "usage limit reached"
        return AgentOutcome.ERROR, str(result.errors or result.api_error_status or "is_error")
    if result.structured_output is None:
        return AgentOutcome.SCHEMA_FAILED, "success without structured_output"
    return AgentOutcome.SUCCESS, None


class SdkGateway:
    name = "sdk"

    def __init__(
        self,
        settings: Settings,
        variant: LockdownVariant = LockdownVariant.EMPTY_TOOLS,
        query_fn: QueryFn = query,
    ) -> None:
        self._settings = settings
        self._variant = variant
        self._query = query_fn  # injectable for contract tests
        self.last_init: dict[str, Any] | None = None  # SystemMessage init data, for the spike

    async def run(self, call: AgentCall) -> AgentResult:
        self._settings.ensure_dirs()
        attempts: list[str] = []
        options = build_options(call, self._settings, attempts, self._variant)
        usage = UsageReport()
        result_msg: ResultMessage | None = None
        model = self._settings.model_for(call.role)
        started = time.monotonic()

        async def consume() -> None:
            nonlocal result_msg
            async for message in self._query(prompt=call.user_payload, options=options):
                if isinstance(message, SystemMessage) and message.subtype == "init":
                    self.last_init = dict(message.data)
                elif isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, ToolUseBlock) and block.name != STRUCTURED_OUTPUT_TOOL:
                            attempts.append(block.name)
                elif isinstance(message, RateLimitEvent):
                    info = message.rate_limit_info
                    usage.rate_limit_status = info.status
                    usage.rate_limit_resets_at = info.resets_at
                    usage.rate_limit_utilization = info.utilization
                elif isinstance(message, ResultMessage):
                    result_msg = message

        error: str | None = None
        try:
            async with asyncio.timeout(self._settings.call_timeout_s):
                await consume()
        except TimeoutError:
            return self._fail(call, model, AgentOutcome.TIMEOUT, "timeout", usage, attempts, started)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - SDK raises after an error result
            error = f"{type(exc).__name__}: {exc}"

        rate_limited = usage.rate_limit_status == "rejected"
        if result_msg is None:
            outcome = AgentOutcome.USAGE_LIMITED if rate_limited else AgentOutcome.ERROR
            return self._fail(call, model, outcome, error or "no result", usage, attempts, started)

        outcome, reason = result_to_outcome(result_msg, rate_limited)
        usage.estimated_cost_usd = result_msg.total_cost_usd
        if result_msg.usage:
            usage.input_tokens = result_msg.usage.get("input_tokens")
            usage.output_tokens = result_msg.usage.get("output_tokens")
        usage.model_usage = result_msg.model_usage
        for denial in result_msg.permission_denials or []:
            name = denial.get("tool_name") if isinstance(denial, dict) else None
            if name and name not in attempts:
                attempts.append(name)
        return AgentResult(
            outcome=outcome,
            role=call.role,
            prompt_version=call.prompt_version,
            model=model,
            output=result_msg.structured_output if outcome is AgentOutcome.SUCCESS else None,
            usage=usage,
            session_id=result_msg.session_id,
            duration_ms=result_msg.duration_ms,
            error=reason or error,
            tool_attempts=attempts,
        )

    @staticmethod
    def _fail(
        call: AgentCall,
        model: str | None,
        outcome: AgentOutcome,
        error: str,
        usage: UsageReport,
        attempts: list[str],
        started: float,
    ) -> AgentResult:
        return AgentResult(
            outcome=outcome,
            role=call.role,
            prompt_version=call.prompt_version,
            model=model,
            usage=usage,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=error,
            tool_attempts=attempts,
        )
