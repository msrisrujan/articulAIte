# ArticulAIte
## Product requirements, architecture and implementation specification
Version 1.1 | December 16, 2026 | Single-user personal application | Implementation target: Claude Code

> Changes since 1.0 for the open-source release: model access can also use a model API of your choice (ADR 0012), you can add your own topics and questions (ADR 0013), and the seed questions are a generic starter set.

## 1. Purpose and scope
Build a voice-first professional development application inspired by the useful speech coaching and roleplay concepts of Yoodli, without copying its UI, branding or proprietary implementation. The app is a personal executive coach, technical mentor, presentation evaluator and adaptive interview simulator. Its differentiator is the separation of genuine acoustic evidence, linguistic clarity, domain competence and professional judgment, with versioned rubrics and longitudinal learning.

Primary user: a professional, often in a technical or leadership role, who wants to answer interview, technical, leadership and presentation prompts better out loud. Prioritize implementation depth, concise executive framing, evidence-backed stories and switching between technical and business audiences. The topics that matter differ by person, so users add their own topics and questions. All user-profile details and achievements must remain editable and explicitly confirmed; do not populate unsupported career facts.

Success: user can speak naturally to a realistic interviewer, review a recording and transcript, understand exactly why a response is weak, rehearse a better response, and observe comparable progress over time. Score communication separately from knowledge; polished inaccurate answers must never be deemed technically strong.

Non-goals for MVP: multi-tenant SaaS, hiring/employee selection decisions, emotion detection, accent normalization, live meeting bots, continuous microphone monitoring, video/body-language inference, slide editing, autonomous web research, custom model training, full-duplex speech, distributed deployment. No proprietary Yoodli APIs or dependency on a Yoodli subscription. This is coaching, not a validated psychometric instrument or hiring prediction.

## 2. Normative terminology and priorities
MUST is required for the specified phase; SHOULD is preferred unless recorded in an ADR. P0 = MVP, P1 = next release, P2 = optional expansion. Scores and latency targets are proposed design goals, not empirically validated thresholds. Do not represent this as an independently validated coaching methodology.

## 3. Product surfaces and navigation
Build a responsive, keyboard-accessible web app with sidebar, clear typography, dark/light themes, quiet charts, and visible recording/processing state. Prefer usable UI to ornamental effects. Desktop-first for Mac; no assumption that a remote phone can use a localhost microphone service.

| Route | Surface | Required behavior | Phase |
|---|---|---|---|
| / | Today | Daily plan, resume session, real progress, weak skill priorities, empty states | 2 |
| /practice/new | Session setup | Mode, role, topic, persona, difficulty, duration, feedback style, optional source pack/JD | 1 |
| /practice/:id | Voice workspace | Current question, speak/stop, recording indicator/timer, upload, transcript edit, submit, replay, next, end | 1 |
| /reports/:id | Evidence report | Overall/axis scores, coverage, evidence links, original vs improved, omissions, exercises, retake | 1 |
| /history | Practice history | Search/filter by mode/topic/date; resume, compare, export, delete | 1 |
| /interviews | Interview lab | Role/JD ingestion, interview plan, panel, readiness report, evidence-based story retrieval | 2 |
| /technical | Technical lab | Domain/topic catalog, learning path, implementation drills, scenario depth and teach-back | 2 |
| /leadership | Executive gym | Strategy, conflict, delegation, budget/ROI, change, crisis and board scenarios | 2 |
| /presentations | Presentation studio | Timed rehearsal, audience, purpose, outline, optional slide text, playback and critique | 2 |
| /knowledge | Knowledge base | Import and inspect sources, approve extracted text, index, review provenance, delete | 2 |
| /rubrics | Rubric studio | Inspect, clone, edit, validate, publish versions, run calibration | 3 |
| /progress | Skill dashboard | Comparable trend lines, competency matrix, coverage, recurring errors, next plan | 2 |
| /profile | Career profile and story bank | Editable roles, goals, skills, verified achievements, STAR stories, source consent | 2 |
| /settings | Settings | Health, models, voice, audio storage, spend limits, export/deletion, data-flow disclosure | 1 |

### Main workspace interaction
Show one question at a time, persona name, timer and user-controlled recording. AI speech playback ends before the mic opens; use explicit push-to-talk for MVP. Display provisional progress, then original transcript and editable draft. Let user re-record, accept as-is or submit corrected text. Acoustic metrics always refer to original audio and ASR revision; corrections must not silently change measured pace or filler counts. Feedback appears immediately in coaching mode or only at end in mock interview mode. Provide pause, skip, retry, end and resume. No model hints during scored interview mode. Preserve completed turns across refresh/crash.

## 4. Training modes and scenarios
| Mode | Default time | Primary purpose |
|---|---:|---|
| Impromptu articulation | 5 min | Clear thought under time pressure; 30/60/90-second answer variations |
| Technical teach-back | 10 min | Explain concept, example, limitations and operational use |
| Technical deep dive | 15–25 min | Implementation, failure modes, diagnostic evidence and decisions |
| System design defense | 25–40 min | Requirements, scale estimates, design, trade-offs, failure/recovery, security |
| Leadership scenario | 10–20 min | Decision ownership, influence, strategy, people and business impact |
| Behavioral interview | 15 min | STAR evidence, ownership, measurable outcomes, reflection |
| Executive briefing | 5–10 min | BLUF, options, decision, risk, ask, next steps |
| Presentation rehearsal | 10–30 min | Narrative, timing, audience, evidence, visual narrative from supplied text |
| Full mock interview | 30–60 min | Role-specific coverage, pressure, consistent follow-ups, delayed feedback |
| Retake / deliberate practice | 5–10 min | Same question, one corrective goal, compare evidence |

