// The natural question voice (ADR 0010). The browser tests run the server with a test
// voice that makes short silent clips, so the whole audio path runs without the model.
import { expect, test } from "@playwright/test";
import { clearData, question, startSession } from "./helpers";

async function setVoice(request: import("@playwright/test").APIRequestContext, data: Record<string, unknown>) {
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  const r = await request.put("/api/v1/settings", { headers: { "x-articulaite-token": token }, data });
  expect(r.ok()).toBeTruthy();
}

test.afterEach(async ({ request }) => {
  // Every browser test shares one database: leave the settings as they were.
  await setVoice(request, { voice_engine: "auto", tts_kokoro_voice: "af_heart" });
});

test("questions are read by the natural voice made on this computer", async ({ page, request }) => {
  await clearData(request);
  await startSession(page, /Technical deep dive/);
  await expect(question(page)).toBeVisible();
  const clip = page.waitForRequest((r) => /\/api\/v1\/turns\/[^/]+\/question-audio$/.test(r.url()));
  await page.getByRole("button", { name: "Read question aloud" }).click();
  // WebKit's media stack does not report the response of an audio element's request to
  // Playwright, so check what the browser asked for, then that the address serves a clip.
  const response = await page.request.get((await clip).url());
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toBe("audio/wav");
  // When the clip has played, the button is back and nothing is left reading.
  await expect(page.getByRole("button", { name: "Read question aloud" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Stop reading" })).toHaveCount(0);
});

test("Settings: choose a natural voice, hear a sample, or go back to the browser's voices", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByText(/read by a natural voice made on this computer/)).toBeVisible();
  const voice = page.getByRole("combobox", { name: "Voice", exact: true });
  await voice.selectOption({ label: "George (British, male)" });
  await expect(page.getByText("Voice saved.")).toBeVisible();
  const sample = page.waitForRequest((r) => r.url().includes("/api/v1/voice/sample?voice=bm_george"));
  await page.getByRole("button", { name: "Play a sample" }).click();
  expect((await page.request.get((await sample).url())).status()).toBe(200);

  await page.getByRole("combobox", { name: "Read questions with" }).selectOption("browser");
  await expect(page.getByText("Question voice saved.")).toBeVisible();
  await expect(page.getByText(/read with this browser's built-in voices/)).toBeVisible();
  await expect(page.getByRole("option", { name: "Browser default" })).toBeAttached();
});
