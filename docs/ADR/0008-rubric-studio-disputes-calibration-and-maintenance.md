# ADR 0008: Rubric studio, scoring history and disputes, calibration, backups, packaging and role levels

Date: 2026-12-10 · Status: accepted (built in milestone 3; every item is the builder's choice and is for the owner to review)

## Decision

### Rubric versions
- The rubrics in `config/rubrics.json` are seeds and are never edited by the app. Every version the studio makes is a new row; a published version is never edited, withdrawn or deleted.
- A draft is a copy of any stored version. There is at most one open draft per rubric (409 `draft_exists` names it). Its version number is the highest stored version with the patch number raised by one.
- A draft's id, practice modes and scope are fixed by the version it was copied from. Its name, notes, critical error cap, criteria (up to 20) and role-level weights can be edited.
- A draft is saved as a whole together with the hash it was loaded with. If the draft changed in between (another tab), the save is refused with 409 `draft_changed`, so nothing is silently overwritten.
- A draft may be saved while it breaks the publish rules; what still stops it comes back as `problems`. Publishing needs `confirm: true`, the same hash, and no problems (422 `rubric_invalid` otherwise). Rules: weights add up to 100 (and per role level), unique criterion ids, every anchor 0/2/4/6/8/10 written, at least one evidence kind the app can check, at least one required criterion, at least one criterion for typed answers, a critical error cap only with a criterion that can raise one, and that only on the domain judge.
- Publishing changes the version used for new answers in one step for the whole app. Every stored result keeps the version it was scored with, so older reports do not change.
- The screen checks weights as you type; the server's checks are the ones that count.

### Scoring history and disputes
- Every scoring is a new evaluation run with a `trigger`: `first`, `again`, `rubric` (another stored version, a draft included) or `dispute`. Earlier runs are kept exactly as they were. The newest finished run is the one shown and counted in progress.
- A dispute questions one result, overall or one criterion, with a note of 10 to 1,000 characters. At most 3 per answer. The answer is scored again with the same rubric version; the note goes once, as data in the payload's `dispute` field, only to the judge that owns the questioned criterion (all judges for an overall dispute), with a fixed instruction that it is the user's claim and not evidence. The judge's version is recorded as `<judge>+dispute-1`.
- The outcome records before and after (overall and the criterion) and whether anything changed. A failed dispute can be tried again; it does not count twice.
- Nothing here answers while a session holds its feedback.

### Activity log
- An `audit_event` table records changes: rubric drafts and publishing, scoring again, disputes, calibration, backups, cleanup, deletion and settings. It stores ids, versions, counts and statuses only, never text the user typed or said, never model output. It is kept when practice data is deleted.

### Calibration
- 22 synthetic cases in `config/calibration.json`, each with expected criterion ranges or statuses, whether a critical error is expected and whether the answer must not pass. The expected values are drafts until a person reviews them.
- A run repeats each case 1 to 5 times through the real pipeline (judges, evidence checks, claim checks, coach where a case asks) without storing any user data. In mock mode the numbers are sample data and are labelled so. With real judges the run needs `confirm_real_calls`, and the screen shows the number of model calls first (about 43 per pass over all cases). One run at a time; it can be stopped after the pass in progress.
- Measures: judge replies in the required format, evidence the app could find, figures the coach made up, wrong answers that passed, median and largest distance from the expected score, median and largest spread across repeats, agreement on critical errors. Targets come from spec section 11.

### Backups, restore and cleanup
- A backup is made only on request, as a new folder under the data folder's `backups/` with a SQLite online-backup copy of the database, optionally the recordings, and a manifest of every file with its size and SHA-256.
- Restoring is a Terminal command (`make restore`) on purpose. It only restores into a new or empty folder, checks every file against the manifest and refuses paths that leave the backup folder. The running app's data is never overwritten from the browser.
- Cleanup deletes recording files no row refers to and the SDK's transcripts of this app's own model calls (those the app recorded as its own), nothing else.
- Deleting all practice data keeps settings, the usage log, the activity log and backups.

### Packaging
- `make start` (and `Start ArticulAIte.command` for Finder) installs what is missing, applies migrations, builds the UI when its sources changed, and serves the built UI from the backend on one port. `ARTICULAITE_SERVE_UI` turns that on. Unknown screen addresses get `index.html`; missing assets are 404.
- Every response carries `nosniff`, `referrer-policy: no-referrer`, `x-frame-options: DENY` and `cross-origin-resource-policy: same-origin`; API responses are `no-store`; pages carry a strict Content Security Policy (`script-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'` and so on).
- The access log is off: request addresses can hold search text.

### Role levels
- A session can name a role level. A question may have draft wording for other levels (`role_variants`); a rubric may have its own weights for a level (`role_weights`). The level whose wording was asked is stored on the turn, and the level whose weights were used is stored with the run.
- Comparisons and trends treat a different wording level or different weights as not comparable (the rubric version label includes the weights level).

### Security regression suite
- `make security-test` runs the tests marked `security`: hostile transcripts and documents stay data, agents have no tools and no MCP, host/origin/token guards on every route, hostile ids on every route with an id, path traversal, huge and disguised uploads, links never fetched, no request text in ffmpeg arguments, nothing typed reaches the logs, live events or the activity log, the export escapes markup, replayed and stale requests are refused.

## Consequences
- More versions and runs are kept, so the database grows with every scoring again. That is the price of never changing a stored result.
- A dispute can only re-ask the judges; it cannot change a score by itself, and evidence checks still apply to the new judgment.
- Calibration with real judges has not been run. Until it has, and a person has reviewed the expected ranges, its targets are not evidence that the judges are good enough.
- Restore needs the Terminal. That is deliberate, and the Settings page gives the exact commands.
