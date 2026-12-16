# ADR 0004: Evaluation pipeline, evidence verification and error grounding

Date: 2026-12-10 · Status: accepted

## Decision
- One answer is evaluated by two independent model calls. The **domain judge** gets the question, objectives, answer key and the domain criteria. The **articulation judge** gets the same transcript, the articulation criteria and, for voice answers, the locally measured delivery metrics; it also judges the delivery criterion from those metrics (spec 6.1). Neither sees the other's output. A judge's output for a criterion it does not own is ignored.
- Judges return criterion judgments and evidence references only. **The application verifies every reference** before accepting a score (`app/domain/evidence.py`): a transcript quote must appear verbatim, ignoring case, punctuation and spacing, inside one segment and be at least three words; a metric reference must name a metric that has a value; the evidence kind must be one the rubric allows for that criterion. A scored criterion with no verified evidence is downgraded to "not enough evidence" and the model's score is discarded.
- A quote found in a different segment than the one cited is accepted and re-pointed, because the words are really in the answer. Quotes spanning segments are rejected.
- Verified quotes get timestamps from word timings on the original recording, so the UI can play from that point. Quotes from a user-corrected segment use the segment's time range and are flagged.
- Coverage, raw score, publication, caps and bands come from `app/domain/scoring.py` only. The coach runs last, receives the verified judgments and score, and cannot change them; coach items for unknown criteria are dropped.
- **Critical errors.** The domain judge may report a material false claim. It caps the score only when all of these hold: the quoted claim is verified in the transcript, the criterion can raise a critical error, the judge tied it to an entry in the question's answer key, and that question's answer key has status `verified`. Anything else is shown as a possible error and never caps. Seed questions ship as `draft`; the owner sets `verified` after reviewing the key in `config/questions.json`. Follow-up questions written by the interviewer have no answer key, so their errors are always provisional until source-grounded judging arrives (milestone 2b).
- Transcript corrections create a new transcript revision. The recording, the ASR transcript and the metric run are never modified; an evaluation records which revision it judged.
- If one judge fails, the other's results are kept, the failure is stated in the report, and the overall score is usually withheld by the coverage rule. If no judge returns usable output, the run fails and the answer stays ready to evaluate again.
- Mock mode uses deterministic sample responses (`app/agents/fixtures.py`) that quote real transcript text so the loop runs end to end. Runs are stored with `is_fixture=true`, the report says "sample data", and no usage is reserved because no model was called.
- JSON schemas sent to the SDK have `$ref`s inlined so validation does not depend on reference resolution.

## Why
Spec sections 6 and 7 require that models never decide totals, that unsupported claims never move a score, and that fluent delivery never hides a wrong answer. Verifying evidence in code is the only way to enforce that regardless of what a model returns, including when a transcript contains instructions aimed at the judge.

## Consequences
- A judge that paraphrases instead of quoting loses its score for that criterion. The prompts ask for short verbatim quotes; watch the "rejected evidence" count in reports.
- Until answer keys are reviewed, no score is capped. This is deliberate: a cap must rest on a key a person has checked.
- Usage per answer is three model calls (two judges, one coach). Budgets per role are in settings (`role_budgets_usd`).
