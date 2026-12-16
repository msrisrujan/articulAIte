# ADR 0011: The articulation trainer

Date: 2026-12-10 · Status: proposed (the owner asked for "a generic module to train my articulation iteratively" with the best features in the industry; the design below is the builder's choice and is for the owner to review)

## Context
The app could already answer the same question again and compare attempts (ADR 0005), measure delivery and keep "your usual" values (ADR 0007), and coach each answer. What it lacked was a loop built for improving *how you say something*, on any topic, with a clear thing to change each time.

What current speech coaching products do, from their public pages (December 2026):
- **Yoodli**: filler, pace, pause and word-choice analytics, a published list of "weak words", trend lines across sessions, AI roleplay. No built-in redo drill.
- **Orai, Speeko**: prepared and freestyle practice, impromptu prompts, short exercises and lessons, scorecards per session, streaks, "Try again" on feedback.
- **Articulate (iOS)**: 60-second answers on a random prompt from a "prompt wheel", filler and pace results, comparison over time.
- **Wellspoken**: "Daily 60", a "Filler Eliminator" aimed at your own patterns, hedging in its analysis.
- **Poised** (closing October 2026): hedging words and crutch words counted in meetings.
- **speaking.app**: rewrites a rough answer into STAR, PREP or other frameworks.

The common pattern of what works: **one prompt, repeated, one corrective goal per repetition, measured feedback, and a structure to hang the answer on.** That is also the spec's "Retake / deliberate practice: same question, one corrective goal, compare evidence".

## Decision
- A new screen, **Articulation trainer** (`/trainer`), not tied to a mode, a role or the question bank. A drill is one prompt answered in 2 to 6 rounds (one more can be added, up to 8).
- **Prompt**: the speaker's own (anything they want to say better), or a surprise prompt from a deck of 39 original, generic prompts in six kinds (`config/drill_prompts.json`, draft). A quick drill starts a surprise prompt with point-reason-example-point, three rounds of a minute.
- **Answer structure** (optional): point-reason-example-point, bottom line first, STAR, what-so what-now what, problem-solution-benefit, past-present-future. The steps stay on screen while recording. The structure goes to the judges as the turn's objectives, so the impromptu rubric's structure criterion is judged against it.
- **Round lengths**: 30 to 120 seconds, the same every round or a quarter less each round ("compress", never under 20 seconds). Each round's own window is what the judges are told and what the time check uses.
- **One focus per round**, chosen in `app/domain/drill.suggest` from the previous round's stored results, in a fixed priority: over time; a weak point, relevance or structure score (6 of 10 or less); fillers (4 or more); weak words (4 or more); concision; a sentence of 35 words or more; pace outside 120 to 160 words per minute; three sentences starting the same way; repetitions. With nothing flagged, the lowest criterion is suggested. The speaker can take the suggestion, pick another focus or none. Foci that need audio are never offered for a typed round.
- **The check** (`app/domain/drill.check`) compares the round with the one before: fewer of a count, a criterion score that rose (or stayed at 8 or more), time inside the window (half the window up to 115%), pace inside the range ("better" when closer). It is `unknown`, with the reason, when the two rounds cannot be compared (sample against real, spoken against typed, a different rubric version) or a measure is missing. No number is invented.
- **Weak words, repeated sentence openers and sentence length** are counted in the judged transcript by `app/domain/wording` (our own list of hedges and empty words). They are coaching counts only: never sent to a model, never part of a score.
- **Storage**: a drill is an ordinary session in mode `articulation_drill` (not listed in Practice), with one turn of kind `drill` judged with the `impromptu` rubric; each round is an attempt at that turn. The prompt's origin, the structure, the round windows and the chosen foci are kept in `session.blueprint_json["drill"]`. No new table or column.
- **What leaves this computer**: the prompt (typed or from the deck), the structure's steps as objectives and each round's time window, with each round's answer, to the same judges and coach as any answer. Settings says so. Foci, counts and checks never leave.
- **Voice**: a prompt from the deck can be read by the natural voice; a prompt the speaker typed is never spoken (`/turns/{id}/question-audio` answers 404 for it).

## Consequences
- Drills appear in History and in Progress as their own line (question mode `articulation_drill`), so they are never mixed with other impromptu answers.
- Each round is a full judging (articulation and delivery judges plus the coach), so a six-round drill costs about as much as six answers and counts toward the session guard.
- Not built, and left for later: live nudges while speaking (needs live transcription), streaks, a drill item in the daily plan, and a coach-written "stronger version" of the speaker's own words beyond the existing outline.
- The thresholds and the word lists are drafts to tune once real rounds exist.
