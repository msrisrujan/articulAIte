# Contributing to ArticulAIte

Thanks for helping. ArticulAIte is a local, single-user practice app: your recordings, transcripts and notes stay on your computer, and only the text needed for feedback goes to the model provider you choose. Please keep it that way.

## Getting set up

```bash
make setup      # Python and Node dependencies, database
make test       # backend + frontend tests, no model calls
make lint
make typecheck
make e2e ARGS=--project=chromium   # browser tests (mock model, sample speech)
```

All default tests use the mock gateway and never call a model. Tests that call a real model (`make spike`, `make live-test`) spend your own usage; run them only on purpose.

## Ground rules

The full list is in `CLAUDE.md`. The ones that matter most for a pull request:

- Every model call goes through `backend/app/agents/gateway`, and models get no tools.
- Scores, coverage, progress and plans are plain application code. A model only gives criterion judgments, and a judgment counts only after the app checks its evidence.
- Never log transcripts, prompts, model output or API keys. Never put secrets in the frontend.
- Anything new that is sent to a model must also be listed under "What leaves this computer" in Settings, in the same change.
- New tables or columns need an Alembic migration and a migration test.
- A UI change that adds or changes a user flow needs a browser test in `frontend/e2e/`. Keep the UI accessible: labelled controls, keyboard reachable, nothing shown by colour alone.
- Bigger design decisions get a short ADR in `docs/ADR/`.

## Questions and starter content

`config/questions.json` holds a small generic starter set. Add questions that are useful to many people; put anything specific to your own job in "Your topics" inside the app instead. Answer keys stay `draft` until someone checks them against a reliable source.

## Pull requests

Keep a pull request to one change, describe what you ran to check it, and make sure `make test`, `make lint` and `make typecheck` pass.
