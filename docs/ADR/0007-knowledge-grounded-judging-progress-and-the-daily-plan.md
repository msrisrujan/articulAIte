# ADR 0007: Knowledge base, source-grounded judging, progress, baseline and the daily plan

Date: 2026-12-10 · Status: accepted (built in milestone 2b; every item is the builder's choice and is for the owner to review)

## Decision

### Sources
- A source is the text the app could read from a file or from pasted text. Only that text is kept, in the local database; the uploaded file is not stored. Types: plain text, Markdown, PDF and Word (`.docx`). The type is decided from the content first and the file name second.
- Limits, all enforced before or during parsing: 10 MB per upload, 1,500,000 characters of extracted text, 400 PDF pages, 2,000 entries and 60 MB uncompressed inside a Word file, 400,000 characters for pasted text, 45 seconds to parse. Refused outright: macro-enabled Word files, XML with a DTD or entities, encrypted PDFs, anything that is not text where text is expected. A scanned PDF is stored as "no text found" with a note that the app has no OCR.
- Text is cut into parts of about 900 characters (1,400 at most). A part never crosses a page or a heading, and it keeps its page, heading and character offsets so feedback can point at the exact place.
- A link, author and date can be recorded. The link is shown and never fetched by the app; it must start with `http://` or `https://`.
- The same text cannot be imported twice (SHA-256 of the extracted text).

### Approval is consent
- A new source is waiting for review. It is not searchable and nothing from it reaches a model. Approving it does two things, and the page says both: it enters the search index, and bounded excerpts may be sent to the domain judge.
- Withdrawing approval removes it from the index at once. The index (`source_chunk_fts`, SQLite FTS5) only ever contains approved sources, and can be rebuilt from them on the Knowledge base page.
- Every source is either `user_notes` (the default) or `authoritative` (reference documentation). The difference matters below.
- Settings lists, under "What leaves this computer", every kind of data that can be sent to Claude and the choice that turns each one on. This milestone adds two entries: excerpts of approved sources with their titles, and the usual delivery values.

### Retrieval is application code
- The application chooses the excerpts. No model searches, and no agent gets a search tool. For each technical answer it builds search terms from the question, its objectives, its topic names and key points, plus terms from the answer, and takes at most 6 parts: up to 4 found from the question, the rest from the answer. Each excerpt is cut to 900 characters and the total to 4,500. Authoritative sources rank 1.25 times higher. Search terms are plain words; nothing the user or a document writes becomes query syntax.
- Only the domain judge receives excerpts, each with a reference (`S1`, `S2`, ...), title and category, inside one JSON field. The judge prompt says they are data. The articulation judge, the presentation judge, the interviewer and the coach never receive source text.
- The report lists which excerpts were sent (source, part, place), not their text.

### Claim checks
- The domain judge lists up to 6 material claims with a verdict: supported, contradicted or unverified. The application keeps at most 8 and checks each one:
  - the claim's quote must be in the transcript, or the claim is dropped;
  - `supported` and `contradicted` need a basis the application can find: either a quote of at least four words that appears word for word in the excerpt the judge named, or an entry of the question's answer key;
  - a verdict without such a basis is recorded as `unverified`, and the report says what the judge wanted to say and why it was not accepted.
- "Unverified" is not a mark against the answer. It means nothing the app holds settles the claim.

### What may lower a score
- A critical technical error caps the overall score (ADR 0004) only when it is grounded. Grounded means one of two things: the question's answer key has been reviewed (`verified`), or the error rests on a verified quote from an `authoritative` source.
- The user's own notes can support or contradict a claim in the claim list, but they never cap a score. The judge's opinion alone never caps a score. A quote the judge made up grounds nothing.

### Deleting a source
- Deleting needs confirmation and removes the text, its parts and its index rows. Feedback that cited the source is not deleted; it is marked `source_deleted`. Marked feedback stays readable, says why it no longer counts, and is left out of progress, the daily plan and interview readiness until the answer is scored again (a new run; the latest completed run decides).
- The user can choose to keep counting that feedback when deleting. Then nothing is marked.

### Progress
- Two answers are comparable when they share five things: the kind of question, the role level the question was written for, the rubric and its version, and how the answer was given (spoken or typed). A trend line joins comparable answers only. A question the interviewer wrote during an interview from a plan takes that plan's role level.
- A line is read as a trend only from 3 scored answers. Below that the answers are shown as a table and the page says how many are missing. A withheld overall score is counted and is never a point.
- The judge can change inside a line: another model, or new judge instructions. The line is kept, because the question type and rubric are the same, and the first answer after the change is marked on the chart, in the table and in words. The baseline comparison and the criterion averages say so too. The coach is not a judge: a new coach model changes no score and is not marked.
- Real and sample results are never mixed. Sample results (mock mode, or the test speech provider) are shown only when asked for and are labelled. With no real results the dashboard is empty and says so.
- Criterion averages are shown with the number of answers behind them. A criterion scored 4 or less at least twice in comparable answers is a recurring gap. Scores on one topic can come from different rubrics, so a topic shows its latest and best score and no average.
- Filters: period (7, 30, 90 days or all time) and kind of question.

### Baseline
- The baseline check is three fixed seed questions (technical teach-back, leadership scenario, executive briefing), no follow-ups, feedback at the end. It is a hidden mode: it cannot be started as a normal session.
- A baseline answer is compared only with later comparable answers. Until there are any, the page says "none yet" and shows no change.

### Goals
- A goal points at a topic or a whole area of the catalog and has a priority from 1 to 5, an optional note and an optional date. The note is the user's own and is never sent to a model.
- A goal raises its topics in the daily plan. It never changes a score.
- Where a goal stands is measured on real results only. A topic is reached when its latest scored answer is 70 or more (the same line interview readiness uses). An area is reached when every topic the question bank can give you, plus any other topic of that area you have practised, is reached. The latest answer decides, so a goal can go back to "in progress". A reached goal keeps its place in the plan until the user lowers or deletes it.

### Daily plan
- The plan is pure code. No model plans anything.
- 45 minutes by default: impromptu 5, technical teach-back 15, leadership 10, interview 10, corrective repetition 5. The mix is scaled to 15 to 120 minutes and the minutes always add up.
- Inside a block the question is chosen by a readable rule: a low latest score on the topic, a goal and its priority, a gap seen more than once, how long ago the topic was practised, an open gap in the latest interview plan, and closeness to the usual difficulty. A question answered today is pushed down.
- At most 2 topics never practised before are added in one day. Topics under a goal or an open interview gap do not count towards that, and a block whose questions are all on new topics still gets one.
- When a question was last answered 3 or more days ago and not since, the weakest such question becomes the day's spaced review, in place of the block that draws on the same kind of question.
- The corrective block repeats the question with the lowest recent score (below 80, in the last 30 days). When there is none, the plan says so and gives those minutes to the technical block.
- Every item states why it was chosen, the evidence (answers, scored answers, latest score) and how much to trust it (none, low under 3 scored answers, ok).
- Only real results are used. With none, the plan is the baseline check and nothing else; once the baseline is finished the rest of the day is planned automatically.
- Building the plan again keeps every item already started or finished and plans the remaining blocks for the minutes given.

### Your usual delivery values
- The spec asks for pitch variation to be read against a personal baseline rather than gender norms. The app has no population table of any kind. For pace, articulation rate, pause ratio, filler rate and pitch variation it shows "your usual": the median over your own earlier spoken answers, the 20 most recent at most.
- A usual value exists only when at least 3 earlier answers have that measure. Left out: answers in a session that is still holding its feedback, measurements flagged as low evidence, measurements from another version of the metric algorithm, and answers of the other kind (sample speech is never mixed with real speech). An answer is never part of its own usual, and an earlier answer is never compared with later ones.
- Loudness has no usual value. It depends on the microphone and the room more than on the speaker.
- The articulation judge receives the usual value next to each measurement and is told to read delivery against it and never against a population, age or gender norm (`articulation-judge-3`). A difference from usual is an observation, not an error.
- The value shown on the page is computed when the page is read, from the same rule the judge's value was computed with.

### Charts
- One comparable set per chart, so one colour and no legend. The vertical axis is fixed at 0 to 100. The horizontal axis is answers in order, not dates, so uneven gaps between practice days do not bend the line.
- The value under the pointer or keyboard focus is shown in a line of text above the plot, never in a box over the data. The chart can be read with the arrow keys, and every value is also in a table next to it.
- The line colour was checked against both themes with the design skill's validator: `#2f5d9b` on light, `#338ced` on dark (the app's dark accent was too light for a mark).

