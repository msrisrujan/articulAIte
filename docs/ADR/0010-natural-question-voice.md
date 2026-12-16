# ADR 0010: A natural question voice made on this computer

Date: 2026-12-10 · Status: accepted (the owner found the browser's read-aloud robotic and chose a local neural voice over Mac Premium voices or a cloud voice service; the details are the builder's choice and are for the owner to review)

## Context
Questions were read with the browser's speech voices (ADR 0005). On the Mac these sound flat next to modern voice agents. The owner chose a local open model so that nothing new leaves the computer and no new account or key is needed.

## Decision
- The voice is **Kokoro v1.0** (82M parameters, Apache-2.0), run with ONNX Runtime through `kokoro-onnx` 0.6.1. Thirteen English voices are offered (American and British); the default is "Heart".
- `make voices` downloads the two model files (about 350 MB) once from the kokoro-onnx project's GitHub release into `data/models/kokoro`. Each file is checked against a SHA-256 written in `app/audio/voice.py` and only takes its final name after the check passes. The download code is in `scripts/download_voice.py`; the app package itself still has no code that fetches an address.
- Setting `voice_engine`: `auto` (default: the natural voice once it is downloaded, the browser's voices before that), `local`, or `browser`. Speed reuses the existing reading-speed setting.
- Only text the app chose can be spoken: a turn's question as it was asked (`/turns/{id}/question-audio`), a fixed phrase (`/voice/phrases/{name}`) or a fixed sample (`/voice/sample`). There is no endpoint that reads text a caller supplies.
- Clips are made on first use (about 2 seconds for a question; the first one also loads the model) and cached in `data/voice-cache` under a SHA-256 name, so the folder holds no readable text. At most 400 clips are kept. **Clean up leftover files** and **Delete everything** empty the cache, because a clip can hold a question written for one of the user's interview plans.
- Synthesis failures log only the exception type, never the text.
- The browser plays the clip through one shared audio element. The first click or key press on the page plays a moment of silence through it so that Safari lets later questions play by themselves. If a clip cannot play (or has not started after 15 seconds) the browser's own voice reads the question instead, so reading never blocks the microphone.
- Browser tests run with `ARTICULAITE_TTS_PROVIDER=fixture`, which makes short silent clips without the model, so the whole path (including hands-free) runs in CI.

## Consequences
- Nothing new is sent anywhere; Settings, "What leaves this computer", now names the voice as local.
- Text is turned into sounds by espeak-ng (through `phonemizer` and `espeakng-loader`), which are GPL-3 licensed. That is fine for a single-user app run from source; redistributing a packaged build would need a license review.
- ONNX Runtime's Apple Silicon wheels need macOS 14 or later.
- Kokoro is not a conversational model: it reads text well, but it does not react to the speaker. Real-time streaming voice chat was not chosen.
- Not verified on a Mac or in Safari: model load time, playback after the first gesture, and how the voices sound to the owner.
