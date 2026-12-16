// Hands-free turns in a real browser. The simulated microphone plays a 12-second answer
// and then stays silent, so a pause ends the answer without any button.
import { expect, test } from "@playwright/test";
import { api, clearData, question, startSession } from "./helpers";

test.afterEach(async ({ request }) => {
  // Every browser test shares one database: leave the setting as it was.
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  await request.put("/api/v1/settings", { headers: { "x-articulaite-token": token }, data: { hands_free: false, hands_free_pause_s: 6 } });
});

test("hands-free: listens by itself, ends the answer on a pause and asks the next question", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000);
  await clearData(request);
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  const r = await request.put("/api/v1/settings", {
    headers: { "x-articulaite-token": token },
    data: { hands_free: true, hands_free_pause_s: 2 },
  });
  expect(r.ok()).toBeTruthy();

  await startSession(page, /Technical deep dive/, { feedbackAtEnd: true });
  const first = await question(page).textContent();
  await expect(page.getByRole("checkbox", { name: "Hands-free" })).toBeChecked();
  // The pause can be changed from the session bar too.
  await expect(page.getByRole("slider", { name: "Pause" })).toHaveAttribute("aria-valuetext", "2 seconds");

  // No button pressed: the microphone opens once the question has been read.
  await expect(page.getByRole("button", { name: /I'm done/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".rec-status")).toContainText("Listening");

  // The answer ends on the pause after the speech, is saved, and the next question follows.
  await expect(question(page)).not.toHaveText(first ?? "", { timeout: 60_000 });
  await expect(page.getByRole("button", { name: /I'm done/ })).toBeVisible({ timeout: 20_000 });
  const session = await (await api(request)).get<{ turns: { attempts: { input_mode: string }[] }[] }>(
    `/sessions/${page.url().split("/").pop()}`,
  );
  expect(session.turns[0].attempts.map((a) => a.input_mode)).toEqual(["voice"]);

  // The speaker can always take over: "I'm done" ends the answer at once, and turning
  // hands-free off brings the ordinary buttons back.
  await page.getByRole("button", { name: /I'm done/ }).click();
  await expect(page.getByRole("button", { name: /I'm done/ })).toHaveCount(0);
  const toggle = page.getByRole("checkbox", { name: "Hands-free" });
  await toggle.click(); // saved to Settings first, then shown
  await expect(toggle).not.toBeChecked();
  await expect(page.getByText(/^Hands-free:/)).toHaveCount(0);
});

test("hands-free: hearing nothing saves nothing", async ({ page, request }) => {
  test.setTimeout(90_000);
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  await request.put("/api/v1/settings", {
    headers: { "x-articulaite-token": token },
    data: { hands_free: true, hands_free_pause_s: 2 },
  });
  // Mute the simulated microphone for this page.
  await page.addInitScript(() => {
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (constraints) => {
      const stream = await original(constraints);
      const ctx = new AudioContext();
      const silent = ctx.createMediaStreamDestination();
      stream.getTracks().forEach((t) => t.stop());
      return silent.stream;
    };
  });
  await startSession(page, /Technical deep dive/, { feedbackAtEnd: true });
  await expect(page.getByText(/Nothing was heard, so nothing was saved/)).toBeVisible({ timeout: 40_000 });
  await expect(page.getByRole("button", { name: /Listen again/ })).toBeVisible();
});
