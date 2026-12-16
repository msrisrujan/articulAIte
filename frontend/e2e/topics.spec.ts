import { expect, test } from "@playwright/test";
import { clearData, question } from "./helpers";

// The page starts empty for a first-time user, and every browser shares one database.
test.beforeEach(async ({ request }) => {
  await clearData(request);
});

const BODY = "A pod keeps restarting in production with no clear error. Walk me through how you find out why.";

test("add your own topic and question, find it in the technical lab and practise it", async ({ page }) => {
  await page.goto("/topics");
  await expect(page.getByRole("heading", { name: "Your topics", level: 1 })).toBeVisible();
  await expect(page.getByText(/No topics yet/)).toBeVisible();

  await page.getByLabel("Topic name").fill("Kubernetes");
  await page.getByLabel("Kind of topic").selectOption("technical");
  await page.getByLabel(/Other words a job description might use/).fill("k8s, container orchestration");
  await page.getByRole("button", { name: "Add topic" }).click();
  await expect(page.getByRole("heading", { name: "Kubernetes", level: 2 })).toBeVisible();
  await expect(page.getByText(/Your technical topics · also matches: k8s, container orchestration/)).toBeVisible();

  await page.getByLabel("Question", { exact: true }).fill(BODY);
  await page.getByLabel(/What a strong answer covers/).fill("Read the pod events\nCheck probes and limits");
  await page.getByRole("button", { name: "Add question" }).click();
  await expect(page.getByText("A strong answer covers: Read the pod events; Check probes and limits")).toBeVisible();

  // It is listed in the technical lab under your own area.
  await page.goto("/technical");
  await page.getByLabel("Area").selectOption({ label: "Your technical topics" });
  await expect(page.getByRole("heading", { name: "Kubernetes" })).toBeVisible();
  await expect(page.getByText(BODY)).toBeVisible();

  // Practise it from Your topics.
  await page.goto("/topics");
  await page.getByRole("button", { name: /^Practise this question/ }).click();
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  await expect(question(page)).toHaveText(BODY);

  // Removing the topic takes it out of the lists.
  await page.goto("/topics");
  await page.getByRole("button", { name: "Remove topic Kubernetes" }).click();
  await page.getByRole("button", { name: "Remove topic", exact: true }).click();
  await expect(page.getByText(/No topics yet/)).toBeVisible();
});