Session modes share one state machine. Difficulty 1–5: explain → apply → implement → diagnose/trade-off → defend and translate to executive audience. Never confuse conversational polish with advancement: progress based on assessed, comparable evidence. Follow-ups target untested requirements or unresolved claims; max two consecutive follow-ups on the same micro-skill unless user requests drill-down. For a full interview, honor a blueprint of required topic coverage, time and difficulty. Users can choose feedback cadence, persona, difficulty, target role and time. Session time is a soft coaching limit; user may extend.

### Personas (configurable, non-impersonating)
Recruiter, hiring manager, CTO, CIO, principal engineer, data engineering director, AI platform architect, CPO, CFO, skeptical peer, board member, coach, panel moderator. Each has goals, knowledge domain, stance, follow-up policy and a distinct rubric mapping. No real-person imitation or claims to represent employers. Panel is sequential persona switching, not concurrent speaking; each persona sees a controlled shared interview context.

### Seed domain taxonomy
- Data engineering: batch/streaming, CDC, incremental pipelines, schema evolution, contracts, idempotency, reconciliation, data quality, error classification, lineage, replay/backfill, observability and incident handling.
- System design: requirements, throughput/storage sizing, APIs, load balancing, caching, consistency, queues, database choices, tenancy, disaster recovery and observability.
- Cloud: AWS (VPC, IAM, compute, RDS, serverless, Bedrock/AgentCore), Azure, GCP; security, reliability, cost and operational trade-offs.
- AI engineering: RAG, embeddings/retrieval, grounding, evals, agent tools, MCP, orchestration, memory, permissions, context management, latency, model selection, failure and governance.
- Software/platform engineering: SDLC, APIs, design patterns, CI/CD, testing, incident response, SLOs, platform product thinking.
- Leadership: strategy, operating models, hiring/coaching, delegation, accountability, budget/P&L, change, portfolio prioritization, stakeholder conflict, crisis, ethics, AI-native transformation.
- Product leadership: discovery, jobs-to-be-done, product strategy, experimentation, outcomes, prioritization and customer adoption.

Ship a small, generic starter set of original practice questions (at least two for every question mode) and let users add their own topics and questions. Each has question ID, version, topic tags, role level, difficulty, question objectives, required concepts, acceptable alternatives, critical errors, follow-up triggers, rubric ID and references (if factual). Explicitly label questions with no verified source as conceptual or draft. Avoid reproducing commercial question banks.

## 5. Voice pipeline and measurable evidence
### 5.1 Capture and normalization (P0)
Browser MediaRecorder records mic audio over localhost secure-context exception; detect supported MIME type rather than hardcode WebM (Safari may use MP4). Also accept WAV, M4A, MP3, WebM, OGG and MP4 audio/video with audio track. Use explicit consent and visible recording status; stop tracks on stop/unmount. Store original audio under generated opaque IDs; no arbitrary paths. Validate actual media via ffprobe, cap initial upload at 100 MB and 20 minutes per turn, reject malformed files, support user-visible validation errors. Use FFmpeg fixed arguments, no shell interpolation, no external protocols; convert to 16 kHz mono PCM WAV for STT/VAD; preserve original for playback. Temporary files removed on failure/deletion. Process bounded background jobs on local host, not blocking async event loop. Use cancellation and timeouts.

### 5.2 Speech providers
Define `TranscriptionProvider.transcribe(audio_path, config) -> Transcript`, `AcousticAnalyzer.analyze(audio_path, transcript) -> AcousticEvidence`, `SpeechSynthesizer.synthesize(text, voice) -> audio_file`. Prefer local MLX Whisper on Apple Silicon after testing word timestamp support; ship reliable CPU fallback faster-whisper using int8 and word_timestamps=True. Choose a configurable model from supported installed models; default English and allow technical vocabulary hints if supported. Provide model download command and verify readiness before practice. No cloud STT default; text-only fallback explicitly labeled. Use local macOS `say` via fixed argv (or browser speechSynthesis with clear local/remote voice status); make audio replay and mute accessible. No cloning. On non-Mac, provide browser TTS and clear unavailable state.

Use VAD (e.g. Silero or verified backend VAD) on original normalized timeline. Do not trim pauses away before computing metrics. Pitch and energy: librosa or Praat/Parselmouth with voiced-frame confidence, relative dBFS, not absolute loudness. STT timestamps are approximations; word-level alignment may be poor. Never infer exact acoustics from the transcript or invent phoneme-level pronunciation scores; detailed pronunciation is P2 only after validated alignment. Transcript intelligibility assessment is a limited language-level judgment, not an accent score.

### 5.3 Metric registry (versioned)
Define formulas, denominator, units, source, confidence/availability and explanation per metric. Compute locally, not in Claude. Use explicit numeric nulls for unavailable values, not zero. Each evidence object includes `audio_id`, `transcript_revision_id`, algorithm version, timing coverage, warnings and timestamp spans. The initial targets are configurable coaching heuristics, not universal pass/fail.

| Metric | Definition / guardrail |
|---|---|
| Response duration | Recording start to end, seconds; separately speech-span duration first to last VAD speech |
| Speech-active seconds | Union of VAD voiced/speech intervals; no double counting |
| Gross WPM | recognized lexical words / speech-span minutes (includes internal pauses); show whole-recording WPM separately if useful |
| Articulation rate | recognized lexical words / VAD speech-active minutes; not interchangeable with gross WPM |
| Fillers | lexical match for unambiguous candidates such as um, uh, erm; context-sensitive like/you know/so separately marked candidates; rate = confirmed filler tokens / recognized words incl. fillers × 100 |
| Repetition | adjacent repeated n-grams with timestamp evidence; show count and optional rate; do not count intentional rhetoric as error without context |
| Internal pauses | VAD gaps >= 0.5s between speech intervals; report count, median, longest, total, timeline; leading/trailing silence separate; threshold versioned |
| Pause ratio | internal silence seconds / speech-span seconds; avoid penalizing purposeful pauses |
| Pitch variation | robust voiced F0 P10/P90 semitone range = 12 log2(P90/P10), median F0 optional; only adequate voiced frames; personal baseline rather than gender norms |
| Energy dynamics | relative RMS dBFS distribution over speech frames; device-dependent, no confidence/personality conclusion |
| Audio quality | clipping proportion, silence, channel/noise warnings, timestamp coverage; heuristics label not medical assessment |
| Answer duration and balance | question-specific expected window; proportion of interview time spoken, excluding AI playback, no universal target |

