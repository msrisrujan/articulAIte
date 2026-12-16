# ADR 0005: Practice modes, feedback timing, live events and data lifecycle

Date: 2026-12-10 · Status: accepted (built in milestone 1b; owner review pending on the items marked "to review")

## Decision

### Modes
- All modes share one session state machine. A mode (`app/modes.py`) only says which seed questions it draws from, who asks them, whether follow-ups are offered, and when feedback is shown.
- The rubric belongs to the question, and each turn stores the rubric it was asked under (`turn.rubric_id`). A mock interview can therefore mix behavioral, technical and leadership questions and still judge each one against the right rubric.
- A full mock interview follows a fixed plan (behavioral, technical, leadership, technical) and alternates one seed question with one follow-up. If the interviewer cannot write a follow-up (outage, usage guard), the interview moves on to the next seed question instead of stopping.
- A question must be answered or explicitly skipped before the next one. A skip is final and is shown as "Skipped", never as a zero.
- At most two follow-ups in a row, so a session cannot drift away from its plan.

### Feedback timing
- A session shows feedback after each answer or holds it until the end. Mock interviews always hold it (spec 4: a realistic interview gives no feedback mid-way); other modes let the user choose, except impromptu, which is always immediate.
- While feedback is held, the API returns no scores, no report, no criterion judgments, no delivery measurements and no rubric objectives for that session, and evaluation requests are refused. Nothing is judged until the session is finished; finishing queues every answer for evaluation. Holding the model calls (not only hiding the result) keeps usage predictable and means a paused or abandoned interview costs nothing.

### Retakes and comparison (to review)
- The same question can be answered again, including after the session is finished. Every attempt is kept.
- A change between two attempts is shown only when they were judged the same way: same rubric id and version, both spoken or both typed, and both real or both sample data. Otherwise the table says "not comparable" and why. Measurements are shown as changes, never as better or worse.
- Seed questions are compared across sessions; follow-up questions only within their own turn, because their wording is unique.

### Live events
- Each session has an ordered event log (`session_event`). `GET /sessions/{id}/events` streams it as server-sent events and resumes from `Last-Event-ID`. Events carry ids, a type and a status only: no transcript text, question text, scores or model output. The UI refetches the session when an event arrives, and falls back to polling if the stream is unavailable.

### Deleting, exporting and retention
- Deleting a session, a recording or everything needs an explicit confirmation in the request (`?confirm=true`, or the phrase `DELETE ALL` for everything); the UI asks again before sending it.
- Deleting a recording removes the original and the normalized audio and keeps the transcript, measurements and feedback. The answer then says its recording was deleted and offers no playback.
- Deleting a session removes its turns, attempts, recordings, transcripts, measurements, evaluations, events and idempotency records. Usage records are kept (they hold no content) so the daily usage guard cannot be reset by deleting sessions.
- Files are removed after the database rows, inside the same operation, so a failure cannot leave rows pointing at missing files that still look playable.
- Recordings can be deleted automatically after a number of days (off by default). Only recordings are affected.
- Export is Markdown or JSON, built from stored reports. It contains no file paths, storage keys or tokens.

### Question playback (to review)
- Questions are read aloud by the browser's own speech voices (on a Mac these are the system voices). Nothing is synthesized on the server and no audio is sent anywhere. The microphone stays off until playback has ended, so the question is never recorded into the answer.

### Settings
- The usage guards, the speech model, playback preferences and recording retention are editable in the UI and stored in the `settings` table, laid over the environment defaults at startup. None of them is a secret. Sign-in is not a setting: it stays with Claude Code (ADR 0002).

### Test speech provider
- `ARTICULAITE_STT_PROVIDER=fixture` replaces the recognizer with a stand-in that returns fixed text. It exists so browser tests can run the whole recording path where the speech model is not installed. Any answer transcribed by it is stored as sample data (`is_fixture=true`) even if a real model judged it, the transcript says it is sample text, and `/health` reports a warning while it is active.

## Why
Spec section 4 asks for several modes over one loop, section 9 for like-with-like progress, section 11 for the user's control over their data, and section 15 for a browser-proven session flow. Holding feedback by not judging at all is the only version of "feedback at the end" that cannot leak a score through some other endpoint.

## Consequences
- Finishing a long mock interview queues up to three model calls per answer at once. With real judges this may reach the session usage guard; the guard is editable, and answers that were not judged stay ready to evaluate again. The real cost per answer is unknown until `make live-test` has run.
- Follow-up questions have no answer key, so technical errors on them are always provisional (ADR 0004).
- Browser voices differ between browsers and machines; a chosen voice that is missing falls back to the browser default.
- Session events add one small table that grows with use; it is deleted with its session.
