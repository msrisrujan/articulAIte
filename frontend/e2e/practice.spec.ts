import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { ANSWER, clearData, question, startSession, typeAnswer } from "./helpers";

const UPLOAD = path.join(path.dirname(fileURLToPath(import.meta.url)), ".work", "upload.wav");

// Answers to one question are compared across sessions, and every spec file, browser and
// retry shares one database. Each test here counts attempts, so it starts from empty data.
test.beforeEach(async ({ request }) => {
  await clearData(request);
});

test("typed answer: sample report, retake comparison, export and confirmed deletion", async ({ page }) => {
  const events = page.waitForResponse((r) => r.url().includes("/events"));
  const id = await startSession(page, /Technical deep dive/);
  expect((await events).headers()["content-type"]).toContain("text/event-stream"); // live updates are connected
  await typeAnswer(page);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  // Quick feedback sits on top: the score, what to fix first and what to keep, labelled as sample data.
  const quick = page.getByRole("region", { name: "Quick feedback" });
  await expect(quick).toBeVisible();
  await expect(quick.getByRole("heading", { name: "Fix first" })).toBeVisible();
  await expect(quick.getByText("Sample data.")).toBeVisible();
  await quick.getByRole("link", { name: "Full feedback" }).click();
  await expect(page).toHaveURL(/#full-feedback$/);
  // Mock mode output is labelled as sample data, and a typed answer has no delivery score.
  await expect(page.getByText("no model judged this answer")).toBeVisible();
  await expect(page.getByText("Typed answer: delivery was not assessed.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Delivery measurements" })).toHaveCount(0);

  // Retake: a new attempt, compared with the first one.
  await page.getByRole("button", { name: "Answer this question again" }).click();
  await typeAnswer(page, `${ANSWER} We also alert on duplicate keys.`);
  const attempts = page.getByRole("region", { name: "Attempts at this question" });
  await expect(attempts.getByRole("row")).toHaveCount(2 + 1 + 1 + 7); // two attempts, two header rows, seven criteria
  await expect(attempts.getByText("First attempt")).toBeVisible();
  await expect(attempts.getByRole("row", { name: /^2 \(shown above\)/ })).toContainText("no change");

  await page.getByRole("button", { name: "Finish session" }).click();
  await expect(page.getByRole("heading", { name: "Session report" })).toBeVisible();
  await expect(page.getByText("2 attempts")).toBeVisible();
  await expect(page.getByRole("table", { name: /Rubric technical .* typed answers · sample data/ })).toBeVisible();

  // Export downloads a readable file with the question and the sample-data label.
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Export as Markdown" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^practice-\d{4}-\d{2}-\d{2}-[0-9a-f]{8}\.md$/);
  const text = fs.readFileSync(await file.path(), "utf8");
  expect(text).toContain("# Technical deep dive practice session");
  expect(text).toContain("Sample data (mock mode): not a real assessment.");
  expect(text).toContain("We also alert on duplicate keys.");

  // Deleting asks first, and the session is gone afterwards.
  await page.goto("/history");
  const row = page.getByRole("listitem").filter({ has: page.locator(`a[href="/reports/${id}"]`) });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Delete" }).click();
  await row.getByRole("button", { name: "Cancel" }).click();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Delete" }).click();
  await row.getByRole("button", { name: "Delete session permanently" }).click();
  await expect(page.getByText(/Session deleted/)).toBeVisible();
  await expect(page.locator(`a[href="/reports/${id}"]`)).toHaveCount(0);
  await page.goto(`/practice/${id}`);
  await expect(page.getByRole("alert")).toContainText("Session not found.");
});

test("recorded answer with a simulated microphone: transcript, measurements, playback, delete recording", async ({
  page,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "Only Chromium has a simulated microphone input.");
  await startSession(page, /Leadership scenario/);
  const start = page.getByRole("button", { name: /Start recording/ });
  await expect(start).toBeEnabled();
  await page.locator("body").press("r"); // keyboard shortcut
  await expect(page.getByText(/Recording 0:0\d/)).toBeVisible();
  await page.waitForTimeout(3500);
  await page.locator("body").press("r");
  await expect(page.getByText(/Recorded 0:0[3-9]/)).toBeVisible();
  await page.getByRole("button", { name: "Submit answer" }).click();

  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible({ timeout: 45_000 });
  // The transcript came from the test speech provider and says so; nothing is passed off as real.
  await expect(page.getByText("This transcript is sample text, not what was said in the recording.")).toBeVisible();
  await expect(page.getByText("no model judged this answer")).toBeVisible();
  const measures = page.getByRole("region", { name: "Delivery measurements" });
  await expect(measures.getByRole("row", { name: /Response duration/ })).toContainText(/[3-9]\.\d+ s/);

  // Evidence seeks the recording to its timestamp.
  const audio = page.getByLabel("Your answer recording");
  await expect(audio).toBeVisible();
  await page.getByRole("button", { name: /^Play from \d:\d\d$/ }).nth(1).click();
  await expect.poll(async () => audio.evaluate((el: HTMLAudioElement) => el.currentTime)).toBeGreaterThan(0.5);
  await audio.evaluate((el: HTMLAudioElement) => el.pause());

  // A deleted recording is no longer served; transcript and feedback stay.
  const src = await audio.getAttribute("src");
  await page.getByRole("button", { name: "Delete recording" }).click();
  await page.getByRole("button", { name: "Delete recording permanently" }).click();
  await expect(page.getByText("The recording for this answer was deleted.")).toBeVisible();
  await expect(audio).toHaveCount(0);
  expect((await page.request.get(src as string)).status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Play from/ })).toHaveCount(0);
});

