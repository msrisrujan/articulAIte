import { expect, test } from "@playwright/test";
import { clearData, question, typeAnswer } from "./helpers";

const JD = `Engineering Manager, Platform

Responsibilities
- Lead a team of 12 engineers; hire, coach and manage performance.
- Build reliable services on a message queue, with idempotency for every payment.
- Improve caching, latency and performance across our APIs.
- Work with security on access control and compliance.

Requirements
* 8+ years building distributed systems.
* Experience influencing stakeholders and handling conflict across teams.
`;

// These tests check what a first-time user sees (an empty profile, one saved rehearsal),
// and Chromium, WebKit and any retry all use the same database.
test.beforeEach(async ({ request }) => {
  await clearData(request);
});

test("choose the interviewer, then practise a question picked from the technical lab", async ({ page }) => {
  await page.goto("/practice/new");
  await page.getByLabel(/Leadership scenario/).check();
  await page.getByLabel("Interviewer").selectOption({ label: "Sceptical peer" });
  await page.getByRole("button", { name: "Start session" }).click();
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  await expect(page.getByText(/asked by: Sceptical peer/)).toBeVisible();

  await page.goto("/technical");
  await expect(page.getByRole("heading", { name: "Technical lab" })).toBeVisible();
  await page.getByLabel("Area").selectOption({ label: "System design" });
  const card = page.getByRole("listitem").filter({ hasText: "draft answer key, conceptual" }).first();
  const body = (await card.locator("p").first().textContent()) ?? "";
  await card.getByRole("button", { name: /^Practise/ }).click();
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  await expect(question(page)).toHaveText(body);

  await page.goto("/leadership");
  await expect(page.getByRole("heading", { name: "Executive gym" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Behavioral" })).toBeVisible();
  await expect(page.getByText(/about 90 seconds/)).toBeVisible(); // an executive briefing with a stated time
});

test("presentation rehearsal is set up by you and judged on what you said", async ({ page }) => {
  await page.goto("/presentations");
  const start = page.getByRole("button", { name: "Start rehearsal" });
  await expect(start).toBeDisabled();
  await page.getByLabel("Title").fill("Lakehouse migration update");
  await page.getByLabel(/^Purpose/).fill("Get approval to move the last three pipelines");
  await page.getByLabel("Audience", { exact: true }).fill("the finance leadership team");
  await page.getByLabel(/^Target length/).fill("3");
  await page.getByLabel(/^Outline/).fill("Why we started\nWhat moved\nWhat I need");
  await start.click();
  await expect(question(page)).toContainText("Present “Lakehouse migration update” to the finance leadership team");
  await expect(question(page)).toContainText("about 3 minutes");
  await expect(page.getByText("Get approval to move the last three pipelines")).toBeVisible();
  await expect(page.getByText(/asked by: Coach/)).toBeVisible();
  await typeAnswer(
    page,
    "We started this migration because nightly loads missed their window. " +
      "Nine of twelve pipelines have moved and the window is now met. " +
      "I am asking you to approve moving the last three pipelines next quarter.",
  );
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await expect(page.getByText("no model judged this answer")).toBeVisible();
  await expect(page.getByRole("heading", { name: /Narrative structure/ })).toBeVisible();
  // A rehearsal is one talk: no follow-up and no next question, only another run-through.
  await expect(page.getByRole("button", { name: "Ask me a follow-up" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Next question" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Answer this question again" })).toBeVisible();
  await page.goto("/presentations");
  await expect(page.getByRole("link", { name: /Lakehouse migration update/ })).toBeVisible();
});

test("profile: facts start as drafts, stories show what is still open, deleting asks first", async ({ page }) => {
  await page.goto("/profile");
  await expect(page.getByLabel("Let the coach use my confirmed facts")).not.toBeChecked();
  await page.getByLabel("New fact, in your own words").fill("Led a team of 12 data engineers.");
  await page.getByRole("button", { name: "Add fact" }).click();
  const facts = page.getByRole("list", { name: "Career facts" });
  const fact = facts.getByRole("listitem").filter({ hasText: "Led a team of 12 data engineers." });
  await expect(fact.getByText("Draft: not confirmed")).toBeVisible();
  await fact.getByRole("button", { name: "Confirm" }).click();
  await expect(fact.getByText("Confirmed by you")).toBeVisible();
  // New wording has to be confirmed again.
  await fact.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Fact wording").fill("Led a team of 14 data engineers.");
  await page.getByRole("button", { name: "Save wording" }).click();
  const edited = facts.getByRole("listitem").filter({ hasText: "Led a team of 14 data engineers." });
  await expect(edited.getByText("Draft: not confirmed")).toBeVisible();

  await page.getByLabel("Story title").fill("Migration order conflict");
  await page.getByLabel("Situation").fill("Two teams disagreed about the migration order.");
  await page.getByLabel("Led a team of 14 data engineers. (draft)").check();
  await page.getByLabel("Conflict and disagreement").check();
  await page.getByRole("button", { name: "Add story" }).click();
  const story = page.getByRole("list", { name: "Stories" }).getByRole("listitem").filter({ hasText: "Migration order conflict" });
  await expect(story.getByText("The result is not written yet.")).toBeVisible();
  await expect(story.getByText("1 linked fact(s) are not confirmed.")).toBeVisible();

  await page.getByLabel("Let the coach use my confirmed facts").click();
  await expect(page.getByText("The coach may now use your confirmed facts.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Let the coach use my confirmed facts")).toBeChecked();

  const row = page.getByRole("list", { name: "Career facts" }).getByRole("listitem").filter({ hasText: "team of 14" });
  await row.getByRole("button", { name: "Delete" }).click();
  await row.getByRole("button", { name: "Cancel" }).click();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Delete" }).click();
  await row.getByRole("button", { name: "Delete fact permanently" }).click();
  await expect(page.getByText("Fact deleted.")).toBeVisible();
  await expect(page.getByText("No fact is linked to this story yet.")).toBeVisible();
});

test("interview lab: job description to plan, panel interview, coverage and readiness gaps", async ({ page }) => {
  await page.goto("/interviews");
  await expect(page.getByLabel(/Also ask the model/)).toHaveCount(0); // mock mode never offers to send the text
  await page.getByLabel("Target role").fill("Engineering Manager, Platform");
  await page.getByLabel("Job description").fill(JD);
  await page.getByLabel("Interview length").selectOption("30");
  await page.getByLabel(/A panel/).check();
  await page.getByRole("button", { name: "Build interview plan" }).click();
  await expect(page.getByRole("heading", { name: "Interview plan: Engineering Manager, Platform" })).toBeVisible();
  await expect(page.getByText(/mapped with the built-in keyword list/)).toBeVisible();
  const table = page.getByRole("table", { name: /Competencies found/ });
  const pipelines = table.getByRole("row", { name: /Queues, ordering and consistency/ });
  await expect(pipelines).toContainText("Build reliable services on a message queue, with idempotency for every payment.");
  await expect(pipelines).toContainText("Not asked yet");
  // The story added on the profile page is offered for the conflict requirement, when it exists.
  await expect(table.getByRole("row", { name: /Conflict and disagreement/ })).toBeVisible();
  const plan = page.url();

  await page.getByRole("button", { name: "Start this interview" }).click();
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  await expect(page.getByText(/Feedback is held until you finish/)).toBeVisible();
  await expect(page.getByText(/asked by: Principal engineer/)).toBeVisible();
  const first = await question(page).textContent();
  await typeAnswer(page);
  await expect(page.getByText("Answer saved.")).toBeVisible();
  await page.getByRole("button", { name: "Next question" }).click();
  await expect(question(page)).not.toHaveText(first ?? "");
  await expect(page.getByText(/\(follow-up\) · asked by: Principal engineer/)).toBeVisible();

  // Mid-interview, the plan shows what was answered and no score.
  await page.goto(plan);
  await expect(page.getByRole("link", { name: "Continue the interview in progress" })).toBeVisible();
  await expect(table.getByRole("row", { name: /Queues, ordering and consistency/ })).toContainText("Answered, feedback held");
  await expect(page.getByRole("heading", { name: "Readiness gaps" })).toHaveCount(0);
  await expect(table).not.toContainText("of 100");

  await page.getByRole("link", { name: "Continue the interview in progress" }).click();
  await page.getByRole("button", { name: "Finish session" }).click();
  await expect(page.getByRole("heading", { name: "Session report" })).toBeVisible();
  await page.goto(plan);
  await expect(table.getByRole("row", { name: /Queues, ordering and consistency/ })).toContainText(
    /Assessed: 60 of 100 over 1 answer, sample data/,
  );
  await expect(page.getByRole("heading", { name: "Readiness gaps" })).toBeVisible();
  await expect(page.getByText(/Only sample \(mock mode\) results exist/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Start this interview" })).toBeVisible();

  // On a phone-width screen the wide table scrolls in its own box and the page does not.
  await page.setViewportSize({ width: 390, height: 800 });
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(await overflow()).toBeLessThanOrEqual(1);
  await page.getByRole("group", { name: /^Competencies table/ }).focus();
  await expect(page.getByRole("group", { name: /^Competencies table/ })).toBeFocused();
  await page.setViewportSize({ width: 1280, height: 720 });

  // Deleting the plan asks first and keeps the interview in History.
  await page.getByRole("button", { name: "Delete this plan" }).click();
  await page.getByRole("button", { name: "Delete plan permanently" }).click();
  await expect(page.getByRole("heading", { name: "Interview lab" })).toBeVisible();
  await page.goto("/history");
  await expect(page.getByRole("listitem").filter({ hasText: /Full mock interview ·/ }).first()).toBeVisible();
});
