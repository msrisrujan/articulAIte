import { expect, test } from "@playwright/test";
import { answeredSession, api, clearData, question, spokenSession, typeAnswer } from "./helpers";

const HANDBOOK = `# Retry handbook

## Guarantees

Delivery from the queue is at-least-once, so every consumer must tolerate duplicates. An idempotency key generated before the first attempt lets the provider return the original result when the same request is sent again.

## Recording outcomes

Record the outcome under a unique constraint in the same transaction as the state change, so a retried request cannot charge a customer twice.
`;

// Each test checks what a first-time user sees (no sources, no results, no plan), and
// Chromium, WebKit and any retry all use the same database.
test.beforeEach(async ({ request }) => {
  await clearData(request);
});

test("knowledge base: import, review, approve, search, feedback that links its source, delete", async ({
  page,
  request,
}) => {
  await page.goto("/knowledge");
  await expect(page.getByText("You have not added any sources yet.")).toBeVisible();
  await expect(page.getByText("Nothing is approved yet, so there is nothing to search.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Import for review" })).toBeDisabled();

  await page.getByLabel("Paste text").check();
  await page.getByLabel("Text", { exact: true }).fill(HANDBOOK);
  await page.getByLabel(/^This is Markdown/).check();
  await page.getByLabel("Title", { exact: true }).fill("Retry handbook");
  await page.getByLabel("What is it?").selectOption({ label: "Reference material I trust" });
  await page.getByRole("button", { name: "Import for review" }).click();

  // The source opens for review. Nothing is searchable or sent anywhere before approval.
  await expect(page.getByRole("heading", { name: "Retry handbook", level: 1 })).toBeVisible();
  await expect(page.getByText("Imported. Review the text below, then approve it.")).toBeVisible();
  await expect(page.getByText("Waiting for your review")).toBeVisible();
  await expect(page.getByText("Part 1, under “Guarantees”")).toBeVisible();
  await expect(page.getByText("Part 2, under “Recording outcomes”")).toBeVisible();
  const calls = await api(request);
  expect((await calls.get<{ hits: unknown[] }>("/sources/search?q=idempotency")).hits).toEqual([]);

  await page.getByRole("button", { name: "Approve this text" }).click();
  await expect(page.getByText("Approved. This source can now be searched and used to check your answers.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Withdraw approval" })).toBeVisible();

  // Search finds the excerpt and the link lands on it. The index can be rebuilt from the page.
  await page.getByRole("link", { name: "Knowledge base" }).first().click();
  await expect(page.getByText("Approved", { exact: true })).toBeVisible();
  await page.getByText("If a search misses something").click();
  await page.getByRole("button", { name: "Rebuild the search index" }).click();
  await expect(page.getByText("The search index was rebuilt: 2 parts from 1 approved source.")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search approved sources" }).fill("idempotency key");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("link", { name: "Retry handbook: Part 1, under “Guarantees”" }).click();
  await expect(page.getByText("(the excerpt you followed a link to)")).toBeVisible();
  await expect(page.locator("li.part.highlight")).toContainText("Delivery from the queue is at-least-once");

  // A technical answer is now checked against the approved source, and the feedback says where.
  const session = await calls.post<{ id: string }>("/sessions", {
    mode: "technical_deep_dive",
    question_id: "tech_idempotent_retries",
  });
  await page.goto(`/practice/${session.id}`);
  await typeAnswer(page);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  const claims = page.getByRole("region", { name: "Claims checked" });
  await expect(claims.getByText("Supported:")).toBeVisible();
  await expect(claims.getByText("Not verified:")).toBeVisible();
  await expect(claims.getByText(/It is not a mark against you/)).toBeVisible();
  const cited = claims.getByRole("link", { name: /^Retry handbook, Part [12], under/ });
  await expect(cited).toBeVisible();
  await expect(page.getByText(/excerpts? from your sources (was|were) sent to the judge/)).toBeVisible();
  await cited.click();
  await expect(page.getByRole("heading", { name: "Retry handbook", level: 1 })).toBeVisible();
  await expect(page.locator("li.part.highlight")).toHaveCount(1);

  // Deleting says what happens to feedback that rests on the source, then marks it.
  await page.getByRole("button", { name: "Delete this source" }).click();
  const confirm = page.getByRole("group", { name: "Confirm: Delete this source" });
  await expect(confirm).toContainText("Feedback on 1 answer rests on it");
  await confirm.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Delete this source" }).click();
  await confirm.getByRole("button", { name: "Delete source permanently" }).click();
  await expect(page.getByText("Source deleted. Feedback on 1 answer was marked and left out of your progress.")).toBeVisible();
  await expect(page.getByText("You have not added any sources yet.")).toBeVisible();

  // The feedback is still readable, says why it no longer counts, and can be scored again.
  await page.goto(`/practice/${session.id}`);
  await expect(page.getByText(/relied on a source you have since deleted/)).toBeVisible();
  await page.getByRole("button", { name: "Score this answer again" }).click();
  await expect(page.getByText(/relied on a source you have since deleted/)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Full feedback" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Claims checked" }).getByText("Supported:")).toHaveCount(0);
});

