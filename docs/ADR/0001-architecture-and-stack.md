# ADR 0001: Local modular monolith

Date: 2026-12-10 · Status: accepted

## Decision
One local Python process (FastAPI) plus a React/Vite UI, SQLite in WAL mode, durable jobs in a SQLite table with leases, and a single `AgentGateway` for all model calls. No Redis, queues, vector DB, containers or microservices in the MVP.

## Why
The app has one user on one Mac. Local processes keep audio private, keep setup to `make setup`, and keep failure modes few. SQLite with leases gives crash recovery without another service.

## Consequences
- CPU-heavy audio work must run in a process pool so the event loop stays responsive (milestone 1a).
- One active writer per session; optimistic `row_version` on sessions.
- Versions pinned: `claude-agent-sdk==0.2.190` (bundles Claude Code 2.1.337), FastAPI 0.166.0, React 19, Vite 8, TypeScript 5.9 (TS 7 skipped until tooling settles).
