# Security policy

ArticulAIte runs on your own computer and listens only on `127.0.0.1`. It stores recordings, transcripts and notes in a local SQLite database and data folder.

## What leaves your computer

Only what Settings lists under "What leaves this computer": the text sent to the model provider you configured (the Claude Agent SDK with your Claude sign-in, the Anthropic API, or an OpenAI-compatible API, which can be a local server). The app never reads or stores Claude sign-in credentials. An API key is read from your environment or `.env` file, kept in memory and never logged, stored in the database or shown in the UI.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting on this repository (Security tab, "Report a vulnerability"). Include what you found, how to reproduce it and which version or commit you used. We aim to reply within a week.

Security regression tests live under `tests/security` and run with `make security-test`.