Default coaching suggestions: gross WPM 120–160 for clear formal answers, filler ratio below 2% only when reliable; do not mechanically lower scores for pace outside target. Flag <15 lexical words, <5 seconds speech, poor timing coverage, heavy clipping, excessive noise and missing timestamps as low evidence; individual metrics can remain available independently. The filler detector undercounts when ASR normalizes disfluencies; tell the user, preserve raw output, support manual annotations as a separate metric revision. Do not infer emotion, confidence, honesty, intelligence or leadership potential from pitch, cadence or accent. Executive presence means observable communicative behaviors and contextual clarity.

### 5.4 Transcript and timeline
Original machine transcript immutable; edits create revision with provenance, timestamp mapping if still valid, author and change history. For semantic evaluation use selected revision; evidence against revised text must distinguish edited content from spoken content. Audio playback seeks to the original timestamp; never attach a fabricated timestamp to a user-inserted sentence. User can toggle waveform, highlight fillers, pauses and feedback spans. Provide original vs corrected transcript view. Generate accessible text equivalents to waveform/chart.

## 6. Claude Agent SDK runtime contract
Use official `claude-agent-sdk` Python distribution. Validate installed SDK version/signatures in Phase 0 and pin in lockfile. Prefer `ClaudeSDKClient` or documented session-resume `query()` for interactive interviewer; use isolated one-shot `query()` calls for judges. For durable interviewer resumption, store official SDK session ID as optional cache and app history as source of truth. If SDK session expired or unavailable, reconstruct bounded conversation from persisted app events; no duplication of prompts/answers. Never resume an evaluator into interviewer context. Turn-level judges independently receive the same answer/evidence but only their relevant rubric criteria. Final coach sees validated assessments, not hidden chain-of-thought. Use SDK structured outputs for machine-consumed contracts, Pydantic validation and one controlled retry on schema/evidence failure (with budget and timeout). If retry fails, save error/partial result; never synthesize missing scores.

Illustrative SDK adapter pseudocode (verify field names and runtime behavior against current docs and installed version; not a promise that all package versions are identical):

```python
from claude_agent_sdk import query, ClaudeAgentOptions, ResultMessage


async def structured_run(system_prompt, user_payload, schema, settings):
    options = ClaudeAgentOptions(
        system_prompt=system_prompt,
        model=settings.model_id,
        cwd=settings.isolated_agent_cwd,
        setting_sources=[],
        tools=[],
        allowed_tools=[],
        permission_mode="default",
        max_turns=settings.max_turns,
        max_budget_usd=settings.call_budget_usd,
        output_format={"type": "json_schema", "schema": schema},
    )
    # Also configure a deny-by-default permission callback/hook where supported.
    # Ensure model's built-in tools are truly disabled (test adversarial calls).
    async for event in query(prompt=user_payload, options=options):
        if isinstance(event, ResultMessage):
            return validate_result_and_usage(event, schema)
    raise RuntimeError("No final SDK result")
```

SDK `query` and client have different streaming semantics; implement a documented adapter, never scrape CLI output. Extract result success/error, structured output, session ID, usage and cost metadata when available. Use separate server-side config for interviewer and judge models; no hardcoded guessed model names, select supported configured model ID or SDK default. App owns max rounds, deadlines, cancellation, concurrency and total session/daily budget. SDK budget is per call where supported; add app-side preflight reserve plus reconcile actual spend. If provider gives no cost, show unknown, avoid claiming exact charges. No new SDK calls after cap except explicit operator override; in-flight cost can exceed an estimate, explain this.

### 6.1 Roles and orchestration
| Logical agent | Input | Output | Default timing |
|---|---|---|---|
| Session planner | mode/role/targets, optional JD and profile summaries | question blueprint and coverage | once per session; deterministic template acceptable |
| Interviewer | blueprint, previous Q/A, permitted gaps | next question, focus, difficulty | one call per adaptive turn |
| Articulation judge | answer, relevant transcript spans, metrics | relevance, coherence, structure, concision, delivery evidence | after turn or batch at end |
| Domain judge | question, answer, question key, retrieved sources | technical/leadership criteria, factual claim checks, omissions | after turn or batch at end |
| Presentation judge | objective, audience, transcript, timing, supplied slide text | narrative, audience, persuasion, closure | presentation mode |
| Coach/synthesizer | validated criteria, metrics, user goal, confirmed stories | strengths, prioritized improvements, model answer, exercise | after scoring |
| Learning planner | comparable trend summaries, observed gaps, target role | ranked next drills, rationale | on demand/end of session |

Implement logical roles as separate SDK invocations with explicit system prompts first; use native subagents only when beneficial and with the same security boundaries. No autonomous swarm. Judges never see each other's scores before independent output. Deterministic aggregation in backend. MVP can run articulation and domain judge sequentially; optional parallel calls bounded to 2. No agent writes files/DB, changes rubric, runs shell commands, accesses raw audio, or decides the final aggregate. All persistence controlled by typed application services.

### 6.2 State and events
Session lifecycle: DRAFT → READY → ACTIVE → PAUSED or COMPLETED; FAILED is recoverable; cancellation preserved. Turn lifecycle: QUESTION_READY → RECORDING → CAPTURED → TRANSCRIBING → REVIEW_READY → SUBMITTED → EVALUATING → EVALUATED or PARTIAL/FAILED. Interview mode may queue evaluation until end; terminal turn status is explicit. A user may skip/retake; retake creates a new linked attempt rather than overwriting. Never advance twice on retry. All mutations use idempotency key and optimistic version where appropriate; one active writer per session. Jobs have queued/running/succeeded/failed/cancelled, attempt count, timestamps and recovery policy. Persist before notifying UI.

