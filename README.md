# ArticulAIte

**Practise saying it out loud, and see exactly how to say it better.**

ArticulAIte is a local, voice-first practice studio for interviews, technical explanations, leadership scenarios, executive briefings and presentations. You answer out loud; the app measures how you spoke, judges what you said against versioned rubrics, and shows exactly why an answer is weak and how to improve it. It is inspired by speech-coaching tools such as Yoodli but has its own design, and it runs on your computer.

What makes it different:

- **Evidence, not vibes.** Delivery is measured locally from your audio (pace, pauses, fillers). Content is scored by separate judges, and every score must cite a quote, a metric or a source that the app verifies.
- **Fluent but wrong is never strong.** Communication and technical correctness are scored separately; a confirmed critical technical error caps the overall score.
- **Missing evidence is null, not zero.** Coverage is shown next to every score.
- **Comparable progress.** Rubrics, prompts and models are versioned, and trends only compare like with like.
- **Your topics.** Add the subjects you care about and write your own questions; they join the labs, interview plans and progress.
- **Your choice of model.** The [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) on your Claude plan, the Claude API, or any OpenAI-compatible API, including local models through Ollama or LM Studio.
- **Local first.** Audio and speech recognition stay on your machine; only bounded text goes to the model you chose.

> **Status:** everything works end to end in mock mode and is covered by automated tests (backend, frontend, security and browser tests). Real speech recognition, a real microphone and real model judges have had little or no testing yet, and the rubrics, answer keys and calibration ranges are drafts. Feedback and pull requests are welcome. See [docs/BUILD_STATUS.md](docs/BUILD_STATUS.md).

## How it runs

- A FastAPI backend on `127.0.0.1` and a React UI, in one local process pair. Single user: do not host it for other people.
- SQLite (WAL) for all app data; audio files stored by opaque ID.
- Every model call goes through one gateway with no tools: one system prompt, one user message, structured JSON output only, checked against its schema before anything is stored.

## Requirements

