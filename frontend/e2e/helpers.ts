import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

const SPEECH_CLIP = path.join(
  path.dirname(fileURLToPath(import.meta.url)), "..", "..", "tests", "fixtures", "speech_idempotency.ogg",
);

export const ANSWER =
  "We generate an idempotency key before the first attempt. " +
  "The provider returns the original result when the same charge is sent again. " +
  "Then we record the outcome under a unique constraint in the same transaction.";

/** Start a session from the setup page and wait for the first question. */
export async function startSession(page: Page, mode: RegExp, options: { feedbackAtEnd?: boolean } = {}) {
  await page.goto("/practice/new");
  await page.getByLabel(mode).check();
  if (options.feedbackAtEnd) await page.getByLabel("At the end of the session").check();
  await page.getByRole("button", { name: "Start session" }).click();
  await expect(page).toHaveURL(/\/practice\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("group", { name: "Session controls" })).toBeVisible();
  return page.url().split("/").pop() as string;
}

export async function typeAnswer(page: Page, text = ANSWER) {
  await page.getByLabel("Type", { exact: true }).check();
  await page.getByLabel("Your answer").fill(text);
  await page.getByRole("button", { name: "Submit answer" }).click();
}

export function question(page: Page) {
  return page.locator(".card.question h2");
}

/**
 * Delete all practice data, the same way the Settings page does. Every browser project
 * and every retry shares one backend and database, so a test that asserts on a clean
 * start (an empty profile, one saved rehearsal) clears what earlier runs left behind.
 */
export async function clearData(request: APIRequestContext) {
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  await expect(async () => {
    const r = await request.post("/api/v1/data/purge", {
      headers: { "x-articulaite-token": token },
      data: { confirm: "DELETE ALL" },
    });
    expect(r.status()).toBe(200); // 409 while an earlier answer is still being processed
  }).toPass({ timeout: 15_000 });
}

/** Calls to the local API with the per-install token, for test setup the UI path does not need. */
export async function api(request: APIRequestContext) {
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  const headers = { "x-articulaite-token": token };
  return {
    async get<T>(path: string): Promise<T> {
      const r = await request.get(`/api/v1${path}`);
      expect(r.ok(), `GET ${path}: ${r.status()}`).toBeTruthy();
      return (await r.json()) as T;
    },
    async post<T>(path: string, data: unknown = {}): Promise<T> {
      const r = await request.post(`/api/v1${path}`, { headers, data });
      expect(r.ok(), `POST ${path}: ${r.status()}`).toBeTruthy();
      return (await r.json()) as T;
    },
  };
}

/**
 * One typed answer to a seed question, judged by the mock gateway, made through the API.
 * Typing an answer in the browser has its own tests; this only sets up results to look at.
 */
export async function answeredSession(
  request: APIRequestContext,
  body: { mode: string; question_id: string },
  text = ANSWER,
): Promise<string> {
  const calls = await api(request);
  const session = await calls.post<{ id: string; turns: { id: string }[] }>("/sessions", body);
  const attempt = await calls.post<{ id: string }>(`/turns/${session.turns[0].id}/attempts/text`, { text });
  await expect(async () => {
    expect((await calls.get<{ status: string }>(`/attempts/${attempt.id}`)).status).toBe("EVALUATED");
  }).toPass({ timeout: 30_000 });
  return session.id;
}

/**
 * One spoken answer to a seed question, made through the API by uploading the committed
 * synthetic speech clip. It is measured for real (pace, pauses, pitch); the words come from
 * the labelled test speech provider and the mock gateway judges it. Recording in the browser
 * has its own test; this sets up spoken answers in every browser, with or without a recorder.
 */
export async function spokenSession(
  request: APIRequestContext,
  body: { mode: string; question_id: string },
): Promise<string> {
  const calls = await api(request);
  const { token } = (await (await request.get("/api/v1/local-token")).json()) as { token: string };
  const session = await calls.post<{ id: string; turns: { id: string }[] }>("/sessions", body);
  const r = await request.post(`/api/v1/turns/${session.turns[0].id}/attempts/audio`, {
    headers: { "x-articulaite-token": token, "content-type": "audio/ogg" },
    data: fs.readFileSync(SPEECH_CLIP),
  });
  expect(r.status(), `upload: ${r.status()}`).toBe(202);
  const attempt = (await r.json()) as { id: string };
  await expect(async () => {
    expect((await calls.get<{ status: string }>(`/attempts/${attempt.id}`)).status).toBe("EVALUATED");
  }).toPass({ timeout: 30_000 });
  return session.id;
}