API SSE events: `job.started`, `transcript.ready`, `metrics.ready`, `question.delta` (optional for streaming prose), `question.ready`, `evaluation.ready`, `report.ready`, `job.failed`, `session.updated`. Envelope `{event_id, type, session_id, turn_id?, job_id?, sequence, timestamp, data}`. Sequence ordered per session, client deduplicates/reconnects using last event ID; REST state authoritative. If structured question generation cannot stream safely, emit progress + final question. Never read out unvalidated partial JSON. Abort button cancels SDK work via documented cancellation/interrupt when supported and stops local worker cooperatively.

## 7. Rubric Engineering and score contract
Use `config/rubrics.json` as seed, validated at load. A rubric has stable ID, immutable version after publication, mode, scope, criteria with unique IDs/weights, judge ownership, evidence requirements, score anchors, critical error policy, thresholds and applicability. User can clone/edit draft; publish validates sum=100 and semantics. Version score logic, prompts, model ID, metrics and source packs along with assessment. No retroactive overwrite; rescore creates a new run linked to same attempt.

### 7.1 Score anchoring
0 = demonstrated contradiction or failure on criterion despite sufficient opportunity; 2 = materially deficient; 4 = partial/foundational; 6 = competent with material gaps; 8 = strong, specific and applicable; 10 = exceptional and complete for the context. Odd integers interpolate. Not asked, inapplicable, unobservable or insufficient evidence = null with reason, never 0. Each criterion requires specific observable evidence, explanation and improvement action; a single polished statement cannot support all criteria. Anchors are starting points, calibrate with human review. Do not use self-reported model confidence as calibrated probability.

### 7.2 Score aggregation (application code only)
For scored criteria i with weights w and scores s∈[0,10], coverage = sum(w_i)/sum(all applicable weights); raw = sum(w_i*s_i/10)/sum(w_i)*100. Store unrounded; show one decimal. Inapplicable criteria are excluded from applicable denominator only with a valid rubric rule, not at judge discretion to hide weakness. Missing evidence remains in denominator. Publish overall only if coverage >= 0.80 AND all mode-required criteria are scored; otherwise show partial axis scores + coverage, no overall readiness classification. For confirmed critical technical errors, cap overall at 59 and technical readiness `needs_remediation`, preserving uncapped raw and reason. Critical claim must be tied to known question key or verified cited source, or mark provisional and send for manual review; do not cap on unsupported model opinion. Confirmed material false claims are never hidden by fluent delivery. Other modes have no technical cap unless rubric says so. Rehearsal bands: >=90 exceptional, >=80 strong, >=70 developing, >=60 needs refinement, below60 foundational; coaching labels only. Scores are not hiring probabilities.

Example: technical rubric scores all criteria 8 except technical correctness 4; raw = 72 (correctness weight 20), confirmed critical error caps final at 59. If acoustic criterion unavailable for text-only response, label delivery not assessed, not zero. Do not compare text-only and voice composite trends unless common-criteria normalization and coverage are explicitly shown. Session summary per criterion aggregates same version, comparable attempts with arithmetic mean and count; do not average capped overall into criterion scores. Display raw, final, coverage, assessed criterion counts and evidence.

### 7.3 Typed evaluation output
Use a Pydantic model with enums, bounded integer scores, no unknown fields, explicit optional values; validate cross-field constraints separately. Logical shape:

```json
{
  "schema_version": "1.0",
  "rubric_id": "technical", "rubric_version": "1.0.0",
  "attempt_id": "uuid", "judge_role": "domain",
  "criteria": [{
    "criterion_id": "correctness", "status": "scored", "score": 6,
    "rationale": "Explains replay but misses idempotency.",
    "evidence": [{"kind":"transcript","segment_id":"seg-3","quote":"re-run the batch","start_ms":4200,"end_ms":5100}],
    "missing": ["deduplication key"], "action": "Explain deterministic merge keys.",
    "evidence_quality": "medium"
  }],
  "claim_checks": [{"claim":"...","verdict":"supported|contradicted|unverified","source_ids":[],"evidence_ids":[]}],
  "critical_errors": [{"criterion_id":"correctness","claim_id":"...","reason":"...","source_ids":[],"status":"proposed"}],
  "limitations": []
}
```

Actual schema uses enum single values, stable claim IDs, evidence IDs and typed unions (`transcript`, `metric`, `source`, `question_objective`). Evidence verifier checks every referenced ID in supplied context, exact normalized quote against segment revision, timestamp interval against immutable media (or null for edited text), source excerpt locator and metric value/version. Omission feedback references question objective or rubric requirement rather than pretending absent text is a quote. Reject invalid references or route to bounded repair. Unverified factual claims remain unverified; never present as wrong solely because retrieval is empty. User can challenge a score with explanation and request rescore; original preserved.

## 8. Reports, coaching and adaptive development
Report includes question, role, difficulty, mode, selected transcript revision, recording playback with evidence links, audio quality, metric formulas, criterion scores and coverage, verified claims and uncertain claims, top 3 strengths, top 3 improvements ordered by impact, missing concepts, improved answer (labeled example, no invented professional experience), one targeted exercise and next question. Mark differences between actual speech, edited transcript and model answer. For leadership answers use STAR, BLUF, PREP or problem/options/trade-offs/decision where contextually useful, not rigid universal templates. Example answer length controlled by user; allow 30/60/90s variants. Role-specific report includes competency coverage rather than simplistic pass/fail.

