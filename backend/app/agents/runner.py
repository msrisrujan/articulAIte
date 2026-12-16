"""Runs agent calls with usage caps applied (spec 6.3, ADR 0002).

Every call reserves its budget before it starts and is reconciled with the SDK's
cost estimate afterwards. An unknown cost keeps the reservation. This is the only
place application code invokes the gateway.
"""

from __future__ import annotations

from dataclasses import replace

from app.agents.gateway import AgentCall, AgentGateway, AgentOutcome, AgentResult
from app.settings import Settings
from app.usage.ledger import CapDecision, UsageLedger

USAGE_CAP_ERROR = "usage_cap"


class AgentRunner:
    def __init__(self, gateway: AgentGateway, ledger: UsageLedger, settings: Settings) -> None:
        self._gateway = gateway
        self._ledger = ledger
        self._settings = settings

    async def run(self, call: AgentCall, session_id: str | None) -> AgentResult:
        budget = call.max_budget_usd or self._settings.budget_for(call.role)
        check = self._ledger.preflight(session_id, reserve=budget)
        if check.decision is CapDecision.DENY:
            return AgentResult(
                outcome=AgentOutcome.BUDGET_EXCEEDED,
                role=call.role,
                prompt_version=call.prompt_version,
                model=None,
                error=USAGE_CAP_ERROR,
            )
        event_id = self._ledger.reserve(session_id=session_id, role=call.role.value, amount=budget)
        try:
            # The same amount is the SDK's hard per-call budget.
            result = await self._gateway.run(replace(call, max_budget_usd=budget))
        except BaseException:
            self._ledger.reconcile(
                event_id,
                model=None,
                reported_cost=None,
                input_tokens=None,
                output_tokens=None,
                outcome="error",
            )
            raise
        self._ledger.reconcile(
            event_id,
            model=result.model,
            reported_cost=result.usage.estimated_cost_usd,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            outcome=result.outcome.value,
            release=result.is_fixture,
        )
        return result