test("blocked microphone falls back to upload, and an unreadable file fails clearly", async ({ page }) => {
  await page.addInitScript(() => {
    const denied = () => Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: denied }, configurable: true });
  });
  await startSession(page, /Behavioral interview/);
  await page.getByRole("button", { name: /Start recording/ }).click();
  // Either way the app says why it cannot record and offers the other ways to answer.
  // Chromium and Safari have a recorder, so they report the blocked microphone. The
  // Linux WebKit build that CI uses has no recorder at all, so it says that instead.
  const hasRecorder = await page.evaluate(() => typeof MediaRecorder !== "undefined");
  await expect(page.getByRole("alert")).toContainText(
    hasRecorder ? "Microphone access was blocked" : "This browser cannot record audio",
  );

  await page.getByLabel("Upload audio").check();
  await page.getByLabel(/Audio or video file/).setInputFiles({
    name: "notes.mp3",
    mimeType: "audio/mpeg",
    buffer: Buffer.from("this is not audio ".repeat(40)),
  });
  await page.getByRole("button", { name: "Submit file" }).click();
  await expect(page.getByText("The file could not be read as audio or video.")).toBeVisible();

  // The failed upload does not block another try.
  await page.getByLabel("Upload audio").check();
  await page.getByLabel(/Audio or video file/).setInputFiles(UPLOAD);
  await page.getByRole("button", { name: "Submit file" }).click();
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByRole("region", { name: "Delivery measurements" })).toBeVisible();
});

test("a browser with no recorder says so and still takes a typed answer", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "MediaRecorder", { value: undefined, configurable: true });
  });
  await startSession(page, /Behavioral interview/);
  await page.getByRole("button", { name: /Start recording/ }).click();
  await expect(page.getByRole("alert")).toContainText(
    "This browser cannot record audio. Upload a file or type your answer instead.",
  );
  await typeAnswer(page);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
});

test("mock interview: nothing scored is shown until the session is finished", async ({ page }) => {
  await startSession(page, /Full mock interview/);
  await expect(page.getByText("Feedback is held until you finish this session")).toBeVisible();
  const first = await question(page).innerText();
  await typeAnswer(page);
  await expect(page.getByText("Answer saved. You will get feedback on it when you finish the session.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask me a follow-up" })).toHaveCount(0);

  // The interviewer follows up on the answer, then the interview moves on.
  await page.getByRole("button", { name: "Next question" }).click();
  await expect(page.getByText("Question 2 (follow-up)")).toBeVisible();
  await expect(question(page)).not.toHaveText(first);
  await typeAnswer(page, "I would check the provider dashboard first. Then the queue depth. Then recent deploys.");
  await expect(page.getByText("Answer saved.")).toBeVisible();
  await page.getByRole("button", { name: "Next question" }).click();
  await expect(page.getByText(/^Question 3 ·/)).toBeVisible();

  // While it runs: no score, no report, no measurements, anywhere on the page.
  const body = await page.locator("main").innerText();
  expect(body).not.toMatch(/\/ 100|\/ 10\b|Coverage \d/);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toHaveCount(0);

  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByText(/^Question 4 ·/)).toBeVisible();
  await page.getByRole("button", { name: "Finish session" }).click();

  // Finishing releases the feedback for every answer.
  await expect(page.getByRole("heading", { name: "Session report" })).toBeVisible();
  await expect(page.getByText(/60\.0 \/ 100/)).toHaveCount(2, { timeout: 45_000 });
  await expect(page.getByText("Skipped", { exact: true })).toBeVisible();
  await expect(page.getByText("Not answered", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: /Open the full feedback.*question 1$/ }).click();
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await expect(question(page)).toHaveText(first);
});

test("pause, reload and resume keep the session where it was", async ({ page }) => {
  const id = await startSession(page, /Impromptu articulation/);
  await expect(page.getByText("Aim to answer in about 60 seconds.")).toBeVisible();
  const asked = await question(page).innerText();
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("Paused. Everything so far is saved.")).toBeVisible();
  await expect(page.getByText("How do you want to answer?")).toHaveCount(0);

  await page.reload();
  await expect(page.getByText("Paused. Everything so far is saved.")).toBeVisible();
  await expect(question(page)).toHaveText(asked);

  // Today offers the way back in.
  await page.goto("/");
  await page.locator(`a[href="/practice/${id}"]`).click();
  await page.getByRole("button", { name: "Resume" }).click();
  await typeAnswer(page, "Yes. It pays off when the team is small. The risk is hidden coupling. So I would start there.");
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await page.reload(); // feedback survives a reload
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await expect(page.getByText(/Rubric\s+impromptu/)).toBeVisible();
});

