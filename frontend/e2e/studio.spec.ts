// Milestone 3 in a real browser: rubric studio, disputes, calibration, maintenance, accessibility.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { answeredSession, api, clearData, startSession, typeAnswer } from "./helpers";

test("a rubric draft is checked as you edit it and publishing asks first", async ({ page, request }) => {
  // A draft left by an earlier run would be reopened; start from none.
  const calls = await api(request);
  const rubrics = await calls.get<{ id: string; draft_version: string | null }[]>("/rubrics");
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  for (const r of rubrics.filter((r) => r.draft_version)) {
    await request.delete(`/api/v1/rubrics/${r.id}/drafts/${r.draft_version}?confirm=true`, {
      headers: { "x-articulaite-token": token },
    });
  }

  await page.goto("/rubrics");
  await expect(page).toHaveTitle("Rubric studio · ArticulAIte");
  const technical = page.getByRole("article").filter({ has: page.getByRole("heading", { name: /technical/i }) });
  await technical.getByRole("link", { name: /version/ }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("version");
  await expect(page.getByRole("button", { name: "Save draft" })).toHaveCount(0); // published: read-only

  await page.getByRole("button", { name: "Make an editable copy" }).click();
  await expect(page.getByRole("button", { name: "Save draft" })).toBeVisible();
  await expect(page.getByText(/The weights add up to 100\./)).toBeVisible();

  const weight = page.getByLabel("Weight (share of 100)").first();
  const original = await weight.inputValue();
  await weight.fill(String(Number(original) + 5));
  await expect(page.getByText(/they must add up to 100 \(remove 5\)/)).toBeVisible();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText(/still stop it from being published/)).toBeVisible();
  await expect(page.getByText(/weights must sum to 100/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Publish version/ })).toHaveCount(0);

  await weight.fill(original);
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved. It passes every check and can be published.")).toBeVisible();
  await page.getByRole("button", { name: /^Publish version/ }).click();
  const confirm = page.getByRole("group", { name: /^Confirm: Publish version/ });
  await expect(confirm.getByText(/keeps the version it was scored with/)).toBeVisible();
  await expect(confirm.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape"); // not published: other tests share this database
  await expect(confirm).toHaveCount(0);

  await page.getByRole("button", { name: "Delete this draft" }).click();
  await page.getByRole("button", { name: "Delete draft" }).click();
  await expect(page).toHaveURL(/\/rubrics$/);
});

test("a disputed score is scored again and the questioned result is kept", async ({ page, request }) => {
  await clearData(request);
  await startSession(page, /Technical deep dive/);
  await typeAnswer(page);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible({ timeout: 45_000 });

  const history = page.getByRole("region", { name: "Scoring history" });
  await expect(history.getByRole("row")).toHaveCount(2); // header and the first scoring
  await history.getByRole("button", { name: "Dispute this result" }).click();
  await history.getByLabel(/Your note/).fill("I covered the unique constraint in my last sentence.");
  await history.getByRole("button", { name: "Send the dispute" }).click();
  await expect(history.getByText("Scored again after a dispute")).toBeVisible({ timeout: 45_000 });
  await expect(history.getByRole("row")).toHaveCount(3);
  await expect(history.getByText(/Scored again\. (Changed|No change)/)).toBeVisible();
  await expect(history.getByText("I covered the unique constraint in my last sentence.")).toBeVisible();
});

test("a calibration run in mock mode is labelled sample data", async ({ page }) => {
  await page.goto("/rubrics/calibration");
  await page.getByLabel("Repeats per case").fill("1");
  await page.getByLabel("Rubric").selectOption("technical");
  await page.getByRole("button", { name: "Check what this run would do" }).click();
  await expect(page.getByText(/Mock mode: no model is called/)).toBeVisible();
  await page.getByRole("button", { name: "Start the run" }).click();
  await expect(page.getByText("Calibration run started.", { exact: false })).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: "Sample (mock)" }).first();
  await expect(row.getByText("Finished")).toBeVisible({ timeout: 45_000 });
  await row.getByRole("link").click();
  await expect(page.getByText(/Sample judges \(mock mode\)/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Targets" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Repeatability" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Discrepancy from expected scores" })).toBeVisible();
});

test("Settings makes and deletes a backup and shows how to restore it", async ({ page }) => {
  await page.goto("/settings");
  const backups = page.getByRole("region", { name: "Backups" });
  await backups.getByRole("button", { name: "Make a backup now" }).click();
  await expect(backups.getByText(/Backup \d{8}-\d{6}(-\d+)? made\./)).toBeVisible();
  await expect(backups.getByText(/make restore ARGS=/)).toBeVisible();
  const name = (await backups.getByText(/Backup \d{8}-\d{6}/).textContent())!.match(/\d{8}-\d{6}(-\d+)?/)![0];
  await backups.getByRole("button", { name: `Delete backup ${name}` }).click();
  await backups.getByRole("button", { name: "Delete backup", exact: true }).click();
  await expect(backups.getByText(`Backup ${name} deleted.`)).toBeVisible();

  const activity = page.getByRole("region", { name: "Activity log" });
  await page.reload();
  await expect(activity.getByText("Backup made").first()).toBeVisible();
});

const ROUTES = [
  "/",
  "/practice/new",
  "/trainer",
  "/history",
  "/interviews",
  "/technical",
  "/leadership",
  "/presentations",
  "/knowledge",
  "/progress",
  "/profile",
  "/rubrics",
  "/rubrics/calibration",
  "/settings",
];

async function axe(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  return results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

for (const theme of ["light", "dark"] as const) {
  test(`every screen passes the automated accessibility checks (${theme} theme)`, async ({ page, request }) => {
    test.setTimeout(120_000);
    await answeredSession(request, { mode: "technical_deep_dive", question_id: "tech_idempotent_retries" });
    await page.addInitScript((t) => localStorage.setItem("articulaite-theme", t), theme);
    const found: string[] = [];
    for (const route of ROUTES) {
      await page.goto(route);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(await page.title()).not.toBe("");
      found.push(...(await axe(page)).map((v) => `${route} ${v}`));
    }
    // A drill in the articulation trainer, with one judged round.
    const calls = await api(request);
    const drill = await calls.post<{ session_id: string; turn_id: string }>("/drills", { prompt: "Explain a habit." });
    await calls.post(`/turns/${drill.turn_id}/attempts/text`, { text: "I think it basically helps. It saves time." });
    await page.goto(`/trainer/${drill.session_id}`);
    await expect(page.getByRole("heading", { name: "Round 1 result" })).toBeVisible({ timeout: 30_000 });
    // Like every other screen: let the page settle (the theme's colour transitions included)
    // before checking contrast. WebKit otherwise measures the sidebar mid-transition.
    await page.waitForLoadState("networkidle");
    found.push(...(await axe(page)).map((v) => `drill ${v}`));
    // A report and a rubric version, which the list screens link to.
    await page.goto("/history");
    await page.getByRole("link", { name: /report/i }).first().click();
    await page.waitForLoadState("networkidle");
    found.push(...(await axe(page)).map((v) => `report ${v}`));
    await page.goto("/rubrics");
    await page.getByRole("link", { name: /version/ }).first().click();
    await page.waitForLoadState("networkidle");
    found.push(...(await axe(page)).map((v) => `rubric version ${v}`));
    expect(found).toEqual([]);
  });
}

test("moving between screens puts focus on the content and renames the tab", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Rubric studio" }).click();
  await expect(page.locator("#main")).toBeFocused();
  await expect(page).toHaveTitle("Rubric studio · ArticulAIte");
});
