# ADR 0012: Choose the model: Claude Agent SDK or a model API

Date: 2026-12-16 · Status: accepted (asked for by the owner for the open-source release: "keep the Claude Agent SDK, but add an option to make it work with any API of choice")

## Context
ArticulAIte was built on the Claude Agent SDK with the user's Claude plan sign-in (ADR 0002). As an open-source project, people want to run it with a key they already have, with another provider, or fully locally with an open model.

## Decision
`ARTICULAITE_GATEWAY_MODE` picks one of three gateways. Every gateway honours the same contract (`AgentGateway.run(AgentCall) -> AgentResult`), and every call still goes through `AgentRunner`, so usage caps apply to all of them.

| Mode | What it calls | Credentials |
| --- | --- | --- |
| `mock` (default) | nothing; labelled sample results | none |
| `sdk` | the Claude Agent SDK, locked down as in ADR 0003 | the user's Claude plan sign-in (ADR 0002) |
| `api` | `ARTICULAITE_API_PROVIDER=anthropic` (the Claude API) or `openai_compatible` (OpenAI, OpenRouter, Groq, Together, vLLM, Ollama, LM Studio and any other server with an OpenAI-style chat completions endpoint) | an optional key the user puts in `backend/.env` or the environment |

The `api` gateway lives in `app/agents/gateway/api_adapter.py` and uses the provider's official Python client (`anthropic` or `openai`).

- **No tools, ever.** A request carries one system prompt, one user message (the payload) and the JSON schema of the answer. It never offers tools or functions, so there is nothing for a model to call. A test checks the request.
- **Structured output.** With `ARTICULAITE_API_STRUCTURED_OUTPUT=json_schema` (default) the schema is sent as the provider's structured-output format (Anthropic `output_config.format`, OpenAI `response_format`). Keywords that some providers refuse (numeric and length limits, patterns) are removed from the copy that is sent. `json_object` asks for JSON only and puts the schema in the instructions, for servers that reject schemas. Either way the reply is parsed and validated against the **full** schema before it leaves the gateway; a reply that does not match is `schema_failed`, never stored.
- **The key.** `ARTICULAITE_API_KEY` is a `SecretStr`. Without it, the provider's client looks for its usual variable (`ANTHROPIC_API_KEY`, or an `ant auth login` profile, for Anthropic; `OPENAI_API_KEY` for OpenAI). A local server with a base URL needs none. The key is never stored in the database, logged, returned by an endpoint, sent to the browser or put in an error message; provider errors are reduced to their type and HTTP status. The Settings page and `/health` show the provider, the host (never the full URL, which can hold a password) and the model.
- **The SDK path is unchanged.** `ANTHROPIC_API_KEY` is still blanked for the SDK process so a stray key cannot switch a plan sign-in to API billing.
- **Cost.** Providers report tokens, not dollars. With `ARTICULAITE_API_INPUT_USD_PER_MTOK` and `..._OUTPUT_USD_PER_MTOK` set, the app computes a cost estimate; without them the cost is unknown (`None`, never `0`) and each call keeps its whole reservation, as ADR 0002 already does for an unknown estimate.
- **Network.** `app/` still has no code that fetches an address. The one exception is the provider client inside `api_adapter.py`, which talks only to the configured endpoint; the security suite enforces that.

## Consequences
- What leaves the computer is the same text as before; it goes to the provider the user configured, and the Settings page names that host.
- Different models judge differently. Every evaluation run already records the model that answered, and Progress labels a judge change inside a line (ADR 0007), so switching providers never silently mixes results.
- Smaller local models may fail the schema more often; those calls fail visibly and nothing is scored.
- Not verified: real calls to any provider. The contract is covered by tests with stand-in clients.