test("settings: the hands-free pause is chosen with a slider", async ({ page, request }) => {
  await page.goto("/settings");
  const pause = page.getByRole("slider", { name: "End my answer after a pause of" });
  await expect(pause).toBeVisible();
  // Keyboard: Home is the shortest pause, each arrow step is half a second.
  await pause.focus();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(pause).toHaveAttribute("aria-valuetext", "3 seconds");
  await expect(page.getByText("Pause length saved: 3 seconds.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("slider", { name: "End my answer after a pause of" })).toHaveValue("3");
  // Put the default back for the other tests.
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  await request.put("/api/v1/settings", { headers: { "x-articulaite-token": token }, data: { hands_free_pause_s: 6 } });
});

test("settings are saved and validated", async ({ page }) => {
  await page.goto("/settings");
  const cap = page.getByLabel("Per session (estimated US dollars)");
  await expect(cap).toHaveValue("2");
  await cap.fill("40");
  await page.getByRole("button", { name: "Save usage caps" }).click();
  await expect(page.getByRole("alert")).toContainText("cannot be larger than the daily guard");
  await cap.fill("2.5");
  await page.getByRole("button", { name: "Save usage caps" }).click();
  await expect(page.getByText("Usage caps saved.")).toBeVisible();
  // The box shows the saved value, so it ticks once the save has gone through.
  const readAloud = page.getByLabel("Read each new question aloud automatically");
  await readAloud.click();
  await expect(page.getByText("New questions will be read aloud.")).toBeVisible();
  await expect(readAloud).toBeChecked();
  await page.reload();
  await expect(page.getByLabel("Per session (estimated US dollars)")).toHaveValue("2.5");
  await expect(page.getByLabel("Read each new question aloud automatically")).toBeChecked();
  // Put things back for the other tests.
  await page.getByLabel("Read each new question aloud automatically").click();
  await expect(page.getByText("Questions are read only when you ask.")).toBeVisible();
  await expect(page.getByLabel("Read each new question aloud automatically")).not.toBeChecked();
  await page.getByLabel("Per session (estimated US dollars)").fill("2");
  await page.getByRole("button", { name: "Save usage caps" }).click();
  await expect(page.getByText("Usage caps saved.")).toBeVisible();
  // The page lists everything that can be sent to Claude, each with the choice that turns it on.
  const sent = page.getByRole("listitem");
  await expect(sent.filter({ hasText: "a pasted job description, only for an interview plan" })).toBeVisible();
  await expect(sent.filter({ hasText: "your confirmed facts, only while sharing is turned on" })).toBeVisible();
  await expect(sent.filter({ hasText: "short excerpts from Knowledge base sources you approved" })).toBeVisible();
  await expect(sent.filter({ hasText: "your usual delivery values" })).toBeVisible();
  await expect(page.getByText("In mock mode nothing is sent.")).toBeVisible();
  // Health and the speech section both say what is not real.
  await expect(page.getByRole("cell", { name: /Test speech provider is active/ })).toBeVisible();
  await expect(page.getByRole("note").filter({ hasText: "The test speech provider is active" })).toBeVisible();
});

test("keyboard only, dark theme and a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/practice/new");
  await expect(page.getByLabel(/Technical deep dive/)).toBeChecked();

  // The skip link is the first stop and moves focus to the content.
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();

  // Choose a mode and start with the keyboard alone.
  await page.keyboard.press("Tab");
  await expect(page.getByLabel(/Technical deep dive/)).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByLabel(/Technical teach-back/)).toBeChecked();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(page.getByLabel(/Impromptu articulation/)).toBeChecked();
  await page.getByRole("button", { name: "Start session" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();

  // Nothing is cut off sideways on a phone-width screen.
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(await overflow()).toBeLessThanOrEqual(1);
  await page.getByLabel("Type", { exact: true }).check();
  await page.getByLabel("Your answer").fill("Yes. Small teams move faster. The cost is coordination. So keep them small.");
  await page.getByRole("button", { name: "Submit answer" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);

  // A second attempt adds the widest thing on the page, the comparison tables. They
  // scroll inside their own box, which the keyboard can reach, and the page stays put.
  await page.getByRole("button", { name: "Answer this question again" }).click();
  await page.getByLabel("Type", { exact: true }).check();
  await page.getByLabel("Your answer").fill("No. Buy it. The team is small. Building would slow the product.");
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByRole("heading", { name: "Your attempts at this question" })).toBeVisible();
  const attempts = page.getByRole("group", { name: /^Attempts table/ });
  await attempts.focus();
  await expect(attempts).toBeFocused();
  expect(await overflow()).toBeLessThanOrEqual(1);

  // Theme choice applies and is remembered.
  await page.getByRole("button", { name: "Dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("button", { name: "Light theme" })).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);
});
