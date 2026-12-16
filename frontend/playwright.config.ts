import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

// Browser tests run the real UI against a real local backend in mock mode: no model
// is ever called, and speech recognition is the labelled test provider. They use their
// own ports and a throwaway data folder, so they never touch `make dev` or your data.
const UI_PORT = 5273;
const API_PORT = 8875;
const HERE = path.dirname(fileURLToPath(import.meta.url));
const WORK = path.join(HERE, "e2e", ".work");
export const MIC_WAV = path.join(WORK, "mic.wav");
const MIC_PAUSE_WAV = path.join(WORK, "mic-pause.wav"); // speech, then silence: for hands-free
const DATA = path.join(WORK, "data");

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1, // one shared backend and database
  retries: process.env.CI ? 1 : 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    trace: "off",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: /hands-free/,
      use: {
        ...devices["Desktop Chrome"],
        permissions: ["microphone"],
        launchOptions: {
          args: [
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            `--use-file-for-fake-audio-capture=${MIC_WAV}`,
          ],
        },
      },
    },
    // Hands-free needs a microphone that goes quiet after speaking.
    {
      name: "chromium-hands-free",
      testMatch: /hands-free/,
      use: {
        ...devices["Desktop Chrome"],
        permissions: ["microphone"],
        launchOptions: {
          args: [
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            `--use-file-for-fake-audio-capture=${MIC_PAUSE_WAV}%noloop`,
            "--autoplay-policy=no-user-gesture-required",
          ],
        },
      },
    },
    // WebKit has no simulated microphone, so the recording test is skipped there.
    { name: "webkit", testIgnore: /hands-free/, use: { ...devices["Desktop Safari"] } },
  ],
  webServer: [
    {
      command:
        `rm -rf "${DATA}" && uv --directory ../backend run alembic upgrade head ` +
        `&& uv --directory ../backend run python -m app`,
      env: {
        ARTICULAITE_DATA_DIR: DATA,
        ARTICULAITE_PORT: String(API_PORT),
        ARTICULAITE_GATEWAY_MODE: "mock",
        ARTICULAITE_STT_PROVIDER: "fixture",
        ARTICULAITE_TTS_PROVIDER: "fixture", // natural voice path with silent clips, no model download
        ARTICULAITE_ALLOWED_ORIGINS: JSON.stringify([`http://127.0.0.1:${UI_PORT}`]),
      },
      url: `http://127.0.0.1:${API_PORT}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm run dev",
      env: { ARTICULAITE_UI_PORT: String(UI_PORT), ARTICULAITE_API_PORT: String(API_PORT) },
      url: `http://127.0.0.1:${UI_PORT}/`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
