# Build status

## Milestone 0: Foundation — complete (merged in PR 1)

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22), mock gateway.

| Gate item | Status | Evidence |
| --- | --- | --- |
| Clean install from documented commands | Verified (Linux) | `make setup` from an empty `data/` and no `node_modules` |
| Mock mode usable with no Claude sign-in | Verified | `make dev`; `POST /api/v1/agent/smoke` returns a labeled fixture |
| Fresh database migration | Verified | `make migrate`; up/down migration tests |
| Tool escalation denied | Verified live | `make spike` 2026-12-10: escalation prompt produced no tool use in either variant |
| Structured SDK response validated live | Verified live | `make spike` 2026-12-10: works with `empty_tools`, fails with `deny_list` |
| No secrets in frontend bundle | Verified | CI grep over `frontend/dist` |
| Mock and real results separated | Verified | `AgentResult.is_fixture`, `evaluation_run.is_fixture` column |
| macOS setup | Verified by owner | `make setup`, `make signin`, `make doctor`, `make spike` ran on the owner's Mac |
| Interviewer-sized call latency | Measured | p50 wall time 4.1 s (target under 8 s for next question) |

### Commands run

```text
$ make lint        → ruff check: All checks passed; ruff format: 43 files already formatted
$ make typecheck   → mypy: Success, no issues found in 32 source files; tsc -b: no errors
$ make test        → backend: 39 passed; frontend: 3 passed
$ make build       → vite: built
$ make doctor      → database OK (schema 0001, WAL); ffmpeg OK; STT not set up (1a);
                     TTS warn (no macOS `say` in container); claude_sign_in n/a in mock mode
```

### What exists
- Backend: settings, SQLite schema v1 for every spec entity plus FTS5, Alembic, durable job queue with leases and idempotent enqueue, usage ledger with caps, local security guard (Host check, Origin check, per-install token), error envelope, health checks, smoke endpoint.
- Agent gateway: locked-down SDK adapter (two lockdown variants), deterministic mock, Pydantic strict schemas.
- UI: sidebar shell for every spec surface, light/dark theme, Today empty state, Settings with health, model access, usage caps and smoke test.
- Seed rubrics (draft 0.1.0): technical, leadership, behavioral, presentation.
- Scripts: `doctor`, `backup`, `sdk_spike`. CI on GitHub Actions.

### Spike results (2026-12-10, owner's Mac: Darwin arm64, Python 3.11.4, SDK 0.2.190, Claude Code 2.1.337)
| Check | Result |
| --- | --- |
| Sign-in | `loggedIn: true`, `authMethod: claude.ai` (Claude plan) |
| Lockdown `empty_tools` | Structured output OK; 1.9 s wall; $0.011 estimated |
| Lockdown `deny_list` | Hit the $0.10 per-call cap with no output (tool definitions sent every call); not used |
| Escalation prompt (shell, file, web, MCP) | No tool use in either variant |
| Interviewer-sized call, 3 runs | 6.5 s, 4.1 s, 3.9 s wall (p50 4.1 s); $0.027, $0.0065, $0.0066 estimated |
| Default model | Opus 5.5, with Haiku 5.5 for auxiliary work |
| Rate-limit status | `allowed` throughout |
| Cancellation | No leftover Claude Code processes after cancel |
| Isolated `CLAUDE_CONFIG_DIR` | Hides the sign-in; not used (ADR 0002) |

Follow-ups made from these results: lockdown fixed to `empty_tools` (ADR 0003); usage caps set to $2.00 per session and $10.00 per day estimated (ADR 0002); `/health` now counts app-owned SDK transcripts and `make purge-sdk-sessions` deletes only those.

## Milestone 1a: Core practice loop — merged in PR 2, owner checks on the Mac still open

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22, ffmpeg 6), mock gateway.

