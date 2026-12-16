"""Gateway for a model API the user chose: Anthropic, or any OpenAI-compatible endpoint
(ADR 0012).

Each call is the same isolated, tool-less, structured request as on the SDK path: one
system prompt, one user message holding the payload, and a JSON schema for the answer.
No tools are ever offered, so the model has nothing to call. The answer is parsed as
JSON and checked against the call's full schema here, so nothing unchecked leaves the
gateway.

The key (if any) is read from settings at call time and passed straight to the
provider's own client. It is never logged, stored or put in an error message, and error
messages carry only the error type and HTTP status, never a response body.
"""

from __future__ import annotations

import asyncio
import copy
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import jsonschema

from app.agents.gateway.base import AgentCall, AgentOutcome, AgentResult, UsageReport
from app.settings import ApiProvider, Settings

# Schema keywords some providers refuse in structured-output mode. They are removed from
# the copy sent to the provider only; the answer is still checked against the full schema.
_UNSUPPORTED_KEYWORDS = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minItems",
        "maxItems",
        "uniqueItems",
        "default",
        "title",
        "examples",
    }
)

JSON_ONLY_INSTRUCTION = (
    "\n\nReply with one JSON object and nothing else: no prose and no code fences. "
    "It must match this JSON schema:\n"
)


@dataclass
class Completion:
    """What a provider returned, reduced to what the gateway needs."""

    text: str | None
    refused: bool = False
    truncated: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None


class ProviderError(Exception):
    """A provider failure, already mapped to an outcome. The message is safe to store."""

    def __init__(self, outcome: AgentOutcome, message: str) -> None:
        super().__init__(message)
        self.outcome = outcome


CompleteFn = Callable[[AgentCall, str, dict[str, Any], bool], Awaitable[Completion]]


def provider_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``schema`` without keywords providers often reject, with every object
    closed (``additionalProperties: false``) as structured-output modes expect."""

    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            out = {k: clean(v) for k, v in node.items() if k not in _UNSUPPORTED_KEYWORDS}
            if out.get("type") == "object" and "properties" in out:
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    result = clean(copy.deepcopy(schema))
    assert isinstance(result, dict)
    return result


def parse_json_answer(text: str | None) -> Any:
    """The JSON value in a reply. Tolerates a code fence around it, nothing else."""
    if not text:
        raise ValueError("empty reply")
    body = text.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1] if "\n" in body else ""
        body = body.rsplit("```", 1)[0]
    return json.loads(body)


def estimate_cost(settings: Settings, input_tokens: int | None, output_tokens: int | None) -> float | None:
    """Cost from the user's own per-million-token prices; unknown (None) without them."""
    pin, pout = settings.api_input_usd_per_mtok, settings.api_output_usd_per_mtok
    if pin is None or pout is None or input_tokens is None or output_tokens is None:
        return None
    return round((input_tokens * pin + output_tokens * pout) / 1_000_000, 6)


def _status(exc: Exception) -> str:
    code = getattr(exc, "status_code", None)
    return f"{type(exc).__name__} (HTTP {code})" if code else type(exc).__name__


def _key(settings: Settings) -> str | None:
    return settings.api_key.get_secret_value() if settings.api_key else None