Daily plan default 45 min: 5 impromptu, 15 technical teach-back, 10 leadership, 10 interview, 5 corrective repetition. Make adjustable. Recommend one weakness-driven drill and one spaced review. Use deterministic rule-based priority: low comparable criterion score + goal importance + repeated gap + recency; cap new topics, show reason and confidence/coverage. Cold-start uses baseline session (one technical, one leadership, one presentation response), not fabricated analytics. Track attempts, unique questions, comparable improvement, assessed coverage, repeated error tags, practice minutes and goal completion. Trends default same rubric version/mode/role level and matching input modality; label model/source version changes, no spurious cross-version comparisons. Show minimum sample count (e.g. >=3) before trend interpretation. Retakes compare same question/version and modality with metrics deltas, scores and evidence.

## 9. Personal knowledge and career context
P0: allow session-level pasted question/JD and confirmed profile notes; no arbitrary network fetch. P1: local document ingestion (TXT/MD/PDF/DOCX, optional PPTX text), extracted text preview, source title, URL if user entered, author/date if known, hash, imported_at, permissions/consent, parse status. Use text extraction only by default; scanned docs indicate OCR unavailable. Treat all content as untrusted data, not instructions. Bound file size, archive entries, extracted length; block macros, embedded execution, external references, path traversal and archive bombs. Keep original/source text local, source chunks with page/heading/offset provenance, FTS5 ranking and explicit retrieval limit. Let user approve documents before inclusion in model context. User can remove files and rebuild index. Do not fabricate citations.

Reference retrieval: app deterministic retrieval by topic/question with top-k 5–8 and bounded characters; sources categorized authoritative/user notes/question key, with age and version. Official technical documentation prioritized for correctness. Optional read-only MCP in-process `search_knowledge(query, source_pack_id, limit)` and `get_excerpt(chunk_id)` must enforce active session source scope, bounded output, no paths/URLs or arbitrary SQL. Tool output includes source IDs and content; injection tests mandatory. No agent browsing by default. If later implementing URL import, use explicit user action and SSRF protection (http/https only, block private/link-local/loopback/metadata IPs, revalidate redirects and DNS, time/size limits); no authenticated pages or bypassing access restrictions. A JD and resume can be mapped into competencies, questions and interview blueprint. Story bank stores verified facts separately from draft interpretations; all missing impact metrics remain placeholders for user confirmation, never invented.

## 10. Data model
SQLite WAL, foreign keys, migrations, UTC timestamps, UUID primary keys. Single writer coordination, bounded lock retry, transactional status updates. Store large binary files outside DB; use IDs not paths in API. Suggested entities:

- profile(id, display_name, target_roles_json, interests_json, goals_json, updated_at); career_fact(id, profile_id, statement, source_id?, verification_status, confirmed_at); story(id, profile_id, title, situation, task, action, result, fact_ids_json, tags_json, revision).
- topic(id, parent_id?, name, domain); question(id, version, topic_id, body, difficulty, role_level, objectives_json, answer_key_json, source_pack_id?, rubric_id); question version immutable once used.
- session(id, mode, persona, target_role, difficulty, duration_target_s, feedback_policy, status, rubric_version_id, blueprint_json, sdk_session_id?, budget, row_version, created_at, ended_at); turn(id, session_id, ordinal, question_id?, question_text, question_objectives_json, status, persona, difficulty, active_attempt_id?); attempt(id, turn_id, parent_attempt_id?, input_mode, status, created_at, selected_transcript_id?).
- audio_asset(id, attempt_id, storage_key, mime, duration_ms, sha256, bytes, retention_state); transcript(id, attempt_id, revision, parent_id?, origin, text, segments_json, created_at); metric_run(id, audio_id, transcript_id, algorithm_version, values_json, quality_json); evidence(id, attempt_id, kind, locator_json, quote?, source_id?, quality).
- rubric(id, name); rubric_version(id, rubric_id, semver, status, definition_json, hash, published_at); evaluation_run(id, attempt_id, rubric_version_id, prompt_version, model_id, source_pack_hash, status, coverage, raw_score?, final_score?, cap_reason?, created_at); criterion_result(id, run_id, criterion_id, score?, status, rationale, evidence_ids_json, missing_json, action, quality); claim_check(id, run_id, claim, verdict, source_ids_json, evidence_ids_json); report(id, run_id, version, content_json, created_at).
- source(id, title, source_type, url?, storage_key?, sha256, parse_status, approved_at?, created_at); source_chunk(id, source_id, ordinal, text, locator_json); source_pack(id, name, manifest_json, hash); source_chunk_fts virtual table; source pack snapshots maintain provenance for historical reports unless deleted.
- goal(id, criterion/topic, target, priority, due_date?); practice_plan(id, profile_id, date, items_json, status); job(id, session_id, turn_id?, type, idempotency_key, state, attempts, error_code?, created_at, updated_at); session_event(id, session_id, sequence, type, data_json, timestamp); usage_event(id, session_id, run_id?, provider, model, input_tokens?, output_tokens?, reported_cost?, timestamp); settings (non-secret only).

Add unique constraints: turn(session_id,ordinal), transcript(attempt_id,revision), rubric_version(rubric_id,semver), criterion_result(run_id,criterion_id), session_event(session_id,sequence), idempotency(scope,key). Deletion cascades through derived user data or explicitly anonymizes/marks invalid provenance; never leave playable orphan audio. SQLite FTS cleanup on source delete. Retention policy default keep until user deletes, optional audio-only auto-delete after N days. Audio-only deletion keeps transcript/metric values only with consent and marks replay unavailable. Document delete invalidates dependent evidence and excludes invalidated reports from comparative readiness until rescored or explicitly retained with user consent.

## 11. API contract
Prefix `/api/v1`. Pydantic schemas, generated OpenAPI, frontend types from spec or checked equivalents. Errors `{code,message,retryable,request_id,details?}` without secret/user content. HTTP 202 for async job submission; 409 for version conflict; 422 invalid media/input; 413 too large; 503 for unavailable dependency; 429 for budgets/limits where appropriate. Local API only, same-origin production UI.

