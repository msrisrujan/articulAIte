# ADR 0009: Hands-free turns

Date: 2026-12-10 · Status: accepted (built after the owner tried the app on the Mac and asked for a more natural conversation flow; the details are the builder's choice and are for the owner to review)

## Context
After running 2a and 2b on the Mac, the owner found practice stiff: each answer needs a button to record, another to stop and another to submit. The owner chose hands-free turns over a real-time streaming voice chat, to be built after milestone 3.

## Decision
- Hands-free is a setting (`hands_free`, `hands_free_pause_s` from 1.5 to 15 seconds, default 6; a slider in Settings and in the session bar picks 2 to 15 in half seconds), switched in Settings or from the session bar. It is stored with the other playback preferences; the browser's own storage keeps only the theme.
- With it on, each new question is read aloud with the browser's voices, then the microphone opens by itself. Reading that never starts (no voice installed) is given up after 4 seconds so the microphone is never blocked.
- End of answer is detected in the browser from the microphone level (Web Audio): the first 400 ms measure the room, sound three times above that (at least 0.01 RMS) counts as speech, and once 600 ms of speech has been heard a silence of the chosen length ends the answer. Nothing is detected on the server and nothing new is sent anywhere.
- An answer that ends on a pause, or with **I'm done**, is submitted without a button. **Cancel recording** throws it away. If nothing is heard for 15 seconds, nothing is saved.
- With feedback held for the end, the next question (the server decides between a follow-up and a new question) is requested as soon as the answer is saved. With feedback after each answer, the flow waits for **Continue the conversation**, so feedback is never skipped.
- A browser without Web Audio still reads and listens by itself, but the speaker ends each answer with the button.

## Consequences
- A pause for thought longer than the setting ends the answer early. The setting can be raised, and the answer can be recorded again.
- Echo cancellation stays off (the measurements need the raw signal), so the microphone opens only after the question has finished playing.
- Not verified on a Mac or in Safari: Safari's speech and Web Audio timing, and real room noise, may need the thresholds tuned.
