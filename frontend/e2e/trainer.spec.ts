import { expect, test } from "@playwright/test";
import { clearData } from "./helpers";

const HEDGY =
  "I think, basically, we should kind of keep a decision log. It is really just useful, honestly. Maybe it saves time.";
const PLAIN = "We should keep a decision log. It saves time. Last quarter it settled two arguments in minutes.";

async function typeRound(page: import("@playwright/test").Page, text: string) {
  await page.getByLabel("Type", { exact: true }).check();
  await page.getByLabel("Your answer").fill(text);
  await page.getByRole("button", { name: "Submit answer" }).click();
}

test.beforeEach(async ({ request }) => {
  await clearData(request);
});

test("articulation trainer: own prompt, a focus per round, and the check", async ({ page }) => {
  await page.goto("/trainer");
  await expect(page.getByRole("heading", { level: 1, name: "Articulation trainer" })).toBeVisible();
  await page.getByLabel("My own prompt").check();
  await page.getByLabel(/Your prompt/).fill("Should every team keep a decision log?");
  await page.getByLabel("Answer structure").selectOption("prep");
  await page.getByLabel("Rounds").selectOption("2");
  await page.getByLabel("60 seconds").check();
  await page.getByLabel("Less time each round").check();
  await page.getByRole("button", { name: "Start drill" }).click();

  await expect(page).toHaveURL(/\/trainer\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Should every team keep a decision log?" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Round 1 · 1:00" })).toBeVisible();
  // The speaker's own prompt is never read aloud by the app.
  await expect(page.getByRole("button", { name: "Read prompt aloud" })).toHaveCount(0);

  await typeRound(page, HEDGY);
  await expect(page.getByRole("heading", { name: "Round 1 result" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Weak words in round 1:/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Round 2 · 0:45" })).toBeVisible();
  await page.getByLabel(/Commit to your words/).check();
  await expect(page.getByRole("note").filter({ hasText: "This round:" })).toContainText("Drop softeners");

  await typeRound(page, PLAIN);
  await expect(page.getByRole("heading", { name: "Round 2 result" })).toBeVisible({ timeout: 30_000 });
  const check = page.getByRole("status").filter({ hasText: "Focus: Commit to your words" });
  await expect(check).toContainText("Done");
  await expect(check).toContainText(/\d+ then 0 weak words\./);

  const table = page.getByRole("region", { name: "Round by round" });
  await expect(table.getByRole("row")).toHaveCount(3);
  await expect(table.getByRole("row", { name: /^2/ })).toContainText("Commit to your words");

  await expect(page.getByText("All 2 rounds done.")).toBeVisible();
  await page.getByRole("button", { name: "Finish drill" }).last().click();
  await expect(page.getByText(/drill finished/)).toBeVisible();

  // It is listed on the trainer's own screen, and its history entry opens the drill.
  await page.goto("/trainer");
  await page.getByRole("link", { name: "Should every team keep a decision log?" }).click();
  await expect(page.getByRole("heading", { name: "Round by round" })).toBeVisible();
});

test("articulation trainer: a surprise prompt can be drawn again and read aloud", async ({ page }) => {
  await page.goto("/trainer");
  await page.getByLabel("Kind of prompt").selectOption("story");
  const card = page.locator(".card.question");
  await expect(card).toContainText("Tell a story");
  await card.getByRole("button", { name: "Another prompt" }).click();
  await expect(card).toContainText("Tell a story");
  await page.getByRole("button", { name: "Start drill" }).click();
  await expect(page).toHaveURL(/\/trainer\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("button", { name: "Read prompt aloud" })).toBeVisible();
});

test("articulation trainer: a spoken round is timed against its window", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "Only Chromium has a simulated microphone input.");
  await page.goto("/trainer");
  await page.getByLabel("My own prompt").check();
  await page.getByLabel(/Your prompt/).fill("Introduce yourself to a new stakeholder.");
  await page.getByLabel("30 seconds").check();
  await page.getByRole("button", { name: "Start drill" }).click();
  await page.getByRole("button", { name: /Start recording/ }).click();
  await expect(page.getByText(/Recording 0:0\d of about 0:30/)).toBeVisible();
  await page.waitForTimeout(3500);
  await page.getByRole("button", { name: /Stop/ }).click();
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByRole("heading", { name: "Round 1 result" })).toBeVisible({ timeout: 45_000 });
  await expect(page.locator("dl.tiles")).toContainText(/0:0[3-9] \/ 0:30/);
  // A spoken round can be given a delivery focus next.
  await expect(page.getByLabel(/Land inside the time|Pause instead of filling|Steady the pace/).or(
    page.getByRole("combobox", { name: "Or choose another focus" }),
  ).first()).toBeVisible();
  await expect(page.getByText("mock mode (sample feedback only)")).toBeVisible();
});