test("knowledge base: a file is imported as text only, and a duplicate or unreadable file is refused", async ({
  page,
}) => {
  await page.goto("/knowledge");
  const notes = { name: "queue notes.md", mimeType: "text/markdown", buffer: Buffer.from(HANDBOOK) };
  await page.getByLabel("File", { exact: true }).setInputFiles(notes);
  await page.getByRole("button", { name: "Import for review" }).click();
  await expect(page.getByRole("heading", { name: "queue notes", level: 1 })).toBeVisible();
  await expect(page.getByText(/Markdown file · Your notes · added .* · from queue notes\.md/)).toBeVisible();

  // Details can be edited; a link must be a web address and is never opened by the app.
  await page.getByLabel("Link").fill("javascript:alert(1)");
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(page.getByRole("alert")).toContainText("The link must start with http:// or https://");
  await page.getByLabel("Link").fill("https://example.com/handbook");
  await page.getByLabel("Author").fill("Platform team");
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(page.getByText("Details saved.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Original (opens in a new tab)" })).toHaveAttribute(
    "href",
    "https://example.com/handbook",
  );

  await page.goto("/knowledge");
  await page.getByLabel("File", { exact: true }).setInputFiles(notes);
  await page.getByRole("button", { name: "Import for review" }).click();
  await expect(page.getByRole("alert")).toContainText("This document has already been imported.");
  await page.getByLabel("File", { exact: true }).setInputFiles({
    name: "slides.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.7 this is not really a pdf"),
  });
  await page.getByRole("button", { name: "Import for review" }).click();
  await expect(page.getByRole("alert")).toContainText("This PDF could not be read.");
  await expect(page.getByRole("list").filter({ hasText: "queue notes" }).getByRole("listitem")).toHaveCount(1);
});

