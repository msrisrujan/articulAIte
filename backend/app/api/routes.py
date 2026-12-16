"""Phase 0 API: health, local token, settings view, agent smoke test."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.agents.gateway import AgentCall, AgentOutcome
from app.agents.runner import USAGE_CAP_ERROR
from app.agents.schemas.base import to_sdk_schema
from app.agents.schemas.smoke import SMOKE_PROMPT_VERSION, SMOKE_SYSTEM_PROMPT, SmokeAnswer
from app.api import deps
from app.api.errors import ApiError
from app.services import health
from app.services.context import AppContext
from app.settings import AgentRole, Settings
from app.usage.ledger import CapDecision

router = APIRouter(prefix="/api/v1")

SettingsDep = Annotated[Settings, Depends(deps.settings)]
FactoryDep = Annotated[sessionmaker[Session], Depends(deps.session_factory)]
ContextDep = Annotated[AppContext, Depends(deps.context)]


@router.get("/health")
async def get_health(settings: SettingsDep, factory: FactoryDep) -> dict[str, Any]:
    return await health.run_all(settings, factory)


@router.get("/local-token")
async def get_local_token(request: Request) -> dict[str, str]:
    """Same-origin UI fetches the token for mutating calls.

    Cross-site pages cannot read this response (no CORS headers are sent), and the
    Host check blocks DNS rebinding.
    """
    return {"token": request.app.state.local_token}


class SmokeRequest(BaseModel):
    question: str = "Reply with the word ready."


@router.post("/agent/smoke")
async def agent_smoke(body: SmokeRequest, ctx: ContextDep, settings: SettingsDep) -> dict[str, Any]:
    """One structured, tool-less call, made like every other model call: through the
    runner, so the usage caps apply."""
    check = ctx.ledger.preflight(None, reserve=settings.per_call_reserve_usd)
    result = await ctx.runner.run(
        AgentCall(
            role=AgentRole.SMOKE,
            system_prompt=SMOKE_SYSTEM_PROMPT,
            user_payload=body.question[:500],
            schema=to_sdk_schema(SmokeAnswer),
            prompt_version=SMOKE_PROMPT_VERSION,
            max_budget_usd=settings.per_call_reserve_usd,
            max_turns=2,
        ),
        None,
    )
    if result.error == USAGE_CAP_ERROR:
        raise ApiError(429, "usage_cap", check.reason or "Usage cap reached.")
    if result.outcome is AgentOutcome.USAGE_LIMITED:
        raise ApiError(
            503,
            "plan_usage_limited",
            "Claude plan usage limit reached; try again after it resets.",
            retryable=True,
            details={"resets_at": result.usage.rate_limit_resets_at},
        )
    answer = SmokeAnswer.model_validate(result.output) if result.ok else None
    return {
        "outcome": result.outcome.value,
        "is_fixture": result.is_fixture,
        "answer": answer.model_dump() if answer else None,
        "tool_attempts": result.tool_attempts,
        "usage_warning": check.decision is CapDecision.WARN,
    }
