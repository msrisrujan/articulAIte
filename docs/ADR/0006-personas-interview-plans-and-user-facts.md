# ADR 0006: Personas, interview plans, presentation rehearsal and facts about the user

Date: 2026-12-10 · Status: accepted (built in milestone 2a; every item is the builder's choice and is for the owner to review)

## Decision

### Topic catalog
- `config/taxonomy.json` lists 10 domains and 45 topics, each with keywords. Seed questions are tagged with topic ids, a job description is mapped onto the same topics, and stories are tagged with them. That shared vocabulary is what lets a plan say "this requirement has two questions and one story".
- Every seed question says what stands behind its answer key: `conceptual` (no verified source) or `sourced` (with references). All 49 are `conceptual` and `draft` today. Nothing is labelled verified until the owner reviews it.

### Personas
- 13 interviewer personas (`app/personas.py`) with goals, knowledge, stance, a follow-up policy and the rubrics they normally ask under. They are roles. No persona imitates a real person or claims to represent an employer, and the interviewer prompt says so.
- Each mode has a usual interviewer and a short list of alternatives. The interviewer model receives the persona's brief. The persona changes how follow-ups are asked; it never changes the rubric or the score.
- A panel interview is sequential persona switching: each planned question is asked by the panel member whose area it is, and that member asks its follow-up.

### New modes
- Technical teach-back and system design defense use the technical rubric. Executive briefing has its own draft rubric (bottom line first, the decision asked for, options, risk, business framing).
- A question can state its own answer time (the two briefing questions do). The candidate sees it and the articulation judge judges concision against it.
- Presentation rehearsal has no question bank. The user types the title, purpose, audience, target time and, if they wish, an outline and slide text. A third judge, the presentation judge, assesses what was actually said against that plan. The outline and slide text are passed as untrusted data and are never evidence: a point that appears only on a slide earns nothing. Timing is judged from the measured duration only, so a typed rehearsal has no timing score (missing evidence, not zero).

### Interview plans (job description mapping)
- A pasted job description is mapped onto the catalog by a keyword matcher that is always available and never calls a model. Each competency carries the sentence it came from, copied word for word. The list is capped at 12 and balanced so a long technical list cannot push out every leadership and behavioral requirement.
- Optionally (SDK mode only, off by default, and the UI says the text is sent to Claude) the session planner model proposes the mapping. The application keeps a proposal only if the topic exists in the catalog and the requirement appears in the job description word for word. If nothing survives, the keyword mapping is used and the plan says so. The model never sees the user's profile.
- The question plan is built by application code (`app/domain/blueprint.py`): about one question per nine minutes, the most important competencies first, a seed question tagged with each. When the bank has no question for a competency, up to two slots ask the interviewer to write one at that point; a seed question always comes first so an interview can start without a model call.
- A request for a generated question carries the interviewer's role, the catalog topic, the difficulty, the questions already asked in the interview and the target role the user typed. It carries the job description line the competency was quoted from only when the user sent that job description to Claude for this plan and Claude's mapping is the one in use (`plan.mapper == "model"`). With the keyword mapping the pasted text never leaves the machine, so the question is written from the catalog topic alone. The first version sent the line in both cases, which contradicted what the page tells the user; this was found in review after the pull request was opened and fixed before it was merged (`interview-opener-2`).
- The plan page shows which competencies will be covered and by whom, not the questions.
- An interview from a plan is a full mock interview: feedback is held until it is finished.
- Coverage per competency is not planned, not asked, skipped, answered, answered with no score, or assessed. While an interview is running its answers count as answered and nothing a judge produced is shown. A score is the mean of the published scores for that competency. Sample (mock) results are flagged and are never mixed into a real mean.
- A readiness gap is any competency that is not assessed with a real score of 70 or more. 70 is the bottom of the "developing" band and is a starting point to tune.

### Facts about the user
- Profile fields, career facts and stories are typed by the user. No model writes or extends them.
- A fact is `draft` until the user confirms that exact sentence. Changing its wording makes it a draft again. Rejected facts are kept (so they are not re-suggested later) and never used.
- A story links to facts and is tagged with topics. The app lists what is still open in a story (an empty part, a placeholder, a result with no figure, unconfirmed linked facts) and never fills any of it in.
- Sharing with the coach is off by default. When the user turns it on, confirmed facts (at most 8, the ones most related to the question and answer) are sent to the coach for behavioral, leadership, briefing and presentation answers. Drafts and rejected facts are never sent. Technical answers never get them.
- Figure guard: for those same four rubrics, any figure in the coach's text (a percentage, an amount of money, a count above 10, a year) that does not appear in the answer, the question or the confirmed facts is replaced with `[your figure]`, and the report says how many were replaced. Small counts and answer lengths ("3 examples", "90 seconds") are left alone. This is a check on numbers only; the prompt also forbids inventing employers, projects and results, but the application cannot verify free text.

### Data
- Deleting a plan deletes its pasted job description and keeps the interviews already done. "Delete all practice data" now also deletes plans, facts, stories and the profile.
- Migration 0004 adds columns with `ALTER TABLE ... ADD COLUMN` only. Rebuilding `session` or `turn` (which Alembic's batch mode does to add a constraint or drop a column) drops the old table, and with foreign keys enforced that cascades and deletes every turn and answer. This was caught by a test with real rows before the migration shipped. `session.plan_id` is therefore not a database foreign key; deleting a plan clears it in the same transaction.

## Consequences
- An interview plan can be made and practised with no model at all, and in mock mode the mapping shown is the real keyword mapping, not sample data.
- The keyword matcher is literal. It misses requirements worded in ways the catalog does not list, and it can over-weight a sentence that happens to use several keywords. The catalog keywords are the place to tune it.
- A generated opening question has no answer key, so a technical error on it is always provisional.
- For a keyword-mapped plan a generated question is written from the catalog topic and the target role only, so it is less specific to the posting than one written with the quoted line. That is the price of the pasted text staying on the machine.
- Settings lists everything that can be sent to Claude and the choice that turns each item on. A new kind of outgoing data has to be added to that list in the same change.
- With sharing on, confirmed facts leave the machine as part of coach requests. The Profile page says this next to the switch.
- The figure guard can replace a legitimate number the coach derived (for example a sum of two figures the user gave). The note in the report makes that visible.