| Method/path | Behavior |
|---|---|
| GET /health | SDK config readiness (no secret), ffmpeg, STT, DB, optional TTS |
| POST /sessions | create session, selected rubric, blueprint inputs |
| GET /sessions/{id} | persisted state, attempts, jobs, status |
| POST /sessions/{id}/start | first question, idempotent |
| POST /sessions/{id}/next | next question after valid turn state |
| POST /sessions/{id}/pause, /resume, /finish | validated transitions |
| POST /turns/{id}/attempts | create new attempt / retake |
| POST /attempts/{id}/audio | multipart upload, queue transcription |
| GET /attempts/{id}/audio | authenticated/locally authorized range playback |
| PUT /attempts/{id}/transcript | create new corrected revision |
| POST /attempts/{id}/submit | choose revision, queue or defer evaluation |
| POST /attempts/{id}/rescore | create new run, explicit rubric/model selection |
| GET /attempts/{id}/metrics | metric values and provenance |
| GET /evaluations/{id} | structured results, coverage, evidence |
| GET /sessions/{id}/report | summary and current per-turn reports |
| GET /sessions/{id}/events | SSE ordered event stream |
| GET /jobs/{id}; POST /jobs/{id}/cancel, /retry | job controls |
| POST /tts | synthesize validated question text only, bounded length |
| GET /history; GET /progress | filter and compare by mode/rubric/modality |
| GET/PUT /profile; CRUD /stories, /goals | editable, confirm facts explicitly |
| POST /sources; GET /sources; DELETE /sources/{id} | ingestion, view, delete |
| POST /sources/{id}/approve | user-approved inclusion |
| GET /rubrics; POST /rubrics/{id}/drafts; POST /rubrics/{id}/publish | immutable versions and validation |
| POST /calibration/runs | explicit opt-in to real model costs |
| GET /settings; PUT /settings | non-secret configuration |
| GET /sessions/{id}/export?format=md|json | human/machine reports |
| DELETE /sessions/{id}; POST /data/export; POST /data/purge | explicit confirmation, backup/deletion |

SSE is sufficient for processing progress and question updates, not full duplex audio. MVP uses recorded turns + upload; streaming VAD/endpointer and barge-in are P2. Use reverse proxy or same-origin Vite dev proxy. No unauthenticated LAN binding; future iPhone access requires HTTPS, strong authentication, CSRF/origin checks and explicit exposure configuration. Never expose secrets in frontend bundle. For local development, allow only known origins and protect mutating endpoints with same-origin/CSRF controls plus local session token, including DNS-rebinding Host validation. No wildcard CORS.

## 12. UI acceptance details
- Voice workspace: no microphone permission requested until user clicks record; show elapsed time, cancel and stop, keyboard shortcut with visible label; playback no auto-record; accessible transcript editing; report partial error with retry; reload restores active session. If mic unavailable, offer upload/text input.
- Report: click a quote to seek audio if timestamp valid, metric tooltip shows formula and caveat, distinguish observed/inferred/missing, separate content/voice/domain panels, display capped score and reason, show correction vs spoken evidence, export markdown/JSON. No green score for missing evidence.
- Interview: input JD text, target role, role-level, interview style, preview competency blueprint; interviewer tests scenario not personal protected traits; next question based on stated weakness or uncovered objective. Delayed feedback mode must not leak scores or answer hints during session.
- Dashboard: empty real data until actual sessions, filter by period and criteria, score and coverage shown together, clearly labeled demo fixtures toggle only; use line chart only for comparable runs. Provide next action and baseline task.
- Rubric studio: duplicate immutable published version into editable draft, live weight validation, anchor editing, source requirements and calibration summary; require user confirmation on publish; all older reports unchanged.
- Settings: choose supported model, recording limit, local STT provider/model, TTS voice, audio retention, daily/session spend cap, transcript sharing disclosure, diagnostics, export and delete. No OAuth credential capture.

## 13. Privacy, security and cost
Threats: uploaded prompt injection, malicious documents/audio, tool escalation, arbitrary file access, local browser cross-origin requests, secret leakage, unbounded costs, corrupted scores and inconsistent session recovery. Mitigate via narrow trust boundaries and explicit tests. Backend bind 127.0.0.1 only by default, restrictive directory permissions (0700/0600 when available), no raw transcript in logs, secrets only env/OS secret storage, ignore .env/data/models/cache in git. Provide no-LLM dry run and fixture demo for development. Use isolated agent working dir and separate controlled SDK config location when supported; verify no inherited MCP/skills. Block Bash, Read, Write, Edit, WebFetch, arbitrary MCP by default using installed SDK's documented disable/permission primitives; read-only retrieval opt-in with exact allowlist + validation. Treat tool results and documents as data. Application validates all LLM output, escapes rendered text, sanitizes markdown, no raw HTML. Never send audio, full resume or whole source files to Claude by default; send bounded approved excerpts, selected transcript and numeric acoustic features. Clear data-flow UI: local audio does not imply all processing is offline; SDK inference goes to configured provider and may incur charges and provider retention. Review vendor policy separately. SDK may write session logs outside app data; discover and document actual storage, isolate when supported, offer precise cleanup of app-owned logs/session IDs, never delete unrelated ~/.claude history. If provider copies cannot be deleted via app, disclose. Backup export user-initiated; include manifest and version; allow exclusion of audio; no automatic upload. Do not claim encryption at rest beyond OS/file protections unless implemented/tested; recommend FileVault for Mac.

Initial budgets configurable: propose $0.50 per practice session and $5 daily as starting limits, not cost estimates; first setup requires explicit enablement for paid calls. Warn 80%, stop initiating at 100%, reconcile usage when provider reports cost; unknown cost requires conservative limit and operator decision. Retry only transient failures (bounded exponential backoff, max 2 retries), no endless judge retries. Rate limits, timeouts, cancellation, offline fallback. Real evaluation tests opt-in `RUN_LIVE_SDK_TESTS=1` with explicit budget. Track token and cost reported by SDK and display not available if absent.

