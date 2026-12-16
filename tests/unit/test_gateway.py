from __future__ import annotations

from typing import Any

import pytest
from claude_agent_sdk import ResultMessage

from app.agents.gateway import AgentCall, AgentOutcome, MockGateway
from app.agents.gateway.mock import example_from_schema
from app.agents.gateway.sdk_adapter import result_to_outcome
from app.agents.schemas.base import StrictModel, to_sdk_schema
from app.agents.schemas.smoke import SmokeAnswer
from app.settings import AgentRole


def _result(**kw: Any) -> ResultMessage:
    base: dict[str, Any] = dict(
        subtype="success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id="s",
        stop_reason=None,
        total_cost_usd=0.01,
        usage={},
        result=None,
        structured_output={"a": 1},
    )
    base.update(kw)
    return ResultMessage(**base)


@pytest.mark.parametrize(
    ("kw", "limited", "expected"),
    [
        ({}, False, AgentOutcome.SUCCESS),
        (
            {"subtype": "error_max_structured_output_retries", "structured_output": None},
            False,
            AgentOutcome.SCHEMA_FAILED,
        ),
        ({"subtype": "error_max_budget_usd"}, False, AgentOutcome.BUDGET_EXCEEDED),
        ({"subtype": "error_max_turns"}, False, AgentOutcome.MAX_TURNS),
        ({"subtype": "error_during_execution"}, True, AgentOutcome.USAGE_LIMITED),
        ({"is_error": True}, False, AgentOutcome.ERROR),
        ({"is_error": True}, True, AgentOutcome.USAGE_LIMITED),
        ({"stop_reason": "refusal"}, False, AgentOutcome.REFUSED),
        ({"structured_output": None}, False, AgentOutcome.SCHEMA_FAILED),
    ],
)
def test_result_mapping(kw: dict[str, Any], limited: bool, expected: AgentOutcome) -> None:
    assert result_to_outcome(_result(**kw), limited)[0] is expected


def test_schema_helper_keeps_property_named_title() -> None:
    from pydantic import BaseModel

    class Story(BaseModel):
        title: str

    schema = to_sdk_schema(Story)
    assert "title" in schema["properties"]
    assert "title" not in schema  # annotation removed
    assert "title" not in schema["properties"]["title"]


def test_example_from_schema_satisfies_contract() -> None:
    SmokeAnswer.model_validate(example_from_schema(to_sdk_schema(SmokeAnswer)))


async def test_mock_gateway_marks_fixtures() -> None:
    gw = MockGateway()
    res = await gw.run(AgentCall(AgentRole.SMOKE, "s", "p", to_sdk_schema(SmokeAnswer), "v"))
    assert res.ok and res.is_fixture and res.model == "mock"
    assert res.usage.estimated_cost_usd is None  # unknown, not zero
    assert gw.calls[0].prompt_version == "v"


async def test_sdk_adapter_consumes_stream(settings) -> None:  # type: ignore[no-untyped-def]
    from claude_agent_sdk import AssistantMessage, RateLimitEvent, SystemMessage, ToolUseBlock
    from claude_agent_sdk.types import RateLimitInfo

    from app.agents.gateway.sdk_adapter import SdkGateway

    seen_options = {}

    async def fake_query(*, prompt, options):  # type: ignore[no-untyped-def]
        seen_options["opts"] = options
        yield SystemMessage(subtype="init", data={"tools": ["StructuredOutput"]})
        yield AssistantMessage(
            content=[
                ToolUseBlock(id="1", name="Bash", input={"command": "ls"}),
                ToolUseBlock(id="2", name="StructuredOutput", input={"answer": "ready", "status": "ok"}),
            ],
            model="m",
        )
        yield RateLimitEvent(
            rate_limit_info=RateLimitInfo(status="allowed_warning", resets_at=123, utilization=0.85),
            uuid="u",
            session_id="s",
        )
        yield _result(
            structured_output={"answer": "ready", "status": "ok"},
            total_cost_usd=0.004,
            usage={"input_tokens": 50, "output_tokens": 9},
        )

    gw = SdkGateway(settings, query_fn=fake_query)
    res = await gw.run(AgentCall(AgentRole.SMOKE, "s", "p", to_sdk_schema(SmokeAnswer), "v"))
    assert res.ok and not res.is_fixture
    assert res.tool_attempts == ["Bash"]
    assert res.usage.estimated_cost_usd == 0.004 and res.usage.input_tokens == 50
    assert res.usage.rate_limit_status == "allowed_warning"
    assert gw.last_init == {"tools": ["StructuredOutput"]}
    assert seen_options["opts"].permission_mode == "dontAsk"


async def test_sdk_adapter_usage_limited_without_result(settings) -> None:  # type: ignore[no-untyped-def]
    from claude_agent_sdk import RateLimitEvent
    from claude_agent_sdk.types import RateLimitInfo

    from app.agents.gateway.sdk_adapter import SdkGateway

    async def fake_query(*, prompt, options):  # type: ignore[no-untyped-def]
        yield RateLimitEvent(
            rate_limit_info=RateLimitInfo(status="rejected", resets_at=999), uuid="u", session_id="s"
        )
        raise RuntimeError("usage limit")

    res = await SdkGateway(settings, query_fn=fake_query).run(
        AgentCall(AgentRole.SMOKE, "s", "p", to_sdk_schema(SmokeAnswer), "v")
    )
    assert res.outcome is AgentOutcome.USAGE_LIMITED
    assert res.usage.rate_limit_resets_at == 999


def test_sdk_session_purge_only_touches_app_sandbox(settings) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from app.services.sdk_sessions import list_app_sessions, purge_app_sessions

    sandbox = str(settings.agent_sandbox_dir)
    infos = [
        SimpleNamespace(session_id="app-1", cwd=sandbox),
        SimpleNamespace(session_id="user-1", cwd="/Users/someone/project"),
        SimpleNamespace(session_id="unknown", cwd=None),
    ]
    calls: list[tuple[str, str]] = []

    def fake_list(**kw):  # type: ignore[no-untyped-def]
        assert kw["directory"] == sandbox
        return infos

    def fake_delete(session_id, directory):  # type: ignore[no-untyped-def]
        calls.append((session_id, directory))

    assert [i.session_id for i in list_app_sessions(settings, fake_list)] == ["app-1"]
    assert purge_app_sessions(settings, fake_list, fake_delete) == 1
    assert calls == [("app-1", sandbox)]


def test_agent_schemas_are_self_contained_and_fixture_compatible() -> None:
    import json

    from app.agents.schemas.coach import CoachOutput
    from app.agents.schemas.interviewer import InterviewerOutput
    from app.agents.schemas.judge import JudgeOutput

    for model in (JudgeOutput, CoachOutput, InterviewerOutput):
        schema = to_sdk_schema(model)
        text = json.dumps(schema)
        assert "$ref" not in text and "$defs" not in text
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        model.model_validate(example_from_schema(schema))
    judge = to_sdk_schema(JudgeOutput)
    item = judge["properties"]["criteria"]["items"]
    assert item["additionalProperties"] is False
    assert item["properties"]["evidence"]["items"]["properties"]["kind"]["enum"] == ["transcript", "metric"]


def test_recursive_schema_is_rejected() -> None:
    import pytest

    class Node(StrictModel):
        children: list[Node] = []

    with pytest.raises(ValueError, match="recursive"):
        to_sdk_schema(Node)