async def complete_anthropic(
    settings: Settings, call: AgentCall, model: str, schema: dict[str, Any], json_schema: bool
) -> Completion:
    import anthropic

    base = settings.api_base_url.strip() or None
    client = anthropic.AsyncAnthropic(api_key=_key(settings), base_url=base, max_retries=2)
    system = call.system_prompt
    extra: dict[str, Any] = {}
    if json_schema:
        extra["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    else:
        system += JSON_ONLY_INSTRUCTION + json.dumps(schema)
    try:
        response = await client.messages.create(
            model=model,
            max_tokens=settings.api_max_output,
            system=system,
            messages=[{"role": "user", "content": call.user_payload}],
            **extra,
        )
    except anthropic.RateLimitError as exc:
        raise ProviderError(AgentOutcome.USAGE_LIMITED, _status(exc)) from None
    except anthropic.AuthenticationError as exc:
        raise ProviderError(AgentOutcome.ERROR, f"{_status(exc)}: check the API key") from None
    except anthropic.APITimeoutError as exc:
        raise ProviderError(AgentOutcome.TIMEOUT, _status(exc)) from None
    except anthropic.AnthropicError as exc:
        raise ProviderError(AgentOutcome.ERROR, _status(exc)) from None
    finally:
        await client.close()
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text") or None
    usage = response.usage
    return Completion(
        text=text,
        refused=response.stop_reason == "refusal",
        truncated=response.stop_reason == "max_tokens",
        input_tokens=getattr(usage, "input_tokens", None),
        output_tokens=getattr(usage, "output_tokens", None),
        model=response.model,
    )


async def complete_openai_compatible(
    settings: Settings, call: AgentCall, model: str, schema: dict[str, Any], json_schema: bool
) -> Completion:
    import openai

    key = _key(settings)
    base = settings.api_endpoint()
    # A local server needs no key, but the client insists on one.
    if key is None and settings.api_base_url.strip():
        key = "not-needed"
    client = openai.AsyncOpenAI(api_key=key, base_url=base, max_retries=2)
    system = call.system_prompt
    if json_schema:
        response_format: dict[str, Any] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema, "strict": False},
        }
    else:
        response_format = {"type": "json_object"}
        system += JSON_ONLY_INSTRUCTION + json.dumps(schema)
    try:
        response = await client.chat.completions.create(  # type: ignore[call-overload]
            model=model,
            max_tokens=settings.api_max_output,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": call.user_payload},
            ],
            response_format=response_format,
        )
    except openai.RateLimitError as exc:
        raise ProviderError(AgentOutcome.USAGE_LIMITED, _status(exc)) from None
    except openai.AuthenticationError as exc:
        raise ProviderError(AgentOutcome.ERROR, f"{_status(exc)}: check the API key") from None
    except openai.APITimeoutError as exc:
        raise ProviderError(AgentOutcome.TIMEOUT, _status(exc)) from None
    except openai.OpenAIError as exc:
        raise ProviderError(AgentOutcome.ERROR, _status(exc)) from None
    finally:
        await client.close()
    if not response.choices:
        return Completion(text=None, model=response.model)
    choice = response.choices[0]
    usage = response.usage
    return Completion(
        text=choice.message.content,
        refused=bool(getattr(choice.message, "refusal", None)) or choice.finish_reason == "content_filter",
        truncated=choice.finish_reason == "length",
        input_tokens=usage.prompt_tokens if usage else None,
        output_tokens=usage.completion_tokens if usage else None,
        model=response.model,
    )


class ApiGateway:
    name = "api"

    def __init__(self, settings: Settings, complete: CompleteFn | None = None) -> None:
        self._settings = settings
        self._complete = complete  # injectable for contract tests

    async def _call(
        self, call: AgentCall, model: str, schema: dict[str, Any], json_schema: bool
    ) -> Completion:
        if self._complete is not None:
            return await self._complete(call, model, schema, json_schema)
        if self._settings.api_provider is ApiProvider.ANTHROPIC:
            return await complete_anthropic(self._settings, call, model, schema, json_schema)
        return await complete_openai_compatible(self._settings, call, model, schema, json_schema)

    async def run(self, call: AgentCall) -> AgentResult:
        settings = self._settings
        model = settings.model_for(call.role)
        started = time.monotonic()

        def result(outcome: AgentOutcome, **kw: Any) -> AgentResult:
            return AgentResult(
                outcome=outcome,
                role=call.role,
                prompt_version=call.prompt_version,
                model=kw.pop("model", model),
                duration_ms=int((time.monotonic() - started) * 1000),
                **kw,
            )

        if not model:
            return result(AgentOutcome.ERROR, error="no model set: put ARTICULAITE_API_MODEL in backend/.env")
        json_schema = settings.api_structured_output == "json_schema"
        try:
            async with asyncio.timeout(settings.call_timeout_s):
                done = await self._call(call, model, provider_schema(call.schema), json_schema)
        except TimeoutError:
            return result(AgentOutcome.TIMEOUT, error="timeout")
        except ProviderError as exc:
            return result(exc.outcome, error=str(exc))
        usage = UsageReport(
            estimated_cost_usd=estimate_cost(settings, done.input_tokens, done.output_tokens),
            input_tokens=done.input_tokens,
            output_tokens=done.output_tokens,
        )
        served = done.model or model
        if done.refused:
            return result(AgentOutcome.REFUSED, error="refusal", usage=usage, model=served)
        try:
            output = parse_json_answer(done.text)
            jsonschema.validate(output, call.schema)
        except (ValueError, jsonschema.ValidationError, jsonschema.SchemaError):
            reason = (
                "reply cut off at the output limit" if done.truncated else "reply did not match the schema"
            )
            return result(AgentOutcome.SCHEMA_FAILED, error=reason, usage=usage, model=served)
        if not isinstance(output, dict):
            return result(
                AgentOutcome.SCHEMA_FAILED, error="reply was not an object", usage=usage, model=served
            )
        return result(AgentOutcome.SUCCESS, output=output, usage=usage, model=served)
