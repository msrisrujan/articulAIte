import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));

/**
 * Make the simulated microphone input: the committed synthetic speech clip, converted
 * to the WAV format Chromium's fake audio device reads.
 */
export default function globalSetup(): void {
  const work = path.join(HERE, ".work");
  const clip = path.join(HERE, "..", "..", "tests", "fixtures", "speech_idempotency.ogg");
  fs.mkdirSync(work, { recursive: true });
  execFileSync(
    "ffmpeg",
    ["-hide_banner", "-loglevel", "error", "-y", "-i", clip, "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
      path.join(work, "mic.wav")],
    { stdio: "inherit" },
  );
  // Hands-free: the same speech followed by 6 seconds of silence, so a pause can end the answer.
  execFileSync(
    "ffmpeg",
    ["-hide_banner", "-loglevel", "error", "-y", "-i", path.join(work, "mic.wav"), "-af", "apad=pad_dur=6",
      "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", path.join(work, "mic-pause.wav")],
    { stdio: "inherit" },
  );
  // A second copy for the upload test.
  fs.copyFileSync(path.join(work, "mic.wav"), path.join(work, "upload.wav"));
}
