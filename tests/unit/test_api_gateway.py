"""The `api` gateway (ADR 0012): any model API, same contract as the SDK path."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.agents.gateway import build_gateway
from app.agents.gateway.api_adapter import (
    ApiGateway,
    Completion,
    ProviderError,
    estimate_cost,
    parse_json_answer,
    provider_schema,
)
from app.agents.gateway.base import AgentCall, AgentOutcome
from app.agents.schemas.smoke import SmokeAnswer
from app.settings import AgentRole, ApiProvider, GatewayMode, Settings

SCHEMA = SmokeAnswer.model_json_schema()
GOOD = {"answer": "fine", "status": "ok"}


def api_settings(tmp_path, **kw) -> Settings:  # type: ignore[no-untyped-def]
    base = {"gateway_mode": GatewayMode.API, "api_model": "model-a", "data_dir": tmp_path}
    return Settings(**{**base, **kw})


def call(schema=SCHEMA) -> AgentCall:  # type: ignore[no-untyped-def]
    return AgentCall(AgentRole.COACH, "be brief", '{"x": 1}', schema, "v1")


def fixed(completion: Completion | Exception, seen: list | None = None):  # type: ignore[no-untyped-def]
    async def complete(c, model, schema, json_schema):  # type: ignore[no-untyped-def]
        if seen is not None:
            seen.append((model, schema, json_schema))
        if isinstance(completion, Exception):
            raise completion
        return completion

    return complete


def test_api_mode_builds_the_api_gateway_and_picks_models_per_role(tmp_path):
    s = api_settings(tmp_path, api_model_overrides={"interviewer": "small"})
    assert isinstance(build_gateway(s), ApiGateway)
    assert s.model_for(AgentRole.INTERVIEWER) == "small" and s.model_for(AgentRole.COACH) == "model-a"
    # The SDK's own aliases never leak into API mode, and API models never into SDK mode.
    assert "sonnet" not in {s.model_for(r) for r in AgentRole}
    sdk = s.model_copy(update={"gateway_mode": GatewayMode.SDK})
    assert sdk.model_for(AgentRole.INTERVIEWER) == "sonnet"
    assert s.api_endpoint() == "https://api.openai.com/v1"
    anth = api_settings(tmp_path, api_provider=ApiProvider.ANTHROPIC)
    assert anth.api_endpoint() == "https://api.anthropic.com"
    local = api_settings(tmp_path, api_base_url="http://127.0.0.1:11434/v1/")
    assert local.api_endpoint() == "http://127.0.0.1:11434/v1" and local.api_host() == "127.0.0.1:11434"


async def test_a_valid_answer_is_returned_with_usage_and_cost(tmp_path):
    s = api_settings(tmp_path, api_input_usd_per_mtok=2.0, api_output_usd_per_mtok=10.0)
    seen: list = []
    done = Completion(text=json.dumps(GOOD), input_tokens=1000, output_tokens=200, model="model-a-2026")
    result = await ApiGateway(s, fixed(done, seen)).run(call())
    assert result.ok and result.output == GOOD and result.is_fixture is False
    assert result.model == "model-a-2026"
    assert result.usage.input_tokens == 1000 and result.usage.estimated_cost_usd == pytest.approx(0.004)
    assert seen[0][0] == "model-a" and seen[0][2] is True


async def test_without_prices_the_cost_is_unknown_not_zero(tmp_path):
    result = await ApiGateway(
        api_settings(tmp_path), fixed(Completion(json.dumps(GOOD), input_tokens=10, output_tokens=10))
    ).run(call())
    assert result.ok and result.usage.estimated_cost_usd is None
    assert estimate_cost(api_settings(tmp_path), None, 5) is None


@pytest.mark.parametrize(
    ("completion", "outcome"),
    [
        (Completion(text='{"status": "ok"}'), AgentOutcome.SCHEMA_FAILED),  # missing a field
        (Completion(text="Sure! Here it is."), AgentOutcome.SCHEMA_FAILED),
        (Completion(text=None), AgentOutcome.SCHEMA_FAILED),
        (Completion(text='{"status": "ok", "no', truncated=True), AgentOutcome.SCHEMA_FAILED),
        (Completion(text=None, refused=True), AgentOutcome.REFUSED),
        (ProviderError(AgentOutcome.USAGE_LIMITED, "RateLimitError (HTTP 429)"), AgentOutcome.USAGE_LIMITED),
        (ProviderError(AgentOutcome.ERROR, "AuthenticationError (HTTP 401)"), AgentOutcome.ERROR),
    ],
)
async def test_nothing_unchecked_leaves_the_gateway(tmp_path, completion, outcome):
    result = await ApiGateway(api_settings(tmp_path), fixed(completion)).run(call())
    assert result.outcome is outcome and result.output is None and not result.ok


async def test_without_a_model_nothing_is_called(tmp_path):
    seen: list = []
    result = await ApiGateway(api_settings(tmp_path, api_model=""), fixed(Completion("{}"), seen)).run(call())
    assert result.outcome is AgentOutcome.ERROR and "ARTICULAITE_API_MODEL" in (result.error or "")
    assert seen == []


def test_replies_in_a_code_fence_still_parse_and_the_schema_sent_is_simplified():
    assert parse_json_answer('```json\n{"a": 1}\n```') == {"a": 1}
    sent = provider_schema(
        {"type": "object", "title": "T", "properties": {"n": {"type": "integer", "minimum": 0}}}
    )
    assert sent == {"type": "object", "properties": {"n": {"type": "integer"}}, "additionalProperties": False}


class _FakeAnthropic:
    sent: dict = {}

    def __init__(self, **kw):  # type: ignore[no-untyped-def]
        _FakeAnthropic.sent = {"client": kw}
        self.messages = self

    async def create(self, **kw):  # type: ignore[no-untyped-def]
        _FakeAnthropic.sent["request"] = kw
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps(GOOD))],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=12, output_tokens=7),
            model="claude-x",
        )

    async def close(self) -> None:
        pass


async def test_the_anthropic_request_asks_for_the_schema_and_offers_no_tools(tmp_path, monkeypatch):
    import anthropic

    monkeypatch.setattr(anthropic, "AsyncAnthropic", _FakeAnthropic)
    s = api_settings(tmp_path, api_provider=ApiProvider.ANTHROPIC, api_key=SecretStr("k"))
    result = await ApiGateway(s).run(call())
    assert result.ok and result.output == GOOD and result.usage.output_tokens == 7
    request = _FakeAnthropic.sent["request"]
    assert not {"tools", "tool_choice", "mcp_servers"} & set(request)
    assert request["system"] == "be brief"
    assert request["messages"] == [{"role": "user", "content": '{"x": 1}'}]
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert _FakeAnthropic.sent["client"]["api_key"] == "k"

    # json_object mode: no schema parameter; the schema goes into the instructions instead.
    plain = s.model_copy(update={"api_structured_output": "json_object"})
    assert (await ApiGateway(plain).run(call())).ok
    request = _FakeAnthropic.sent["request"]
    assert "output_config" not in request and '"status"' in request["system"]
