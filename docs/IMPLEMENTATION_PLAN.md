# Implementation plan

Source of truth for scope: [PRODUCT_SPEC.md](PRODUCT_SPEC.md). Full plan with analysis and risks: [build plan doc](https://claude.ai/artifact/ATej8FmumWkVtKbN8S8Gbs). Weeks are estimates for one developer working with Claude Code. Each gate must pass before the next milestone starts.

| Milestone | Weeks | Delivers | Gate |
| --- | --- | --- | --- |
| 0 Foundation | 1–2 | SDK spike, repo, CI, schema v1, mock gateway, health, UI shell, draft rubrics | Clean install; mock mode with no sign-in; live structured call validated; tool escalation denied; no secret in the bundle |
| 1a Core loop | 3–6 | Recording and upload, ffmpeg normalization, faster-whisper STT, VAD and metric registry v1, technical deep dive mode, two judges, evidence verifier, scoring engine, coach and report, usage ledger in the loop | Fixture audio reaches a report; quotes seek the right timestamp; transcript edits leave metrics unchanged; invalid evidence rejected; 72→59 cap example passes |
| 1b Full MVP | 7–9 | Impromptu, leadership, behavioral and full mock interview modes; retake; history, export, delete; pause/resume/recovery; SSE; question playback; settings; Playwright e2e on Chrome and WebKit | All spec Phase 1 acceptance items |
| 2a Coaching depth | 10–12 | Personas and panel, JD mapping and interview blueprint, story bank, 40 seed questions with keys, executive briefing and presentation modes | JD plan with coverage; no invented resume facts |
| 2b Knowledge and progress | 13–15 | Document ingestion with approval and FTS5, source-grounded judging, dashboard, baseline, daily plan | Polished known error is capped; unverifiable stays unverified; injected document text cannot call tools |
| 3 Studio and reliability | 16–18 | Rubric studio, dispute and rescore, calibration corpus, backup/restore, retention, accessibility, packaging | Spec Phase 3 acceptance list |

## Decisions already made
- Auth: Claude plan sign-in only ([ADR 0002](ADR/0002-claude-plan-sign-in.md)).
- Agents: tool-less, stateless turns ([ADR 0003](ADR/0003-agent-lockdown-and-stateless-turns.md)).
- Stack: local modular monolith ([ADR 0001](ADR/0001-architecture-and-stack.md)).
- Evaluation: two independent judges, evidence verified in code ([ADR 0004](ADR/0004-evaluation-pipeline.md)).
- Modes, feedback timing, live events and data lifecycle ([ADR 0005](ADR/0005-modes-feedback-timing-and-data-lifecycle.md)).
- Personas, interview plans, presentation rehearsal and facts about the user ([ADR 0006](ADR/0006-personas-interview-plans-and-user-facts.md)).
- Knowledge base, source-grounded judging, progress, baseline and the daily plan ([ADR 0007](ADR/0007-knowledge-grounded-judging-progress-and-the-daily-plan.md)).
- Rubric studio, scoring history and disputes, calibration, backups, packaging and role levels ([ADR 0008](ADR/0008-rubric-studio-disputes-calibration-and-maintenance.md)).
- Hands-free turns ([ADR 0009](ADR/0009-hands-free-turns.md)).
- A natural question voice made on this computer ([ADR 0010](ADR/0010-natural-question-voice.md)).
- 2026-12-10: after trying the app on the Mac, the owner asked for a more natural conversation flow and chose hands-free turns (the question is read, the microphone opens by itself, the answer ends on a pause, the follow-up comes right away) as the next piece of work after milestone 3, in its own pull request. Real-time streaming voice chat was not chosen.
- 2026-12-10: the owner asked for milestones 2a, 2b and 3 to be built back to back and tested together, so their gates are recorded as built but unverified until the owner's Mac run.
- Owner accepted the plan's assumptions: Apple Silicon with 16 GB or more; strongest model for domain judge and coach, lighter model for interviewer and articulation judge; 1a starts with technical deep dive; owner reviews answer keys; macOS `say` or browser speech for questions; mobile stays in optional Phase 4; daily usage cap set after the spike.