- macOS on Apple Silicon or Linux (Windows is untested)
- [uv](https://docs.astral.sh/uv/) and Python 3.11+
- Node.js 22+
- ffmpeg (`brew install ffmpeg` or your package manager)
- For real feedback, one of: a Claude plan (Pro, Max or higher), a Claude API key, an OpenAI-compatible API key, or a local model server. Not needed for mock mode.

## Quick start

```bash
git clone https://github.com/msrisrujan/ArticulAIte
cd ArticulAIte
make setup      # install locked dependencies and create the database
make models     # one-time download of the local speech-to-text model (about 500 MB)
make voices     # optional, one-time: a natural voice for reading questions (about 350 MB)
make doctor     # readiness checks
make dev        # backend on 127.0.0.1:8765, UI on http://127.0.0.1:5173
```

For everyday use, `make start` does all of the above that is needed (installs what is missing, updates the database, builds the UI when it changed) and opens the app at http://127.0.0.1:8765 on one port. On a Mac you can also double-click **Start ArticulAIte.command** in Finder. Stop it with Control+C in its Terminal window. If `make dev` or `make start` says a port is already in use, an earlier copy is still running in another Terminal window.

Out of the box the app runs in **mock mode**: no model calls, and feedback is clearly labelled sample data. Transcription and delivery measurements are real in both modes because they run on your machine.

## Choosing a model

Copy `.env.example` to `backend/.env` and set `ARTICULAITE_GATEWAY_MODE`. Restart the app after a change; **Settings** then shows where model calls go. See [ADR 0012](docs/ADR/0012-model-providers.md) for the details.

**Claude Agent SDK on your Claude plan** (no key; practice counts toward your plan's usage limits):

```bash
make signin                                   # Anthropic's own sign-in flow
echo "ARTICULAITE_GATEWAY_MODE=sdk" >> backend/.env
make doctor                                   # claude_sign_in should say "Signed in with your Claude plan"
make spike                                    # optional one-time check of the SDK lockdown (~7 small calls)
```

**The Claude API** (billed to your Anthropic Console account):

```bash
# backend/.env
ARTICULAITE_GATEWAY_MODE=api
ARTICULAITE_API_PROVIDER=anthropic
ARTICULAITE_API_MODEL=claude-opus-5-5
ARTICULAITE_API_KEY=...          # or set ANTHROPIC_API_KEY, or sign in with `ant auth login`
```

**OpenAI or any OpenAI-compatible API** (OpenRouter, Groq, Together, vLLM, ...):

```bash
# backend/.env
ARTICULAITE_GATEWAY_MODE=api
ARTICULAITE_API_PROVIDER=openai_compatible
ARTICULAITE_API_BASE_URL=https://openrouter.ai/api/v1   # leave empty for OpenAI itself
ARTICULAITE_API_MODEL=your-model-name
ARTICULAITE_API_KEY=...
```

**A local model** with Ollama or LM Studio (nothing leaves your computer, no key):

```bash
# backend/.env
ARTICULAITE_GATEWAY_MODE=api
ARTICULAITE_API_PROVIDER=openai_compatible
ARTICULAITE_API_BASE_URL=http://127.0.0.1:11434/v1      # Ollama; LM Studio is http://127.0.0.1:1234/v1
ARTICULAITE_API_MODEL=qwen3:14b                         # any model you have pulled
```

The judges need a model that follows a JSON schema reliably; small local models may fail more often, and a failed call is shown as such, never scored. If a server rejects JSON schemas, set `ARTICULAITE_API_STRUCTURED_OUTPUT=json_object`. To make the usage caps count real money with an API, set `ARTICULAITE_API_INPUT_USD_PER_MTOK` and `ARTICULAITE_API_OUTPUT_USD_PER_MTOK` to your model's prices. Your key stays in `backend/.env` (ignored by git): the app never stores it in its database, logs it, or shows it in the browser.

## Your topics

Open **Your topics** to add what you want to practise: a topic name, whether it is technical, leadership or behavioral, optional notes for yourself, and other words a job description might use for it. Then write questions for it: the kind of question (deep dive, teach-back, system design, impromptu, leadership scenario, behavioral or executive briefing), the question itself, and what a strong answer covers, one point per line, with common mistakes if you like. Your questions appear in the Technical lab and Executive gym, in the practice setup's topic list, in interview plans built from a job description that mentions the topic, and on Progress. The judges use your points to assess an answer; because nobody has reviewed them, they guide the score but never cap it. Removing a topic or question keeps the feedback on earlier answers. See [ADR 0013](docs/ADR/0013-your-topics.md).

The app also ships a small, generic starter set of questions in `config/questions.json`.

## Practising

1. Open **Practice** and pick a mode:
   - **Technical deep dive**: implementation, failure modes and trade-offs on a topic you choose.
   - **Technical teach-back**: explain a concept with an example, its limits and how it is used.
   - **System design defense**: requirements, a design, its trade-offs, failure and recovery.
   - **Impromptu articulation**: take a clear position in 30, 60 or 90 seconds.
   - **Leadership scenario**: decisions, stakeholders, people and business impact.
   - **Behavioral interview**: specific past situations and what you learned.
   - **Executive briefing**: bottom line first, options, risk and the decision you need, in a stated time.
   - **Presentation rehearsal**: your own talk, judged against the purpose and audience you give.
   - **Full mock interview**: a mixed interview with follow-ups and no feedback until you finish.

   Most modes let you choose who interviews you (for example a principal engineer, a CFO or a sceptical peer). Interviewers are roles, never real people.
2. Choose when you want feedback: after each answer, or all at once when you finish the session. While feedback is held, nothing is judged and no score is shown.
3. Answer by recording in the browser (press **R** to start and stop), uploading an audio or video file, or typing. Typed answers are not assessed for delivery. **Read question aloud** uses the natural voice once you have run `make voices` (pick one of 13 voices in Settings, Question playback), otherwise your browser's voices; the microphone waits until the question has finished.
4. The app transcribes locally, measures pace, pauses, fillers and pitch variation, then two independent judges assess the answer. Every score links to a quote you can play back or a measurement; anything the app cannot verify is discarded. Once you have three earlier spoken answers, each measurement also shows **your usual** value (the middle value of your own recent answers). Delivery is compared with you, never with other people.
5. Correct the transcript if the recognizer misheard you and evaluate again. Corrections never change the recording or the measurements.
6. Answer the same question again to see what changed. A change is shown only between attempts judged the same way (same rubric version, both spoken or both typed).
7. Pause, skip a question or finish at any time. A session in progress survives a reload or restart and is listed on **Today**.

**Hands-free conversation.** Turn on **Hands-free** in a session (or in Settings) and the practice runs like a conversation: each question is read aloud, the microphone opens by itself, and your answer ends when you pause (6 seconds by default; set anything from 2 to 15 seconds with the slider in Settings or next to **Hands-free** in a session). With feedback held for the end, the next question or follow-up comes straight away; with feedback after each answer, you read it and press **Continue the conversation**. Press **I'm done** (or **R**) to end an answer early, or **Cancel recording** to throw it away. If nothing is heard for 15 seconds, nothing is saved and you can listen again. A long thinking pause can end an answer early, so pick a longer pause if you think aloud slowly. Nothing new leaves your computer: listening and pause detection run in the browser.

**Articulation trainer** is for saying any one thing better. Pick a surprise prompt or type your own (a question you expect, an update you have to give), choose an answer structure such as point, reason, example, point, and answer it in several rounds, with the same time each round or less each time. After each round the app suggests one thing to change next (for example "Commit to your words: round 1 had 6 weak words"), you try again, and it checks whether the change happened. Fillers, pace and time come from the recording; weak words, repeated sentence openers and long sentences are counted in the transcript on your computer and never sent anywhere.

**Interview lab** turns a pasted job description into an interview plan. Each requirement is shown with the line it was quoted from, the plan says which ones the interview will cover and who asks, and coverage fills in as you practise. When you finish an interview from the plan, you get the readiness gaps: requirements not yet shown with a real score of 70 or more. The mapping uses a built-in keyword list and stays on your machine; with a model turned on you can also ask the model to read the text.

**Technical lab** and **Executive gym** list every seed question by topic so you can practise a specific one. **Presentation studio** is the quickest way into a rehearsal.

**Today** opens with a daily plan: 45 minutes by default (impromptu, technical teach-back, leadership, interview, and one repeat of your weakest recent answer), scaled to the time you have. Every item says why it was chosen and how much evidence is behind that reason. The plan is made by fixed rules from your real results, not by a model. With no real results yet, the plan is the **baseline check**: three short answers that later answers are compared with. You can set **goals** on a topic or a whole area; a goal raises that topic in the plan and counts as reached when your latest scored answer on each of its topics is 70 or more.

**Knowledge base** holds your own notes and reference documents (text, Markdown, PDF or Word). The app keeps only the text it reads from a file, on your machine, and shows it to you part by part. Nothing is searchable or used until you approve it. After that, when you give a technical answer, the app picks a few short excerpts and the judge checks your claims against them: each claim is shown as supported, contradicted or not verified, with a link to the passage. A claim that nothing settles stays "not verified", which is not a mark against you. Your own notes never lower a score; a source you mark as reference material can, when the app finds the quoted passage in it. If you delete a source, the feedback that cited it stays readable but stops counting until you score that answer again.

**Progress** shows trends, and only compares answers that can fairly be compared: the same kind of question, written for the same role level, judged with the same rubric version, all spoken or all typed. A trend line appears once three such answers exist. If the judge model or its instructions changed along the way, the chart marks where. Results from mock mode are sample data: they are shown only when you ask for them and are never mixed with real results.

**Profile and stories** holds what you type about yourself: facts (each a draft until you confirm it) and stories in situation, task, action, result form. The app never fills in a fact, a result or a number. If you turn on sharing, your confirmed facts are sent to the model with behavioral, leadership, briefing and presentation answers so coaching can refer to them; any figure in coaching that you never gave is replaced with `[your figure]`.

**History** lists past sessions with search and filters. A session report can be exported as Markdown or JSON. You can delete a single recording (the transcript and feedback stay), a whole session, or everything, each after an explicit confirmation. **Settings** holds the usage guards, the speech model, playback preferences and an optional rule that deletes recordings after a number of days.

**Scoring history and disputes.** Under every scored answer, the scoring history lists each time it was scored. **Score again** adds a new result, with the rubric version in use or an older one; it never replaces an earlier result. **Dispute this result** lets you say what the judge missed (for one criterion or the overall result). The answer is scored again with the same rubric version, your note is given to the judges as your claim (not as evidence), and you see whether anything changed. Up to 3 disputes per answer.

**Rubric studio** shows every rubric and version: what each criterion looks for, its weight, the evidence it needs and what each score from 0 to 10 means. A published version never changes. To change one, make an editable copy, edit it (the weights are checked as you type, and must add up to 100), save it and publish it after a confirmation. From then on new answers use it; older results keep the version they were scored with. A rubric can also weigh criteria differently for a role level such as director. **Calibration** runs 22 built-in sample answers, each with expected scores, through the judges several times and shows how steady and how close the scores are. In mock mode its numbers are sample data; with real judges it shows the number of model calls and asks first. The expected scores are drafts until you review them.

**Role level.** When some questions have wording for another role level (a few draft *director* versions today), the practice setup offers that level. The level is part of what makes two answers comparable.

**Backups and maintenance** are in **Settings**: make a backup (optionally with recordings) into a folder on this computer, see usage by day and by role, clean up leftover files, and read the activity log (ids, versions and counts only, never what you said). Restoring is done in Terminal so it can never overwrite the data you are using:

```bash
make restore ARGS="--from <backup folder> --to ~/articulaite-restored"
ARTICULAITE_DATA_DIR=~/articulaite-restored make start
```

Settings shows both commands with your newest backup filled in. Deleting all practice data keeps your backups.

Starter questions and their answer keys live in `config/questions.json`. A technical error only caps a score when the question's key has `"status": "verified"`, so review a key before switching it from `draft` ([ADR 0004](docs/ADR/0004-evaluation-pipeline.md)).

After updating the app with `git pull`, run `make setup` again. It installs any new dependencies and updates the database; your sessions and recordings are kept.

To turn on real feedback, see [Choosing a model](#choosing-a-model).

## Commands

| Command | What it does |
| --- | --- |
| `make setup` | Install locked Python and Node dependencies, migrate the database |
| `make migrate` | Update the database after pulling a new version (also part of `make setup`) |
| `make start` | Everyday start: install what is missing, update the database, build the UI, open the app on one port |
| `make dev` | Run backend and UI together (for development) |
| `make models` | Download the local speech-to-text model once |
| `make voices` | Download the natural question voice once (Kokoro, about 350 MB; chosen in Settings, Question playback) |
| `make doctor` | Print readiness checks |
| `make test` | Backend and frontend tests (never call a model) |
| `make e2e` | Browser tests of the whole flow in mock mode (never call a model). Run `make e2e-setup` once first to download the test browsers |
| `make lint` / `make typecheck` | Ruff, mypy and TypeScript checks |
| `make build` | Production UI build |
| `make api-types` | Regenerate the UI's API types from the backend's OpenAPI document |
| `make backup` | Consistent backup folder with a manifest (`ARGS=--include-media` adds audio) |
| `make restore` | Restore a backup into a new, empty data folder (`ARGS="--from <backup> --to <folder>"`) |
| `make security-test` | The security regression tests only |
| `make signin` | Sign in to your Claude plan with the bundled Claude Code (SDK mode) |
| `make spike` | Live SDK lockdown check on your plan |
| `make purge-sdk-sessions` | Delete SDK transcripts written by this app (only those) |
| `make live-test` | Opt-in live check of the judges, coach, interviewer and source-grounded judging (about 7 model calls with the model you set up) |

## Repository layout

```text
backend/app/        FastAPI app: settings, api, db, agents (gateway, schemas, prompts), audio, domain
                    (scoring, evidence, claims, blueprint, progress, planner, delivery, state), knowledge
                    (extract, chunking, index, retrieve), modes, services (practice, pipeline, evaluation,
                    events, library, knowledge, progress, retention), jobs, usage, rubrics
backend/migrations/ Alembic migrations (SQLite)
frontend/src/       React + Vite + TypeScript UI
frontend/e2e/       Playwright browser tests (mock mode)
config/rubrics.json Seed rubrics (drafts for review)
config/questions.json Starter questions and answer keys (drafts for review)
config/taxonomy.json Topic catalog: domains, topics and the keywords used to map job descriptions
scripts/            doctor, backup, restore, start, SDK spike
tests/              unit and integration tests, and a small synthetic speech clip
docs/               product spec, implementation plan, build status, ADRs
```

## Privacy and cost

- The backend binds to `127.0.0.1` only, checks the Host header, and requires a per-install token on every mutating request.
- Audio, full documents and your resume are never sent to the model by default; only selected transcript text, numeric acoustic features and approved excerpts are.
- An imported document stays on your machine as extracted text; the file itself is not kept. Nothing from it is sent anywhere until you approve it. After that, at most 6 short excerpts (4,500 characters in total) can be sent with a technical answer to the judge that checks it. The app never opens a link you record for a source.
- Your usual delivery values (a few numbers) are sent with the measurements of a spoken answer to the judge that assesses delivery.
- A pasted job description stays on your machine unless you tick "Also ask the model to read the job description" for that plan. With the tick, the model reads the text once to map it, and the line a requirement was quoted from can be sent again when the interviewer has to write a question for it. The target role you typed is sent with such a question either way.
- Profile facts stay on your machine unless you turn on "Let the coach use my confirmed facts", and then only confirmed ones are sent.
- Usage caps (default $2 per session, $10 per day, measured with the SDK's cost estimate or your API prices) keep practice from using up your plan's usage window or your API budget. They are usage guards, not bills, and you can change them in Settings.
- Questions are read aloud by a natural voice made on your computer (after `make voices`) or by your browser's own voices; no text or audio is sent anywhere for that. Spoken questions are cached under hashed names in `data/voice-cache` and removed by **Clean up leftover files**.
- Deleting a recording or a session removes its files from disk. Exports contain your answers and feedback, so treat an exported file as private.
- A dispute note is sent with the answer when it is scored again. Rubric wording you edit is sent once you publish it and it is used. A calibration run with real judges sends only the built-in sample answers.
- Questions you write in Your topics are sent like built-in questions when you practise them; your notes on a topic are never sent.
- In SDK mode, the Claude Agent SDK writes a transcript of each model call to your Claude folder (`~/.claude/projects/`), as Claude Code does. The app cannot stop that; it deletes the ones from its own calls when you use **Clean up leftover files** or `make purge-sdk-sessions`, and leaves every other Claude Code session alone. Anthropic keeps what was sent under your plan's terms, and the app cannot delete it there.
- Local processing does not mean all processing is offline: model inference goes to the provider you chose, under its terms, unless you run a local model.

## Contributing

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Please report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Documentation

- [Product spec](docs/PRODUCT_SPEC.md)
- [Implementation plan](docs/IMPLEMENTATION_PLAN.md)
- [Build status](docs/BUILD_STATUS.md)
- [Architecture decisions](docs/ADR/)

This is a personal coaching tool, not a validated assessment or hiring instrument.

## License

[MIT](LICENSE). ArticulAIte is an independent project and is not affiliated with Anthropic, OpenAI or Yoodli.
