# ADR 0002: Run on the user's Claude plan sign-in

Date: 2026-12-10 · Status: accepted (confirmed by the owner); amended by ADR 0012, which adds an optional model-API path beside this one

## Decision
The app uses the owner's own Claude plan (Max) through the sign-in of the unmodified Claude Code binary that the Agent SDK bundles. There is no API-key path. The app never asks for, stores, reads or forwards Claude credentials; sign-in happens in a terminal with `make signin` (`claude auth login`).

## Basis
- Anthropic's [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) page: plan usage limits assume ordinary individual use of Claude Code and the Agent SDK; third-party developers may not offer claude.ai login to their users or intermediate plan credentials; an end user may sign in to the unmodified binary with their own plan.
- Help article [Use the Claude Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) (updated 2026-10-30): the SDK signed in with a plan draws from subscription limits.
- This is a single-user app on the owner's own machine. It must not be hosted for, or shared with, other people while it runs on the owner's plan.

## Consequences
- `ANTHROPIC_API_KEY` is blanked in the SDK environment so a stray key cannot silently switch billing.
- Spec dollar budgets become **usage caps**: per-session and per-day limits on the SDK's `total_cost_usd` estimate. A reservation is taken before each call and reconciled after; an unreported estimate keeps the reservation (unknown is not zero).
- The SDK emits `RateLimitEvent`s; a `rejected` status maps to `AgentOutcome.USAGE_LIMITED` so the app can save the turn and resume after `resets_at`.
- `/health` runs `claude auth status` (fixed argv) and keeps only non-secret fields.

## Transcript isolation (decided 2026-12-10 by the spike)
Setting `CLAUDE_CONFIG_DIR` to an app folder hides the existing Claude sign-in (`auth status` reported `loggedIn: false`), so the app keeps the default config dir. Instead:
- every call runs with `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` and `cwd` = the app's empty sandbox folder;
- `/health` counts transcripts whose `cwd` is that sandbox (`list_sessions`), and `make purge-sdk-sessions` deletes only those (`delete_session`). The user's other Claude Code history is never touched.

## Usage caps (set 2026-12-10 from the spike)
Default model was Opus 5.5 (with Haiku 5.5 for auxiliary work). Estimated usage: $0.011–0.013 for a small structured call; $0.007–0.027 for an interviewer-sized call (the higher figure is the first call, before prompt caching). With about four calls per answered turn, defaults are $2.00 per session and $10.00 per day, estimated. These are re-measured once real judges run in milestone 1a.
