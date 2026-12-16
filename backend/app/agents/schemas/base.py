"""Helpers for machine-consumed agent contracts (spec section 7.3)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Base for every agent output: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def to_sdk_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for ``output_format``.

    The SDK validates with JSON Schema draft-07. Pydantic v2 emits ``$defs`` with
    ``$ref`` pointers; we inline them so the schema is self-contained and does not
    depend on how a validator resolves references, and strip Pydantic's ``title``
    noise. Agent contracts are never recursive; a cycle raises.
    """
    schema = model.model_json_schema()
    _strip_titles(schema)
    defs = schema.pop("$defs", {})
    inlined = _inline_refs(schema, defs, ())
    assert isinstance(inlined, dict)
    return inlined


def _inline_refs(node: Any, defs: dict[str, Any], seen: tuple[str, ...]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.removeprefix("#/$defs/")
            if name == ref or name not in defs:
                raise ValueError(f"unsupported $ref {ref}")
            if name in seen:
                raise ValueError(f"recursive schema: {name}")
            target = _inline_refs(defs[name], defs, (*seen, name))
            extra = {k: _inline_refs(v, defs, seen) for k, v in node.items() if k != "$ref"}
            return {**target, **extra}
        return {k: _inline_refs(v, defs, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(v, defs, seen) for v in node]
    return node


def _strip_titles(node: Any) -> None:
    if isinstance(node, dict):
        # Only drop the annotation; a *property* called "title" maps to a dict.
        if isinstance(node.get("title"), str):
            node.pop("title")
        for value in node.values():
            _strip_titles(value)
    elif isinstance(node, list):
        for value in node:
            _strip_titles(value)