### Data
- Migration 0005 adds columns with `ALTER TABLE ... ADD COLUMN` only (see ADR 0006): source details, the mark on feedback whose source was deleted, and daily plan details. The tables themselves have existed since schema 0001.
- "Delete all practice data" also removes sources, their index, goals and daily plans.

## Not built
- OCR for scanned PDFs, PowerPoint text, and importing from a web address. The spec marks all three optional or later; a web import would need its own protections against fetching private addresses.
- Search tools for agents (the spec's optional in-process MCP). Agents have no tools at all (ADR 0003), and application-side retrieval needs none.
- Per-session source packs. Every approved source is in scope for every technical answer.
- A model-written learning plan. The planner role exists in the settings and is unused.
- Source-grounded answer keys for the seed questions. All 49 keys are still conceptual drafts; grounding one needs the owner's reference documents and review.
- Trends for delivery measurements over time. "Your usual" is a single reference value per measure, not a chart.

## Consequences
- With no approved source and no reviewed answer key, nothing can cap a score: every critical error is shown as provisional. That is deliberate while the keys are drafts.
- Retrieval is word matching. A source that uses different words from the question and the answer will not be found, and the judge then has nothing to check against, so the claim stays unverified. It fails towards "unverified", not towards a wrong verdict.
- The four-word verbatim rule means a correct paraphrase by the judge is rejected. The report shows the downgrade so it can be seen.
- Marking a source `authoritative` is a decision with weight: a quote from it can lower a score. The page says so where the choice is made.
- Approved excerpts leave the machine inside domain judge requests. The Knowledge base page says this before approval.
- Adding role level to comparability changes nothing today, because all 49 seed questions are written for the senior level. It matters once questions for other levels, or interview plans with a level, exist.
- A judge change is labelled, not corrected for. Across a change, part of a rise or fall may come from the judge.
- The planner's weights are a first version chosen by reading, not by data. They live in one function (`app/domain/planner._priority`).
- "Your usual" follows the speaker slowly: one unusual answer does not move a median, and it takes several answers for a real change in habit to show.
