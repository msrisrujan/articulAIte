"""Agent gateway contract.

Every model call in the app goes through an ``AgentGateway``. A call is one isolated,
tool-less, structured request: a role, a system prompt, a user payload and a JSON
schema. The gateway returns a typed ``AgentResult``; it never writes to the database,
never touches files and never decides scores (spec section 6.1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from app.settings import AgentRole


class AgentOutcome(StrEnum):
    SUCCESS = "success"
    SCHEMA_FAILED = "schema_failed"  # SDK exhausted its structured-output retries
    BUDGET_EXCEEDED = "budget_exceeded"  # per-call max_budget_usd hit
    MAX_TURNS = "max_turns"
    USAGE_LIMITED = "usage_limited"  # Claude plan usage limit reached
    REFUSED = "refused"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True)
class AgentCall:
    role: AgentRole
    system_prompt: str
    user_payload: str
    schema: dict[str, Any]
    prompt_version: str
    max_budget_usd: float | None = None
    max_turns: int | None = None


@dataclass
class UsageReport:
    """What the runtime told us about usage. ``None`` means not reported, never zero."""

    estimated_cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_usage: dict[str, Any] | None = None
    rate_limit_status: str | None = None  # allowed | allowed_warning | rejected
    rate_limit_resets_at: int | None = None
    rate_limit_utilization: float | None = None


@dataclass
class AgentResult:
    outcome: AgentOutcome
    role: AgentRole
    prompt_version: str
    model: str | None
    output: dict[str, Any] | None = None
    usage: UsageReport = field(default_factory=UsageReport)
    session_id: str | None = None
    duration_ms: int | None = None
    error: str | None = None
    tool_attempts: list[str] = field(default_factory=list)  # names of tools the model tried
    is_fixture: bool = False  # True only for the mock gateway

    @property
    def ok(self) -> bool:
        return self.outcome is AgentOutcome.SUCCESS and self.output is not None


class AgentGateway(Protocol):
    name: str

    async def run(self, call: AgentCall) -> AgentResult: ...