| Gate item | Status | Evidence |
| --- | --- | --- |
| Fixture audio reaches a report | Verified | `test_voice_answer_transcript_metrics_and_seekable_evidence`: uploaded WAV, real ffmpeg normalization, VAD and metrics, stand-in recognizer, mock judges, stored report |
| Quotes seek the right timestamp | Verified | Evidence carries word-level `start_ms`/`end_ms` from the recording; UI test clicks "Play from 0:06" and the player seeks to 6.4 s |
| Transcript edits leave metrics unchanged | Verified | `test_transcript_correction_is_a_new_revision_and_leaves_metrics_alone` |
| Invalid evidence rejected | Verified | `tests/unit/test_evidence.py`, `test_unverifiable_evidence_discards_the_score_and_withholds_overall` |
| 72 → 59 cap example | Verified | `tests/unit/test_scoring.py` and end to end through the judges in `test_spec_example_72_capped_to_59_with_verified_key` |
| Browser recordings accepted | Verified | Streamed WebM/Opus with no duration header (what Chrome's recorder produces) normalizes and reaches a report; the 20 minute limit is enforced on the decoded audio |
| Restart safety | Verified | `test_restart_recovers_interrupted_work`: interrupted jobs resume at startup; an answer is never left "processing" |
| Text answers: delivery not assessed, not zero | Verified | `test_text_answer_never_asks_for_delivery`, API and UI tests |
| Mock results labelled and separate | Verified | `evaluation_run.is_fixture`, report banner, zero usage reserved |
| Real speech recognition (faster-whisper) | **Not verified here** | The container cannot download the model. `test_real_stt_if_model_present` runs on a machine after `make models` |
| Browser microphone recording | **Not verified here** | Needs a real browser and microphone; upload and typed paths were driven in headless Chromium |
| Real judges, coach and interviewer on the Claude plan | **Not verified** | Needs the owner's go-ahead: `make live-test` (about 4 model calls) |

### Commands run

```text
$ make lint        → ruff check: All checks passed; ruff format: 83 files already formatted
$ make typecheck   → mypy: Success, no issues found in 59 source files; tsc -b: no errors
$ make test        → backend: 109 passed, 2 skipped (real STT needs the model; live test is opt-in)
                     frontend: 7 passed
$ make build       → vite: built (286 kB js, 90 kB gzip); no secrets in bundle
$ make doctor      → database OK (schema 0002, WAL); ffmpeg OK; speech_to_text: model small.en not
                     downloaded, run `make models`; TTS warn (no macOS `say`); sign-in n/a in mock mode
$ make dev + headless Chromium (mock mode)
                   → started a session, typed an answer, report rendered (60.0, coverage 100%, 7 of 7,
                     delivery "Not assessed"), "Show in transcript" highlighted the quoted segment,
                     follow-up question generated, audio upload without the speech model failed with
                     "The speech model is not downloaded yet. Run `make models`", no console errors,
                     server log contained request lines only (no answer text)
```

### What exists
- Audio: upload as a raw request body with a 100 MB / 20 minute limit, ffprobe validation, ffmpeg normalization to 16 kHz mono WAV, storage by opaque key, playback by id with range requests.
- Speech-to-text: faster-whisper (`small.en`, int8, CPU) with word timestamps, loaded only from local files; `make models` downloads it once.
- Delivery metrics v1.0.0: duration, speech-active time, pace (gross and articulation rate), pauses (count, longest, median, ratio), fillers (lower bound) and candidates, repetitions, pitch variation in semitones, loudness, with low-evidence flags. Unavailable values are null with a reason.
- Evaluation: domain judge and articulation judge run independently; the app verifies every quote and metric reference; deterministic scoring; coach; stored report with model and prompt versions (ADR 0004).
- Practice API: sessions, turns, text and audio attempts with idempotency keys, transcript corrections as new revisions, re-evaluation, follow-up questions from the interviewer, session end. Background jobs survive restarts and failures leave the answer retryable.
- Usage: every call goes through the runner, which reserves a per-role budget against the session and daily caps and reconciles with the SDK's estimate.
- UI: practice setup, recording workspace (record, upload, type), live status, report with playable evidence, transcript with corrections, delivery table, next question, follow-up and retry.
- Six draft seed questions with answer keys in `config/questions.json`.
- API types generated from OpenAPI (`make api-types`), checked in CI.

### Decisions made in this milestone
- Lighter model (`sonnet` alias) for the interviewer and articulation judge; plan default for the domain judge and coach.
- Per-call budgets: $0.40 domain judge and coach, $0.25 articulation judge, $0.10 others. Revisit after the first live run; an answer may reserve up to $1.05 before reconciling.
- A technical error caps a score only for a question whose answer key is marked `verified`.

### Remaining for the owner
- On the Mac: `git pull`, `make setup`, `make models`, `make test`, then try one spoken answer in mock mode.
- With go-ahead: `make live-test`, then one real session with `ARTICULAITE_GATEWAY_MODE=sdk`.
- Review `config/rubrics.json` and `config/questions.json`; set a question to `verified` once its key is right.

## Milestone 1b: Full MVP — built, Phase 1 not yet complete

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22, ffmpeg 6, headless Chromium), mock gateway.

**Phase 1 is not marked complete.** The spec says not to mark it complete until real provider integration has been exercised. Everything below marked "Not verified" needs the owner's Mac, and the real judges need the owner's go-ahead.

### Spec Phase 1 acceptance (section 15)

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Real fixture audio traverses normalization, STT, metrics and evidence report | **Partly verified** | `test_committed_speech_clip_runs_through_to_an_evidence_report`: a committed 12 s speech clip goes through real ffmpeg normalization, speech detection, measurements and the evidence report. Recognition in that test is a stand-in; the real recognizer (`test_real_stt_if_model_present`) was skipped because the model cannot be downloaded here |
| Fresh database startup and migration tested | Verified | `test_fresh_migration_creates_schema_and_fts`, `test_downgrade_to_base`, upgrade tests that keep existing rows (`test_0002_adds_practice_columns_and_keeps_rows`, `test_0003_backfills_turn_rubric`), CI "Fresh-database migration" step; the browser tests start from an empty data folder every run |
| Recorded answer can be played at the cited timestamp | Verified (Chromium) | Browser test "recorded answer with a simulated microphone": records through the browser recorder, clicks "Play from" on a piece of evidence, and the player's position moves to it |
| Transcript edit preserves acoustic evidence | Verified | `test_transcript_correction_is_a_new_revision_and_leaves_metrics_alone` |
| Invalid evidence rejected | Verified | `tests/unit/test_evidence.py`, `test_unverifiable_evidence_discards_the_score_and_withholds_overall` |
| Provider outage preserves recording | Verified (mock) | `test_model_outage_keeps_the_recording_and_does_not_duplicate_the_answer`: judges fail, the recording still plays, transcript and measurements are unchanged, evaluating again succeeds. `test_plan_limit_leaves_answer_retryable` for the plan usage limit |
| Retry does not duplicate attempt | Verified | Repeated upload with the same idempotency key returns the same answer (`test_voice_answer_transcript_metrics_and_seekable_evidence`, `test_guards_busy_attempt_token_and_idempotent_text`); idempotent job enqueue (`test_enqueue_is_idempotent`); evaluating again after an outage reuses the same answer |
| Cap works | Verified (mock) | `test_usage_cap_blocks_calls`, `test_usage_cap_blocks_calls_before_they_start`; the guards are editable and validated (`test_settings_are_editable_validated_and_survive_a_restart`) |
| Deleted recording inaccessible | Verified | `test_deleted_recording_is_gone_but_feedback_stays`, `test_deleting_a_session_removes_everything_derived_from_it`, and in the browser: the recording's address returns 404 after deletion |
| Browser e2e proves session flow | Verified in Chromium; WebKit in CI only | 8 Playwright tests (below), run here in Chromium. WebKit is not installed in this container, so it runs in the CI `e2e` job on a Linux WebKit build, which is not Safari; its result is on the pull request's checks |
| Real SDK test remains separately opt-in | Verified | `make live-test` only; default tests and browser tests never call a model |
| Real provider integration exercised | **Not verified** | No sign-in exists here, and live checks need the owner's go-ahead |

### Still not verified anywhere