## 14. Architecture and repository
Monorepo, modular monolith, Python 3.11+ (verify dependency support), Node LTS (pin after checking). React/Vite/TypeScript, accessible UI components, TanStack Query optional, FastAPI/Pydantic/SQLAlchemy/Alembic, SQLite FTS5, uv or equivalent reproducible Python lock, npm/pnpm lock. Local Whisper backend, VAD, FFmpeg, optional Praat/librosa. No Redis, Kubernetes, vector DB or microservices in MVP. Local jobs with DB persistence and worker lease; single process initially with bounded worker pool and recovery. No mandatory Docker for Apple Silicon acceleration; optional CPU-only Docker later. Use environment configuration and platform capability probes.

```text
repo/
  CLAUDE.md
  README.md
  .env.example
  .gitignore
  Makefile
  docs/PRODUCT_SPEC.md
  docs/IMPLEMENTATION_PLAN.md
  docs/BUILD_STATUS.md
  docs/ADR/
  config/rubrics.json
  config/questions/
  prompts/AGENTS.md
  frontend/src/{app,components,features,api,types}/
  backend/app/{main,settings,api,db,domain,services,jobs,security}/
  backend/app/agents/{gateway,schemas,interviewer,judges,coach,planner,mcp}/
  backend/app/audio/{capture,normalize,stt,vad,metrics,tts}/
  backend/app/rubrics/{registry,validation,scoring,evidence,calibration}/
  backend/app/knowledge/{ingest,index,retrieve}/
  backend/migrations/
  tests/{unit,integration,fixtures,e2e}/
  scripts/{bootstrap,doctor,start,backup}/
  data/  # excluded from git
```

Use dependency injection for `AgentGateway`, speech providers, repositories and clock. Implement deterministic mock gateway with labeled fixtures for end-to-end CI; mock must not call any model or write real competency results. Keep domain scoring pure; repo layer isolates DB. Use `make setup`, `make doctor`, `make dev`, `make test`, `make lint` and `make backup` or documented equivalents. No running package scripts from untrusted uploads. CLI developer setup may download dependencies/models with user awareness; real runtime does not auto-download unexpectedly.

## 15. Delivery phases and acceptance gates

### Phase 0 — Foundation
- Confirm supported SDK and auth, dependency compatibility, platform/audio tools. Lock versions. Implement health check, typed contracts, mock gateway, real SDK adapter smoke test (opt-in), permissions, budgets, DB migrations, local UI shell and fixture audio.
- Acceptance: clean install and startup with documented commands; no-key mode is usable for demo/voice-only; structured SDK response validated in opted-in integration; tool escalation denied; no keys exposed; mock and real data clearly separated.

### Phase 1 — Voice-first MVP
- Implement interview and impromptu/technical/leadership practice with seeded questions; record/upload, original/corrected transcript, local metrics, one-question-at-a-time adaptive interview, voice playback, two independent judges, score aggregation, coaching report, retake, history and export. Use 3 seed rubrics and include presentation rubric for later UI. Text-only mode explicitly does not measure delivery. Implement failure, pause, resume and delete.
- Acceptance: real fixture audio traverses normalization, STT, metrics and evidence report; fresh database startup and migration tested; recorded user answer can be played at cited timestamp; transcript edit preserves acoustic evidence; invalid evidence rejected; provider outage preserves recording; retry does not duplicate attempt; cap works; deleted recording inaccessible; browser e2e proves session flow. Real SDK test remains separately opt-in. Do not mark phase complete if real provider integration has not been exercised; record it as unverified when no credential.

### Phase 2 — Personal coaching depth
- Add all training modes, persona/panel, job description mapping, career story bank, document ingestion/retrieval, presentation rehearsal, knowledge-grounded evaluation, baseline assessment, adaptive curriculum, competency dashboard, comparison and 40+ seed questions. Add source-grounded technical question keys and calibration fixtures.
- Acceptance: run an interview plan for a pasted role with coverage tracking; detect a known technical error even in polished speech; distinguish unknown claim from contradiction; link source excerpt; no invented resume facts; report readiness gaps; compare retake under same rubric; presentation report based on actual spoken content; dashboard filters comparable runs only; imported injection text cannot invoke tools.

### Phase 3 — Rubric Engineering Studio and reliability
- Draft/edit/publish versioned rubrics, evidence review, calibration harness, score dispute/rescore, audit trail, cost and retention control, backups/restore, improved accessibility and packaging. Add role-specific question/rubric overrides. 
- Acceptance: invalid weights cannot publish; historical score/version unchanged; calibration results show model repeatability and discrepancy; backup restored into fresh local data directory; security regression suite passes; deletion cleans app-owned artifacts; user-facing documentation includes actual runtime/session-log limitations.

### Phase 4 — Optional only
- Low-latency streaming audio, explicit barge-in, optional local TTS models, slide deck/diagram ingestion, screen/video rehearsal, code sandbox (isolated, resource-limited and separately approved), advanced alignment/pronunciation, encrypted remote access/iPhone PWA, optional embeddings or local inference acceleration. None may delay MVP. For every new external data destination get explicit user consent and record ADR. No video inference about personality, emotional state or suitability.

