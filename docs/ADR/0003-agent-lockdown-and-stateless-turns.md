# ADR 0003: Tool-less agents and stateless interviewer turns

Date: 2026-12-10 · Status: accepted

## Decision
- Every logical agent is an isolated `query()` call with: a replacement system prompt, `setting_sources=[]`, `strict_mcp_config=True`, no MCP servers, built-in tools removed via `disallowed_tools`, `permission_mode="dontAsk"`, a `PreToolUse` hook that denies everything except `StructuredOutput`, an empty app-owned `cwd`, `max_turns`, `max_budget_usd`, and `output_format` JSON schema.
- `StructuredOutput` must stay allowed: the SDK returns `output_format` results through that internal tool, so `disallowed_tools=["*"]` is not used.
- Variant: `empty_tools` (`tools=[]`). The live spike on 2026-12-10 (owner's Mac, Claude plan sign-in, SDK 0.2.190) showed structured output works with `empty_tools` (about $0.011 estimated per small call). With `deny_list` (`tools` unset) the same call hit the $0.10 per-call cap before producing any output, because the full Claude Code tool definitions are sent with every request. In both variants a prompt asking for shell, file, web and MCP access produced no tool use. `deny_list` stays in code only so the spike can re-test it after SDK upgrades; the gateway never uses it.
- Interviewer turns are stateless: each turn is a fresh call built from persisted app history. SDK session IDs are not relied on.

## Why
The spec forbids agents from reading files, running commands, browsing or writing data. Defence in depth (tool removal, deny mode, deny hook) keeps that true even if one layer changes between SDK versions. Stateless turns make crash recovery and replay trivial and keep judges from ever sharing interviewer context.