| Item | What it needs |
| --- | --- |
| Real speech recognition (faster-whisper) | On the Mac: `make models`, then `make test` (runs `test_real_stt_if_model_present`) and one spoken answer |
| Real microphone in a real browser | On the Mac: one spoken answer in `make dev`. Here the microphone was simulated in headless Chromium |
| Real judges, coach and interviewer on the Claude plan | Owner's go-ahead for `make live-test` (about 4 model calls), then one real session |
| The new modes with real models | Leadership, behavioral and impromptu prompts and rubrics have only run against sample responses |
| Cost of a full mock interview | Up to 8 answers are judged when the interview is finished. The default $2 session guard may stop it part-way; unjudged answers stay ready to evaluate again. Unknown until a real run |
| Safari | The WebKit project runs in CI on Linux, which is not Safari on a Mac. That build has no audio recorder, so in CI WebKit exercises the "this browser cannot record" path and never records. Recording and question playback voices should be tried once in Safari |
| macOS | Nothing in 1b has run on macOS yet |

### Commands run

```text
$ make lint        → ruff check: All checks passed; ruff format: 92 files already formatted
$ make typecheck   → mypy: Success, no issues found in 65 source files; tsc -b: no errors
$ make test        → backend: 134 passed, 2 skipped (real STT needs the model; live test is opt-in)
                     frontend: 16 passed
$ make build       → vite: built (320 kB js, 99 kB gzip); no secrets in bundle
$ make api-types   → no change to frontend/src/types/generated.ts
$ make e2e ARGS=--project=chromium
                   → 8 passed (18 s): typed answer with retake comparison, export and deletion;
                     recorded answer with a simulated microphone; blocked microphone and upload;
                     a browser with no recorder; mock interview with feedback held to the end;
                     pause, reload and resume; settings; keyboard only, dark theme and a
                     phone-width screen
CI e2e job, first run on PR 3 (Chromium and Linux WebKit)
                   → Chromium 7 of 7 passed. WebKit: 5 passed, 1 skipped (no simulated microphone),
                     1 failed: the blocked-microphone test expected "Microphone access was blocked",
                     but that WebKit build has no recorder and the app correctly said "This browser
                     cannot record audio. Upload a file or type your answer instead." The test now
                     expects the message that matches the browser, and a new test covers the
                     no-recorder path in every browser.
$ make doctor      → database OK (schema 0003, WAL); ffmpeg OK; speech_to_text: model small.en not
                     downloaded, run `make models`; TTS warn (no macOS `say`, browser speech is used);
                     sign-in n/a in mock mode
$ python -m app on a database from milestone 0
                   → exits with one line: "The database is at schema 0001 and this version of the app
                     needs 0003. Run `make migrate`. Your sessions and recordings are kept."
```

The browser tests found one bug that the other tests could not: on a phone-width screen a wide comparison table pushed the whole page sideways. Fixed; wide tables now scroll inside their own box.

### What exists
- Modes: technical deep dive, impromptu articulation (30, 60 or 90 second answers), leadership scenario, behavioral interview and a full mock interview (behavioral, technical, leadership, technical, with follow-ups). 22 draft seed questions; a new draft impromptu rubric.
- Session controls: pause, resume, skip, finish. Practice time excludes paused stretches. A session survives a reload and a restart, and Today links back to sessions in progress.
- Feedback timing: after each answer, or held until the end (always held for mock interviews). While held, nothing is judged and no score, report or measurement is shown.
- Retakes with a comparison table that only compares like with like and says why when it cannot.
- Live updates over server-sent events, with polling as a fallback. Events carry no content.
- History with filters and search, a session report, export to Markdown or JSON.
- Deleting a recording, a session or everything, each with an explicit confirmation. Optional automatic deletion of recordings after a number of days.
- Question playback with the browser's voices; the microphone waits until playback ends. Keyboard shortcut R starts and stops recording.
- Settings page: what leaves the machine, usage guards, speech model, playback, retention, delete everything.
- Startup and `make doctor` say in one line when the database needs `make migrate`.
- Browser tests (`make e2e`) and a CI job for Chromium and WebKit.

### Decisions made in this milestone (ADR 0005, for the owner to review)
- Question playback uses the browser's speech voices, not a server voice.
- A question can be answered again after its session is finished.
- Changes between attempts are shown only for the same rubric version, the same way of answering (spoken or typed) and the same kind of feedback (real or sample).
- Feedback at the end means nothing is judged until the session is finished, so an abandoned interview uses no plan usage.
- Deleting sessions keeps the usage log, so deleting cannot reset the daily usage guard.

### Remaining for the owner
- On the Mac, in the repo folder: `git pull`, `make setup`, `make models`, `make test`, then `make dev` and try one spoken answer in each mode you care about.
- Optional: `make e2e-setup` once, then `make e2e` to run the browser tests on the Mac in Chromium and WebKit.
- With go-ahead: `make live-test`, then one real session with `ARTICULAITE_GATEWAY_MODE=sdk`.
- Review `config/rubrics.json` and `config/questions.json`; set a question to `verified` once its key is right.

## Milestone 2a: Coaching depth — built, not yet verified with real models

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22, ffmpeg 6, headless Chromium), mock gateway. The owner asked for milestones 2a, 2b and 3 to be built back to back and tested together, so nothing here has been tried on the Mac or with real models yet.

### Gate: "JD plan with coverage; no invented resume facts"