test("progress: real and sample results stay apart, and a trend needs three comparable answers", async ({
  page,
  request,
}) => {
  await page.goto("/progress");
  await expect(page.getByText(/No real results for these filters yet/)).toBeVisible();
  await expect(page.getByText(/sample feedback only/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Start the baseline check" })).toBeVisible();

  await answeredSession(request, { mode: "technical_deep_dive", question_id: "tech_idempotent_retries" });
  await answeredSession(request, { mode: "technical_deep_dive", question_id: "tech_cache_stampede" });
  await page.reload();
  // Mock results are never shown as real progress. They are one click away, and labelled.
  await expect(page.getByText(/2 answers have sample feedback only/)).toBeVisible();
  await expect(page.getByText(/No real results for these filters yet/)).toBeVisible();
  await page.getByRole("button", { name: "Show sample data" }).click();
  await expect(page.getByText("Sample data.", { exact: true })).toBeVisible();
  await expect(page.getByText("A trend line needs 3 scored answers that can be compared. 1 more to go.")).toBeVisible();
  await expect(page.getByRole("group", { name: /score for each answer/ })).toHaveCount(0);

  await answeredSession(request, { mode: "technical_deep_dive", question_id: "tech_latency_regression" });
  await answeredSession(request, { mode: "leadership_scenario", question_id: "lead_launch_slip" });
  await page.reload();
  await page.getByLabel("Show sample data instead of real results").check();
  // The role level the questions were written for is part of what makes answers comparable.
  const chart = page.getByRole("group", {
    name: /^Technical deep dive, typed answers, senior level: score for each answer/,
  });
  await expect(chart).toBeVisible();
  await expect(chart).toHaveAttribute("aria-label", /3 answers, latest \d+ out of 100/);
  // A different kind of question is its own set, and one answer is not a trend.
  await expect(page.getByText("A trend line needs 3 scored answers that can be compared. 2 more to go.")).toBeVisible();
  await expect(page.getByRole("group", { name: /score for each answer/ })).toHaveCount(1);

  // The chart can be read with the keyboard, and the same values are in a table.
  await chart.focus();
  await expect(chart.getByRole("status")).toHaveText(/^Answer 3 of 3, .*: \d+ out of 100$/);
  await page.keyboard.press("ArrowLeft");
  await expect(chart.getByRole("status")).toHaveText(/^Answer 2 of 3, /);
  await expect(chart.locator(".chart-readout")).toContainText("answer 2 of 3");
  await page.getByText("Show these answers as a table").click();
  const table = page.getByRole("table", { name: "Technical deep dive, typed answers, senior level: every answer" });
  await expect(table.getByRole("row")).toHaveCount(1 + 3);
  await expect(table.getByRole("link", { name: "Open report" })).toHaveCount(3);

  await expect(
    page.getByRole("table", { name: /Rubric technical .* typed answers · senior level · sample data/ }),
  ).toBeVisible();
  // One judge throughout (the mock), so nothing is marked as a change of judge.
  await expect(page.getByText(/The judge changed/)).toHaveCount(0);
  await expect(chart.locator("line.chart-change")).toHaveCount(0);
  await expect(page.getByText(/: 1 of \d+ topics practised/).first()).toBeVisible();

  // Filters apply to everything below them.
  await page.getByLabel("Kind of question").selectOption({ label: "Leadership scenario" });
  await expect(chart).toHaveCount(0);
  await expect(page.getByRole("table", { name: /Rubric technical/ })).toHaveCount(0);
  await page.getByLabel("Kind of question").selectOption({ label: "All kinds" });
  await page.getByLabel("Period").selectOption({ label: "Last 7 days" });
  await expect(chart).toBeVisible();

  // Nothing is cut off sideways on a phone-width screen.
  await page.setViewportSize({ width: 390, height: 800 });
  await expect(chart).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
    .toBeLessThanOrEqual(1);
  // The chart is drawn again at the new width, not squeezed.
  await expect.poll(() => chart.locator("svg").evaluate((el) => el.getBoundingClientRect().width)).toBeLessThan(390);
});

test("today: the baseline comes first, then a plan that gives its reasons; skip, rebuild, start and goals", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.getByText(/so today's plan is the baseline check/)).toBeVisible();
  await expect(page.getByText("Nothing has a real score yet, so there are no weak spots to show.")).toBeVisible();
  await expect(page.getByText("You have not set any goals.")).toBeVisible();

  // The baseline: three short answers, feedback at the end.
  await page.getByRole("button", { name: "Start Baseline check" }).click();
  await expect(page.getByRole("heading", { name: "Baseline check", level: 1 })).toBeVisible();
  await expect(page.getByText(/Feedback is held until you finish/)).toBeVisible();
  for (let n = 1; n <= 3; n++) {
    await expect(page.getByText(new RegExp(`^Question ${n} ·`))).toBeVisible();
    await typeAnswer(page);
    await expect(page.getByText(/Answer saved\./)).toBeVisible();
    if (n < 3) await page.getByRole("button", { name: "Next question" }).click();
  }
  await expect(page.getByRole("button", { name: "Next question" })).toHaveCount(0);
  await page.getByRole("button", { name: "Finish session" }).click();
  await expect(page.getByRole("heading", { name: "Session report" })).toBeVisible();

  // With the baseline done the rest of the day is planned, from real results only.
  await page.goto("/");
  const items = page.locator("ol.plan > li");
  await expect(items).toHaveCount(5);
  await expect(items.nth(0)).toContainText("Baseline check");
  await expect(items.nth(0)).toContainText("Done");
  await expect(items.nth(0).getByRole("link", { name: "Open the feedback for Baseline check" })).toBeVisible();
  await expect(page.getByText("Only sample (mock mode) results exist. They are not used for planning.")).toBeVisible();
  const tech = items.filter({ hasText: "Technical teach-back" }).first();
  await expect(tech).toContainText("New topic");
  await expect(tech).toContainText(/You have not practiced .* yet\./);
  await expect(tech).toContainText("Evidence: none yet.");
  await expect(page.getByText(/45 of 57 planned minutes still to do/)).toBeVisible();

  await page.getByRole("button", { name: "Skip Impromptu today" }).click();
  await expect(page.getByText("Skipped: Impromptu.")).toBeVisible();
  await expect(items.filter({ hasText: "Impromptu" }).first()).toContainText("Skipped");

  // Building again keeps what is done and plans the rest for the time there is.
  await page.getByLabel("Minutes you have today").fill("5");
  await expect(page.getByRole("button", { name: "Build the plan again" })).toBeDisabled();
  await page.getByLabel("Minutes you have today").fill("30");
  await page.getByRole("button", { name: "Build the plan again" }).click();
  await expect(page.getByText("Today's plan was built again from your results so far.")).toBeVisible();
  await expect(page.getByText(/30 of 42 planned minutes still to do/)).toBeVisible();
  await expect(items.nth(0)).toContainText("Done");
  await expect(items.filter({ hasText: "Impromptu" }).first()).toContainText("To do");

  // Starting an item opens its question, and Today shows the way back in.
  const asked = (await tech.locator(".quote").textContent()) ?? "";
  await tech.getByRole("button", { name: "Start Technical teach-back" }).click();
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  await expect(question(page)).toHaveText(asked);
  await page.goto("/");
  await expect(tech).toContainText("In progress");
  await expect(tech.getByRole("link", { name: "Continue Technical teach-back" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Pick up where you left off" })).toBeVisible();

  // A goal names what matters; deleting it asks first.
  const add = page.locator("details").filter({ hasText: "Add a goal" });
  await add.locator("summary").click();
  await add.getByLabel("Topic or area").selectOption({ label: "All of Leadership" });
  await add.getByLabel(/^Priority/).selectOption("5");
  await add.getByLabel("What you want to be able to do (optional)").fill("Brief the board without notes");
  await add.getByRole("button", { name: "Save goal" }).click();
  await expect(page.getByText(/To use them today, build the plan again/)).toBeVisible();
  const goal = page.getByRole("listitem").filter({ hasText: "Brief the board without notes" });
  await expect(goal).toContainText("Leadership");
  await expect(goal.getByLabel(/^Priority of/)).toHaveValue("5");
  // Where the goal stands is measured on real results only; the sample baseline moves nothing.
  await expect(goal).toContainText("Not started");
  await expect(goal).toContainText(/None of its \d+ topics have a real answer yet\./);
  await page.getByRole("button", { name: "Build the plan again" }).click();
  // A goal on a whole area reaches every block that draws on it, the leadership block among them.
  const lead = items.filter({ has: page.getByRole("heading", { name: /^Leadership/ }) });
  await expect(lead).toContainText("You set a goal on this (priority 5).");
  await expect(lead).toContainText("Your goal");
  await goal.getByRole("button", { name: /^Delete the goal on/ }).click();
  await goal.getByRole("button", { name: "Delete goal" }).click();
  await expect(page.getByText("You have not set any goals.")).toBeVisible();
});

test("measurements: your usual values appear after three earlier spoken answers", async ({ page, request }) => {
  const technical = { mode: "technical_deep_dive", question_id: "tech_idempotent_retries" };
  const first = await spokenSession(request, technical);
  await page.goto(`/practice/${first}`);
  const measures = page.getByRole("region", { name: "Delivery measurements" });
  const pace = measures.getByRole("row", { name: /^Pace \(gross\)/ });
  await expect(pace).toContainText(/\d+(\.\d+)? words\/min/);
  // No personal baseline yet, and none is made up.
  await expect(
    measures.getByText(/Your usual values appear here once 3 earlier spoken answers have been measured/),
  ).toBeVisible();
  await expect(measures.getByText(/Your usual:/)).toHaveCount(0);

  await spokenSession(request, technical);
  await spokenSession(request, { mode: "leadership_scenario", question_id: "lead_launch_slip" });
  const fourth = await spokenSession(request, technical);
  await page.goto(`/practice/${fourth}`);
  await expect(pace).toContainText(/Your usual: \d+(\.\d+)? words\/min \(from 3 earlier answers\)/);
  await expect(measures.getByRole("row", { name: /^Pitch variation/ })).toContainText(
    /Your usual: \d+(\.\d+)? semitones \(from 3 earlier answers\)/,
  );
  // Loudness depends on the microphone, so it has no usual value.
  await expect(measures.getByRole("row", { name: /^Loudness variation/ })).not.toContainText("Your usual");
  await expect(measures.getByText(/here from sample speech only/)).toBeVisible();
  await expect(measures.getByText(/nothing here is compared with other people/)).toBeVisible();

  // The table still fits a phone-width screen with the usual values in it.
  await page.setViewportSize({ width: 390, height: 800 });
  await expect(pace).toBeVisible();
  await expect
    .poll(() =>
      measures.locator("table").evaluate((el) => Math.ceil(el.getBoundingClientRect().right) - window.innerWidth),
    )
    .toBeLessThanOrEqual(0);
  await page.setViewportSize({ width: 1280, height: 720 });

  // An earlier answer is never compared with later ones.
  await page.goto(`/practice/${first}`);
  await expect(pace).toBeVisible();
  await expect(measures.getByText(/Your usual:/)).toHaveCount(0);
});
