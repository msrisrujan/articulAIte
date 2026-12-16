"""Deterministic mock gateway for development, demos and CI.

It never calls a model. Results carry ``is_fixture=True`` so nothing downstream can
mistake them for a real assessment (spec section 14: the mock must not write real
competency results).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.agents.gateway.base import AgentCall, AgentOutcome, AgentResult, UsageReport
from app.settings import AgentRole

Fixture = Callable[[AgentCall], dict[str, Any]]


def example_from_schema(schema: dict[str, Any], root: dict[str, Any] | None = None) -> Any:
    """Build the smallest deterministic instance that satisfies a simple JSON schema.

    Supports the subset our contracts use: object/array/string/integer/number/boolean/
    null, enum, const, $ref into $defs/definitions, anyOf/oneOf (first branch),
    minItems and minimum/maximum.
    """
    root = root or schema
    if "$ref" in schema:
        ref = schema["$ref"]
        for prefix in ("#/$defs/", "#/definitions/"):
            if ref.startswith(prefix):
                defs = root.get(prefix.split("/")[1], {})
                return example_from_schema(defs[ref[len(prefix) :]], root)
        raise ValueError(f"unsupported $ref {ref}")
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return example_from_schema(schema[key][0], root)
    if "default" in schema:
        return schema["default"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object":
        props = schema.get("properties", {})
        required = schema.get("required", list(props))
        return {k: example_from_schema(props[k], root) for k in required if k in props}
    if kind == "array":
        n = schema.get("minItems", 0)
        return [example_from_schema(schema.get("items", {}), root) for _ in range(n)]
    if kind == "string":
        return "fixture" if schema.get("minLength", 0) <= 7 else "x" * schema["minLength"]
    if kind == "integer":
        return int(schema.get("minimum", 0))
    if kind == "number":
        return float(schema.get("minimum", 0))
    if kind == "boolean":
        return False
    if kind == "null":
        return None
    return None


class MockGateway:
    name = "mock"

    def __init__(self, fixtures: dict[AgentRole, Fixture] | None = None) -> None:
        self._fixtures = fixtures or {}
        self.calls: list[AgentCall] = []

    async def run(self, call: AgentCall) -> AgentResult:
        self.calls.append(call)
        fixture = self._fixtures.get(call.role)
        output = fixture(call) if fixture else example_from_schema(call.schema)
        return AgentResult(
            outcome=AgentOutcome.SUCCESS,
            role=call.role,
            prompt_version=call.prompt_version,
            model="mock",
            output=output,
            usage=UsageReport(),  # unknown, not zero
            is_fixture=True,
        )