| Item | Status | Evidence |
| --- | --- | --- |
| Run an interview plan for a pasted role with coverage tracking | Verified (mock) | `test_job_description_becomes_a_plan_with_coverage_and_readiness`; browser test "interview lab: job description to plan, panel interview, coverage and readiness gaps" |
| Every requirement is quoted from the job description | Verified | `test_keyword_mapping_quotes_the_job_description_word_for_word`; model proposals are dropped unless the topic exists and the quote is word for word (`test_model_suggestions_are_kept_only_when_the_app_can_check_them`, `test_model_mapping_is_checked_and_falls_back_to_keywords`) |
| No scores leak from a running interview through coverage | Verified | Same integration test: mid-interview every competency has `score: null`, and no judge has been called |
| No invented resume facts | Verified (mock) for what code can check | Facts start as drafts, new wording must be confirmed again, drafts and rejected facts never reach a model, sharing is off by default (`test_profile_holds_only_what_the_user_typed_and_confirmed`, `test_coach_sees_confirmed_facts_only_with_consent_and_cannot_invent_figures`); invented figures in coaching are replaced (`test_figures_the_user_never_gave_are_replaced_and_real_ones_are_kept`) |
| A pasted job description stays on the machine unless the user chooses to send it | Verified (mock) | `test_interviewer_writes_the_question_when_the_bank_has_none` (keyword plan: no line of the text is in the interviewer's request) and `test_a_job_description_line_reaches_the_interviewer_only_with_the_text_sent_by_choice` (plan read by Claude: the one quoted line is sent, nothing else of the text) |
| Report readiness gaps | Verified (mock) | `test_coverage_statuses_scores_and_readiness_gaps`, `test_sample_results_are_flagged_and_never_mixed_into_a_real_score` |
| Presentation report based on actual spoken content | Verified (mock) | `test_presentation_rehearsal_is_judged_on_what_was_said`: every quote in the report is from the transcript, slide text is passed as untrusted data, timing without a recording is missing evidence |
| 40 seed questions in the spec's distribution | Verified | `test_seed_bank_meets_the_phase_2_distribution_and_labels_every_unsourced_key`: 49 questions, all labelled conceptual and draft |
| Whether a real coach or interviewer stays inside these rules | **Not verified** | Needs real model calls. The figure guard and the quote checks hold whatever the model writes; prose inventions without figures can only be discouraged by the prompt |

### Commands run

```text
$ make lint        → ruff check: All checks passed; ruff format: 103 files already formatted
$ make typecheck   → mypy: Success, no issues found in 74 source files; tsc -b: no errors
$ make test        → backend: 155 passed, 2 skipped (real STT needs the model; live test is opt-in)
                     frontend: 23 passed
$ make build       → vite: built (348 kB js, 106 kB gzip); no secrets in bundle
$ make api-types   → frontend/src/types/generated.ts regenerated and committed; no further change
$ make e2e ARGS=--project=chromium
                   → 12 passed (23 s): the 8 earlier tests plus choosing the interviewer and the
                     technical lab; presentation rehearsal; profile, facts and stories; interview lab
                     from job description to readiness gaps, including a phone-width check
```

Found by CI on the pull request: two of the four new browser tests passed in Chromium and then failed in WebKit (`expect(...).not.toBeChecked()` on the profile's sharing switch, and two saved rehearsals where one was expected). Both browsers and every retry share one backend and database, and those tests assumed a first-time user. Reproduced locally by running the file twice against one database (`npx playwright test e2e/coaching.spec.ts --project=chromium --repeat-each=2` → 2 failed), fixed by clearing practice data before each of those tests through the same purge endpoint the Settings page uses, and checked the same way (8 passed; whole suite twice: 24 passed). The app was not at fault.

Found in review after the pull request was opened, before it was merged: when the question bank has no question for a requirement, the interviewer model writes one, and that request included the job description line the requirement was quoted from even when "Also ask Claude to read the job description" was not ticked. The page says the text stays on the computer unless the box is ticked, so the request now carries the line only for a plan whose text the user sent to Claude; otherwise the question is written from the catalog topic. The target role the user typed is still sent with such a question, and Settings now lists it together with everything else that can be sent. Mock mode sends nothing, so no job description text left any machine through this path in the runs recorded here. The checks above were run again after the fix.

Found while building, before it could reach real data: the first version of migration 0004 used Alembic's batch mode to add a constraint, which rebuilds the table. With foreign keys on, dropping the old `session` table deleted every turn and answer. `test_0004_keeps_every_session_turn_and_answer` now migrates a database with real rows in both directions.

### What exists
- Nine modes: the five from 1b plus technical teach-back, system design defense, executive briefing and presentation rehearsal.
- 49 draft seed questions tagged against a topic catalog of 10 domains and 45 topics; 27 are new, each with key points, acceptable alternatives, common errors and follow-up notes for the interviewer.
- 13 interviewer personas; choose who asks in each mode; panel interviews switch interviewer by area.
- Presentation studio: your title, purpose, audience, time, outline and slide text; a presentation judge; up to 20 minutes per recording.
- Profile and stories: profile fields, career facts with draft, confirmed and rejected states, a story bank in situation, task, action, result form with linked facts, topic tags and a list of what is still open.
- Interview lab: paste a job description, get competencies with the quoted requirement, a question plan, coverage as you practise and readiness gaps when you finish.
- Technical lab and Executive gym: every seed question by topic, one click to practise it.
- "Delete all practice data" also removes plans, facts, stories and the profile.

### Decisions made in this milestone (ADR 0006, for the owner to review)
- Job descriptions are mapped by a built-in keyword list by default; asking Claude is optional, SDK mode only, and its answer is checked against the text.
- No part of a pasted job description is sent to Claude unless you ticked the box for that plan; a question the interviewer has to write is then based on the topic and your target role only.
- A readiness gap is anything without a real score of 70 or more.
- Sharing confirmed facts with the coach is off until you turn it on, and applies to behavioral, leadership, briefing and presentation answers only.
- Figures the coach writes that you never gave are replaced with `[your figure]`.
- The plan page does not show the questions in advance.

### Still not verified anywhere (in addition to the 1b list)
| Item | What it needs |
| --- | --- |
| Presentation judge, session planner and generated opening questions with real models | Owner's go-ahead for live calls; `make live-test` does not cover these three yet |
| A long spoken rehearsal (10 to 20 minutes) | The Mac, with the real speech model: transcription time and memory for a long recording are unknown |
| Keyword mapping on real job descriptions | Try two or three real postings; missed requirements are fixed by adding keywords to `config/taxonomy.json` |
| Cost of an interview from a plan | Up to 8 questions with follow-ups are judged at the end; the $2 session guard may stop it part-way |
| The 27 new questions and the briefing rubric | Owner review of `config/questions.json` and `config/rubrics.json` |

## Milestone 2b: Knowledge and progress — built, not yet verified with real models

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22, ffmpeg 6, headless Chromium), mock gateway. Like 2a, nothing here has been tried on the Mac or with real models yet. This branch is stacked on 2a.

### Gate: "Polished known error is capped; unverifiable stays unverified; injected document text cannot call tools"

| Item | Status | Evidence |
| --- | --- | --- |
| A polished answer with a known technical error is capped | Verified (scripted judge) | `test_gate_a_polished_answer_with_a_known_error_is_capped`: every criterion scored 9 (raw 90), one false claim checked against a reference source, final score 59 and "needs remediation". The same error resting on the user's own notes, on a quote the judge made up, or on no source at all does not cap |
| Unknown is told apart from contradicted | Verified (scripted judge) | `test_gate_a_claim_nothing_settles_stays_unverified`, `test_a_verdict_needs_a_basis_the_application_can_find`, `test_unverified_stays_unverified_and_unspoken_claims_are_dropped`: a verdict with no passage the app can find is recorded as unverified, with the reason |
| Feedback links the source excerpt | Verified (mock) | `test_the_judge_reads_only_approved_excerpts_and_the_report_links_them`; browser test "knowledge base: import, review, approve, search, feedback that links its source, delete" follows the link to the highlighted part |
| Imported injection text cannot invoke tools | Verified by construction (mock) | `test_injected_document_text_stays_data_and_the_call_has_no_tools`: the planted text reaches the judge only inside one JSON field, the system prompt is unchanged, and the options for that call have no tools, no MCP servers and no settings. The live lockdown check from milestone 0 showed a real model attempts no tool. A real model reading a planted source is **not verified** (see below) |
| Nothing is searchable or sent before approval | Verified | `test_a_source_is_searchable_only_after_it_is_approved`; withdrawing approval and deleting both clean the index |
| Files are bounded and unsafe ones refused | Verified | `test_docx_with_entities_or_an_archive_bomb_is_refused`, `test_pdf_text_by_page_and_scanned_or_broken_files`, `test_type_comes_from_the_content_not_the_name`, `test_files_are_parsed_by_content_with_provenance_and_limits` |
| The dashboard compares comparable answers only | Verified (mock) | `test_only_comparable_answers_share_a_line`, `test_role_level_keeps_lines_apart_and_a_changed_judge_is_marked_not_hidden`, `test_trend_uses_comparable_answers_and_respects_the_period`; browser test "progress: real and sample results stay apart, and a trend needs three comparable answers" |
| Empty until there are real results; sample data only when asked | Verified | `test_with_no_practice_the_dashboard_is_empty_not_invented`, `test_sample_results_are_shown_only_when_asked_and_never_mixed` |
| Cold start is the baseline, not made-up analytics | Verified | `test_with_nothing_real_the_plan_is_the_baseline_and_nothing_is_invented`, `test_the_first_plan_is_the_baseline_and_then_the_default_mix`; browser test "today: the baseline comes first, then a plan that gives its reasons" |
| The plan is rule-based and says why | Verified | `test_the_weakest_topic_is_chosen_and_the_reason_states_the_evidence`, `test_a_goal_raises_a_topic_and_new_topics_are_capped`, `test_spaced_review_brings_back_an_old_question_and_today_is_not_repeated`, `test_real_results_drive_the_plan_and_the_priorities` |
| Deleting a source takes its feedback out of progress until rescored | Verified (mock) | `test_held_feedback_and_feedback_on_a_deleted_source_stay_out_of_progress`, `test_feedback_can_be_kept_when_its_source_is_deleted`; the browser test scores the answer again |
| Delivery is read against a personal baseline, not a norm | Verified for the arithmetic | `test_no_usual_until_three_earlier_answers_have_the_measure`, `test_your_usual_appears_after_three_earlier_spoken_answers`, `test_held_sessions_typed_answers_and_doubtful_measurements_are_left_out`; browser test "measurements: your usual values appear after three earlier spoken answers". How a real articulation judge uses it is **not verified** |
| A real domain judge follows the claim-check contract | **Not verified** | Needs real model calls. `tests/live/test_live_grounding.py` is written for it and has never been run |

### Commands run

```text
$ make lint        → ruff check: All checks passed; ruff format: 125 files already formatted
$ make typecheck   → mypy: Success, no issues found in 88 source files; tsc -b: no errors
$ make test        → backend: 210 passed, 3 skipped (real STT needs the model; the two live tests are opt-in)
                     frontend: 42 passed
$ make build       → vite: built (399 kB js, 118 kB gzip)
$ make api-types   → frontend/src/types/generated.ts regenerated and committed; no further change
$ make e2e ARGS=--project=chromium
                   → 17 passed (34 s): the 12 earlier tests plus two for the knowledge base, one each for
                     progress, Today and "your usual" delivery values
$ make migrate && make doctor
                   → database OK (schema 0005, WAL); ffmpeg OK; speech model not downloaded here;
                     sign-in n/a in mock mode
```

Found by the browser tests while building:
- The chart was not redrawn when the window got narrower, so on a phone-width screen it pushed the page sideways. Fixed, and the test now waits for the redraw and checks the width.
- A floating box that showed a point's value covered the neighbouring points. It is now a line of text above the plot.
- With "your usual" in a column of its own the measurements table no longer fitted a phone-width screen. The usual value now sits under the measured value, and the test checks the table fits.
- The existing retake test counted attempts at one question and failed once another test had left spoken answers to the same question behind, because attempts are compared across sessions and every test shares one database. The practice tests now start from empty data, like the others. The app was not at fault.

Found while writing down what leaves the computer for this milestone: the 2a gap described above (a job description line sent with a generated question without the user's tick). It was fixed on the 2a branch and merged into this one; the commands above were run again afterwards. Settings now lists every kind of data that can be sent, including the two this milestone adds: excerpts of approved sources with their titles, and your usual delivery values.

Found by the unit tests while building:
- Moving answers back in time with SQLite's `datetime()` rounds to whole seconds and tied two answers given moments apart, which made a trend test flaky. The test now shifts times in Python.
- The first judge-change rule compared every model and prompt version stored on a run, the coach's included, so a new coach model would have been labelled a change of judge. The rule now reads the judging roles only (`test_the_judge_signature_covers_the_judges_and_ignores_the_coach`).

### What exists
- Knowledge base: add a text, Markdown, PDF or Word file or paste text; read the extracted text part by part; approve it or withdraw approval; edit title, kind, author, date and link; search approved sources; rebuild the search index; delete with a choice about the feedback that cited it. Only extracted text is kept.
- Source-grounded judging: for technical answers the application picks up to 6 excerpts of approved sources and gives them to the domain judge. The report has a "Claims checked" section (supported, contradicted, not verified, each with what it rests on and a link to the passage) and lists the excerpts that were sent.
- A critical error lowers a score only when it rests on a reviewed answer key or on a quote the app found in a source marked as reference material.
- Progress: totals, a baseline comparison, one trend chart per set of comparable answers (with keyboard reading and a table), criterion averages with counts, recurring gaps, topics by area, filters for period and kind of question, sample data behind a switch, and goals reached.
- Baseline check: three fixed questions with feedback at the end.
- Today: the daily plan with reasons, evidence and confidence for each item; skip, start, continue; build it again for the minutes you have; weakest topics; the last 7 days.
- Goals on a topic or an area, with a priority, and where each one stands.
- Delivery measurements show your usual value under each measure once three earlier spoken answers exist.
- "Delete all practice data" also removes sources, goals and daily plans.

### Decisions made in this milestone (ADR 0007, for the owner to review)
- Only the text read from a file is kept; the file is not.
- Approving a source is the consent to search it and to send short excerpts of it to the judge of technical answers.
- The application chooses the excerpts by word search. No model searches anything.
- Your own notes can support or question a claim but never lower a score. Reference material can.
- Deleting a source takes the feedback that cited it out of your progress until you score the answer again, unless you choose to keep it.
- A trend needs three answers that share question type, role level, rubric version and way of answering. A change of judge inside a trend is marked, not hidden.
- A goal is reached when the latest scored answer on each of its topics is 70 or more.
- The daily plan is rules, not a model: 5, 15, 10, 10 and 5 minutes out of 45, at most two new topics a day.
- "Your usual" is the median of your own earlier spoken answers, and the articulation judge is given it.

### Not built in this milestone
- OCR for scanned PDFs, PowerPoint text and import from a web address (all optional or later in the spec).
- Reference sources behind the seed answer keys: all 49 keys are still conceptual drafts. The spec's calibration fixtures are milestone 3.
- A model-written learning plan, and source packs chosen per session.
- Charts of delivery measurements over time.

### Still not verified anywhere (in addition to the 1b and 2a lists)
| Item | What it needs |
| --- | --- |
| The domain judge's claim checks, and a planted instruction inside a source, with a real model | Owner's go-ahead for live calls. `make live-test` now runs two tests and makes about 7 model calls in total |
| The articulation judge reading delivery against "your usual" | The same go-ahead; `make live-test` does not cover it. Look at one real spoken report after three earlier answers |
| Real PDF and Word files | Import two or three of your own documents on the Mac: layout-heavy PDFs can come out in an odd reading order |
| Whether word search finds the right passage for real questions | Approve one real reference document and check the "excerpts sent" list on a technical answer |
| Safari and WebKit | CI runs the browser tests in Linux WebKit on the pull request; Safari on the Mac is still untried |
| The planner's weights | A week of real use; they are a first version |

### Remaining for the owner
- On the Mac, in the repo folder, after pulling: `make setup` (it updates the database to schema 0005; your data is kept).
- Review `docs/ADR/0007-knowledge-grounded-judging-progress-and-the-daily-plan.md`, especially what is allowed to lower a score.

## Milestone 3: Studio and reliability — built, not yet verified with real models

Last verified 2026-12-10 in a clean Linux container (Python 3.11 via uv, Node 22, ffmpeg 6, headless Chromium), mock gateway. Decisions are in [ADR 0008](ADR/0008-rubric-studio-disputes-calibration-and-maintenance.md). The owner ran `make dev` from `main` (2a and 2b) on the Mac on 2026-12-10 and reported it working; milestone 3 itself has not been tried on the Mac yet.

### Spec Phase 3 acceptance (section 15)

| Item | Status | Evidence |
| --- | --- | --- |
| Invalid weights cannot publish | Verified | `test_invalid_weights_cannot_publish`, `test_a_draft_is_validated_and_bounded_when_saved`; browser test "a rubric draft is checked as you edit it and publishing asks first" (weights off by 5: problem listed, no publish button) |
| Historical score and version unchanged | Verified (mock) | `test_publishing_changes_new_scores_and_leaves_stored_results_exactly_as_they_were`, `test_a_published_version_is_frozen_and_a_draft_never_scores`, `test_a_disputed_score_is_scored_again_and_the_original_is_kept`; browser test "a disputed score is scored again and the questioned result is kept" |
| Calibration shows repeatability and discrepancy | Verified for the measures (scripted judges) | `test_repeatability_is_the_spread_of_a_score_across_repeats`, `test_results_show_how_far_the_judges_are_from_themselves_and_from_the_expected_scores`, `test_a_lenient_or_careless_judge_misses_the_targets`; browser test "a calibration run in mock mode is labelled sample data". **No run with real judges yet**, and the 22 expected ranges are unreviewed drafts |
| Backup restored into a fresh local data folder | Verified (Linux) | `test_a_backup_is_restored_into_a_fresh_data_folder_and_the_app_runs_on_it`, `test_restore_checks_the_backup_and_never_writes_over_existing_data`, `test_a_backup_from_an_older_schema_is_brought_up_to_date_on_restore`, `test_the_backup_and_restore_commands_work_from_the_terminal`. Not tried on macOS |
| Security regression suite passes | Verified | `make security-test`: 46 passed (31 in `tests/security/`, 15 existing tests marked `security`) |
| Deletion cleans app-owned artifacts | Verified (Linux) | `test_deleting_cleans_up_what_the_app_left_outside_its_database`, `test_cleanup_waits_for_work_in_progress_and_reports_unknown_as_unknown`. Real SDK transcripts on the Mac **not verified** |
| User docs state real runtime and session-log limits | Done | README "Privacy and cost" (SDK transcripts in `~/.claude/projects/`, what each feature sends), "Known limitations" below |
| Accessibility | Verified (automated, Chromium) | browser test "every screen passes the automated accessibility checks" with axe (WCAG 2.1 A and AA) over 13 screens plus a report and a rubric version, light and dark themes: one issue found (catalog button names) and fixed; keyboard test and focus on screen change pass. No screen-reader session by a person |
| Packaging | Verified (Linux) | `make start` run for real here: installs, migrates, builds, serves the UI on one port with the security headers; every screen loaded in headless Chromium with zero CSP violations; second start says it is already running. `Start ArticulAIte.command` and `make start` **not tried on macOS** |

### Commands run

```text
$ make lint            → ruff check: All checks passed; ruff format: 153 files already formatted
$ make typecheck       → mypy: Success, no issues found in 102 source files; tsc -b: no errors
$ make test            → backend: 299 passed, 3 skipped (real STT needs the model; the two live tests are opt-in)
                         frontend: 51 passed
$ make security-test   → 46 passed, 256 deselected
$ make build           → vite: built (447 kB js, 130 kB gzip)
$ make api-types       → generated.ts regenerated and committed; no further change
$ make e2e ARGS=--project=chromium
                       → 23 passed, 1 failed: the keyboard test, broken by the new focus-on-screen-change
                         code under React's development double effects. Fixed; that test and the focus test
                         then passed (2 passed). The earlier milestone 3 browser tests passed in their own run.
$ make migrate && make doctor (fresh data folder)
                       → schema 0006, WAL; ffmpeg OK; speech model not downloaded here (no huggingface.co)
```

### What exists
- Rubric studio: versions per rubric, read-only published versions, editable copies with live weight checks, anchors, evidence kinds, rules and role-level weights, server-side publish checks, publish with an in-place confirmation, delete a draft.
- Scoring history for every answer, scoring again with the version in use or any stored version, disputes with their outcome, and an activity log.
- Calibration: 22 synthetic cases, runs of 1 to 5 repeats, targets, repeatability, discrepancy and per-case results; real runs ask first and name the number of calls.
- Settings: backups (make, delete, Terminal restore commands), usage by day and role, clean up leftover files, activity log, updated "What leaves this computer".
- `make start` and `Start ArticulAIte.command`; security headers and CSP; `make restore`; `make security-test`.
- Role levels: draft director wording for 4 questions; the level is chosen at setup and kept apart in comparisons.
- `make dev` says plainly when its ports are taken by an earlier copy (seen on the Mac on 2026-12-10).

### Decisions made in this milestone (ADR 0008, for the owner to review)
- Published versions and stored runs are never edited; every change adds a row.
- A dispute re-asks the judges with the user's note as data; evidence checks still apply. Three per answer.
- Restore is a Terminal command into a new folder only.
- Calibration cases are synthetic; real runs need a confirmation.
- The four director wordings are drafts written by the builder.

### Still not verified anywhere (in addition to the earlier lists)
- Calibration with real judges, and a person's review of its expected ranges.
- A dispute with a real judge (does the note change anything it should, and nothing it should not).
- `make start`, `Start ArticulAIte.command`, `make restore` and SDK transcript cleanup on macOS.
- Safari with the new screens (WebKit runs only in CI).

### Next
- Hands-free turns (owner's choice on 2026-12-10, after this pull request): the question is read aloud, the microphone opens by itself, the answer ends on a pause, the follow-up comes right away.

## Hands-free turns — built, not yet tried on the Mac

Built 2026-12-10 after the owner asked for a more natural conversation flow ([ADR 0009](ADR/0009-hands-free-turns.md)). Linux container, headless Chromium with a simulated microphone, mock gateway.

| Item | Status | Evidence |
| --- | --- | --- |
| The microphone opens by itself after the question | Verified (Chromium, simulated mic) | browser test "hands-free: listens by itself, ends the answer on a pause and asks the next question" |
| A pause ends the answer and it is saved without a button | Verified (simulated mic) | same test: the first answer is stored as a spoken answer and the next question appears |
| Hearing nothing saves nothing | Verified (silent simulated mic) | browser test "hands-free: hearing nothing saves nothing" |
| The setting is stored and validated | Verified | `test_settings_are_editable_validated_and_survive_a_restart` (pause 1.5 to 8 seconds) |
| Real voice, real room noise, Safari, the Mac | **Not verified** | needs the owner's Mac |

### Commands run

```text
$ make lint, make typecheck, make build   → pass
$ make test        → backend 299 passed, 3 skipped; frontend 51 passed
$ make e2e ARGS='--project=chromium --project=chromium-hands-free'
                   → 26 passed
```

## Natural question voice — built, not yet tried on the Mac

Built 2026-12-10 after the owner found the browser's read-aloud robotic and chose a local neural voice ([ADR 0010](ADR/0010-natural-question-voice.md)). Linux container; the real model was downloaded and run here, and the browser tests use a silent test voice.

| Item | Status | Evidence |
| --- | --- | --- |
| `make voices` downloads the model and checks its hashes | Verified (real download from GitHub, Linux) | `scripts/download_voice.py` into a scratch data folder: both files saved with the published sizes; `make doctor` then printed "Natural voice ready (made on this computer)." |
| Real synthesis of a question | Verified (Linux, CPU) | 1.7 s for a one-sentence question including model load; a repeat is served from the cache instantly |
| A tampered or cut-off download is never used | Verified | `test_download_keeps_a_file_only_when_its_checksum_matches` |
| Only app-chosen text can be spoken; cache names are hashes; text never logged | Verified | `tests/integration/test_voice_api.py` |
| Cleanup and delete everything empty the voice cache | Verified | `test_cleanup_and_delete_everything_remove_spoken_questions` |
| The browser plays the clip, and falls back to browser voices if it cannot | Verified (Chromium; jsdom for the fallback) | browser tests in `e2e/voice.spec.ts`, hands-free tests now run through the natural voice; `useSpeech.test.tsx` |
| The Mac (model load time, Safari autoplay after the first click, how it sounds) | **Not verified** | needs the owner's Mac |

### Commands run

```text
$ make lint, make typecheck, make build   → pass
$ make test        → backend 307 passed, 3 skipped; frontend 55 passed
$ make security-test → 47 passed
$ make e2e ARGS='--project=chromium --project=chromium-hands-free'
                   → 28 passed
```

## Visual redesign with shadcn/ui — built, not yet seen on the Mac

The whole UI now follows `docs/STYLE_GUIDE.md`: Tailwind CSS 4 with shadcn/ui components
(new-york style, zinc base, one indigo accent), the Geist fonts bundled with the app, a
grouped sidebar with icons, and an inset content panel. Every button, field, text box and
drop-down on every screen is the shadcn component; shared patterns (cards, messages,
tables, badges, stat tiles) use the same tokens. No behaviour, wording or route changed.

| Check | Status | Evidence |
| --- | --- | --- |
| Every screen still works | Verified (Chromium) | all browser tests below pass unchanged |
| Contrast and accessibility in both themes | Verified (Chromium) | the axe sweep over every screen, light and dark |
| Fonts and styles load under the page policy (no inline styles, no other sites) | Verified (Chromium, `ARTICULAITE_SERVE_UI=1`) | both Geist fonts loaded, no console errors, fonts never inlined as `data:` |
| Phone-width layout | Verified (Chromium, 390px) | the keyboard and narrow-screen test |
| Safari and the Mac | **Not verified** | WebKit runs in CI only |

### Commands run

```text
$ make lint, make typecheck, make build   → pass
$ make test        → backend 307 passed, 3 skipped; frontend 55 passed
$ make security-test → 47 passed
$ make e2e ARGS='--project=chromium --project=chromium-hands-free'
                   → 28 passed
```

## Articulation trainer — built, not yet tried with real judges or on the Mac

A generic loop for saying one thing better: one prompt (from a deck or your own), an
optional answer structure, 2 to 6 timed rounds (same time or less each round), one focus
per round suggested by pure code from the last round, and a check of whether the focus
was met. Design and research in ADR 0011. Stacked on the shadcn redesign (PR 9).

| Check | Status | Evidence |
| --- | --- | --- |
| Focus choice, checks, round windows, word counts are pure code | Verified | `tests/unit/test_drill.py` (24 tests) |
| Drill API: setup, rounds, focus, windows sent to the judges, history | Verified (mock gateway) | `tests/integration/test_drill_api.py` |
| A typed prompt is never spoken; foci and counts are never sent | Verified | `tests/security/test_sec_drills.py` |
| Full flow in a browser, typed and recorded rounds; axe on both screens | Verified (Chromium) | `e2e/trainer.spec.ts`, the accessibility sweep |
| Real judges on a drill, real speech, Safari, the Mac | **Not verified** | |

### Commands run

```text
$ make lint, make typecheck, make build   → pass
$ make test        → backend 345 passed, 3 skipped; frontend 57 passed
$ make security-test → 49 passed
$ make e2e ARGS='--project=chromium --project=chromium-hands-free'
                   → 31 passed
```

## Pause slider and quick feedback — built, not yet tried with real judges or on the Mac

- **Pause length.** Hands-free now waits 6 seconds of silence by default (was 3). A slider in
  Settings and next to **Hands-free** in the session bar sets 2 to 15 seconds in half
  seconds; the API accepts 1.5 to 15. A value saved earlier is kept, so anyone who picked
  3 seconds before keeps 3 until they move the slider.
- **Quick feedback.** As soon as the judges are verified and the answer is scored, code in
  `app/domain/quick.py` picks the score, up to two fixes (largest `weight × (10 − score)`,
  a required criterion with no evidence counts as a full gap) and one strength with a
  verified quote. No model writes it: every line is a judge's own "next time" or "missing"
  item. It is saved on the running evaluation run (`quick_json`, migration 0008), announced
  with an `evaluation.scored` event (ids only), shown at the top while the coach writes,
  and kept in the report (schema 4). The full report below it is unchanged. Nothing is
  shown while a session holds its feedback for the end, and sample results are labelled.

### Commands run
```text
$ make lint, make typecheck, make build   → pass
$ make test        → backend 348 passed, 3 skipped; frontend 57 passed
$ make security-test → 49 passed
$ npx playwright test --project=chromium --project=chromium-hands-free (all specs)
                   → 32 passed (WebKit is not installed in this container)
```

## Known limitations
- Phase 1 is built but not complete: real speech recognition, a real microphone, real judges and Safari are unverified (see milestone 1b above).
- Milestones 2a and 2b are built but have only run against sample model responses (see above).
- Milestone 3 (rubric studio, disputes, calibration, backups, packaging) has only run against sample model responses, and its calibration targets are unreviewed drafts.
- Hands-free pause detection uses a simple loudness threshold. A long pause for thought ends an answer early, and a noisy room can keep it from ending; the pause length is adjustable, and **I'm done** always works.
- The natural voice needs `make voices` (about 350 MB) and macOS 14 or later on Apple Silicon. Its first question after a start takes a few seconds longer while the model loads. It reads text; it does not react to the speaker.
- The articulation trainer's thresholds and weak-word list are drafts; a six-round drill costs about six judged answers.
- The Claude Agent SDK writes a transcript of each model call under `~/.claude/projects/`; the app can delete its own, but cannot stop them being written.
- Job description mapping is a literal keyword match unless you ask Claude; it can miss requirements worded differently from the catalog.
- Source search is word matching too. A source that words things differently from the question and the answer is not found, and the claim then stays "not verified".
- With no approved reference source and no reviewed answer key, no technical error can lower a score; it is shown for review only. All 49 seed answer keys are still drafts.
- Scanned PDFs are not read (no OCR), and PowerPoint files are not supported.
- The app checks figures in coaching text, not every sentence: a real coach could still phrase an invented claim without a number.
- "Your usual" delivery values need three earlier spoken answers and are a single reference value, not a chart over time. Loudness has none.
- Filler counts are a lower bound because speech recognition drops many fillers.
- Rubrics and answer keys are uncalibrated drafts; scores are rehearsal feedback only. Leadership, behavioral and impromptu questions have no technical answer keys, so nothing caps their scores.
- Follow-up questions have no answer key, so a technical error on a follow-up is always shown as provisional.
- A trend needs three comparable answers, and all seed questions are written for one role level, so early charts are sparse by design.
- When the judge model or its instructions change, a trend marks the change but cannot correct for it.
- The daily plan's weights are a first version and have not been tuned on real use.
- The layout works on a phone-width screen, but the app is built for a desktop browser; mobile is optional Phase 4.
- Usage figures are the SDK's estimates; under plan sign-in they are not charges.