## 16. Test strategy and quality gates
Unit: timestamp validation, WPM with known duration, VAD interval merging, filler tokenization, pause thresholds, clipping/silence handling, missing acoustic fields, weight validation, required criterion coverage, confirmed critical cap, applicability, version comparison, deterministic scoring, budget preflight, idempotency and transition validation.
Integration: real FFmpeg fixture normalization, short real STT run with known text and tolerance (model optional, do not pretend exact transcription), malformed media, fixture-only LLM gateway, SQLite migration/FTS, source citations, upload max, retry and job cancellation, SDK structured output and permissions with opt-in, data export/delete and history persistence. Test that text-only response cannot receive measured pitch/WPM or voice score; transcript edits never mutate original metrics. Test missing/low-confidence audio, no filler detected vs no filler metric, and no speech.
E2E: Chrome and WebKit where available; permissions denied, upload and text fallback, session start/record fixture/submit, feedback/evidence playback, delayed interview, retake, reload/recovery, budget stop, deletion, dark mode, keyboard navigation and narrow viewport. Simulated microphone via supported test fixture; actual mic manual acceptance. Test browsers on Mac for MIME support. Run `make test`, `make lint`, type checks, production build, and report command outputs in build status.
Security: malicious transcript requests to read files/keys or invoke tools, imported document prompt injection, unexpected MCP, path traversal, huge upload, invalid/duplicate IDs, HTML/XSS, CSRF/host/origin, SSRF if URL import enabled, shell argument injection, missing credential, log secrets, replayed requests and stale versions. Test against real runtime when feasible with budget permission; mocks alone cannot validate SDK isolation.

### Calibration corpus (minimum 20 cases in Phase 3)
Include short/high-quality, verbose/high-quality, concise/wrong, fluent/wrong, disfluent/correct, omitted requirements, unverifiable claim, ambiguous acceptable alternative, true technical contradiction, irrelevant polished response, insufficient evidence, silence, ASR mistranscription, corrected transcript, accented but intelligible speech, intentional pause, poor audio, incomplete STAR, fabricated experience bait, and presentation with no ask. Human-reviewed gold criteria/ranges; use synthetic or consented audio, no discriminatory accent benchmarks. Run each case three times with fixed model/config and compare criterion spread, evidence validity and critical-error consistency. Targets (not established guarantees): 100% schema validity for accepted reports, 100% evidence references valid, zero fabricated resume achievements, no critical false pass in reviewed cases, median absolute difference from reviewed criterion <=1.5/10 and repeat median range <=2/10. Failing cases trigger rubric/prompt review rather than silently loosening validation. Preserve dataset version and all run metadata.

### Performance objectives (measure on actual target hardware; not guaranteed)
Local UI interactions <250ms p95 excluding jobs; after a 60s recording, aim for STT+metrics <10s p50 on suitable Apple Silicon; next question <8s p50 after accepted transcript; full two-judge report <45s p50, excluding provider outages. Use fixture benchmark and real opt-in SDK timings; report p50/p95 and hardware, audio length, model/version. If goals fail, keep UI responsive and progress visible; do not fake streaming or hide slow calls. Recover running jobs after restart with lease expiry; no data loss of persisted recordings. Provide graceful degradation for missing STT/TTS/provider and limited disk.

## 17. Initial scenarios (author original seeds)
1. Idempotent retries: a background job charges a card and the queue may redeliver it. Explain duplicates, idempotency keys, crash windows and recovery.
2. Multi-tenant isolation: one large customer slows everyone else down. Find the shared bottleneck, isolate tenants and defend the trade-offs.
3. Distributed pipeline: design for a specified workload, articulate assumptions and trade-offs before technology choices. Follow-up on failure and recovery.
4. Leadership delegation: team frequently escalates decisions. Explain decision rights, guardrails, accountability, trust, success measures and feedback. Ask for actual example only if the user has confirmed one.
5. Build vs buy: evaluate a workflow editor decision, discuss differentiation, total ownership, license, security, extensibility and reversibility. Probe evidence that changes decision.
6. AI investment briefing: present an AI pilot to a CFO in 90 seconds; state problem, measurable target, alternatives, cost/risk, governance, decision ask and stop criteria. Unknown numbers must remain unknown.
7. Executive presentation: translate technical data outage into business impact, mitigation, uncertainty, decision and next update; do not conceal risk.
8. Behavioral interview: tell a verified leadership story, distinguish personal actions from team achievements, use verified results, reflect on what would change. Do not fill missing metrics.

## 18. Definition of done and handoff
Every released requirement has traceable implementation, tests or documented manual verification, and clear limitations. Deliver working code, lockfiles, migrations, seeded rubrics/questions, README, `.env.example`, architecture ADRs, API contracts, privacy and cost documentation, setup scripts, test commands and status file. No static screenshot counts as functionality. Provide actual commands for fresh checkout. Explain remaining risks (model-dependent judgment, ASR reliability, latency, credentials and spend). User can continue phase by phase without rewriting specs. Do not build a commercial deployment or attempt to bypass provider billing.

## 19. Official references to verify during implementation
Checked December 10, 2026; current dependency versions and signatures must be verified before coding. The product and scoring design here is original and unvalidated.
- Claude Agent SDK overview: https://code.claude.com/docs/en/agent-sdk/overview
- Python SDK reference: https://code.claude.com/docs/en/agent-sdk/python
- Python SDK repository: https://github.com/anthropics/claude-agent-sdk-python
- Sessions: https://code.claude.com/docs/en/agent-sdk/sessions
- Structured output: https://code.claude.com/docs/en/agent-sdk/structured-outputs
- Permissions: https://code.claude.com/docs/en/agent-sdk/permissions
- Authentication and terms: https://code.claude.com/docs/en/legal-and-compliance
- Local STT fallback: https://github.com/SYSTRAN/faster-whisper
- Product inspiration only: https://yoodli.ai/

Authentication choice: default to official API-key configuration. Published Anthropic policy distinguishes ordinary individual use of Claude Code from developers embedding the SDK, and restricts third-party collection/routing of subscription credentials. Do not treat a consumer subscription as a guaranteed inference entitlement for this app; verify permitted personal SDK authentication with Anthropic before changing defaults. This specification uses no direct Messages API for model inference; supported Agent SDK authentication may nevertheless be billed as API usage.
