import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "./App";

const health = {
  status: "warn",
  gateway_mode: "mock",
  versions: { sdk: "0.2.190", cli: "2.1.337" },
  checks: [{ name: "database", status: "ok", detail: "Schema 0001.", data: {} }],
};
const settings = {
  auth: "none",
  gateway_mode: "mock",
  provider: { kind: "mock", label: "Mock (no model calls)", host: null, model: null },
  models: {},
  usage_caps: { session_usd_estimate: 0.5, daily_usd_estimate: 5, warn_fraction: 0.8, note: "Usage guards." },
  isolate_sdk_config: false,
  speech: { provider: "faster_whisper", model: "small.en", models: ["tiny.en", "base.en", "small.en", "medium.en"] },
  playback: { auto_read_questions: false, voice: "", rate: 1, hands_free: false, hands_free_pause_s: 3, engine: "browser" as const, voice_engine: "auto" as const, natural_voice: "af_heart", natural_voices: [{ id: "af_heart", label: "Heart (American, female)" }], natural_installed: false },
  audio_retention_days: null,
};

function mockFetch() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const body = url.endsWith("/health")
        ? health
        : url.includes("/history")
          ? { items: [], total: 0 }
          : settings;
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App shell", () => {
  it("shows every spec surface in the sidebar", () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    const nav = within(screen.getByRole("navigation", { name: "Main" }));
    for (const label of ["Today", "Practice", "History", "Knowledge base", "Progress", "Rubric studio", "Settings"]) {
      expect(nav.getByRole("link", { name: label })).toBeTruthy();
    }
    expect(screen.getByRole("heading", { name: "Today's plan" })).toBeTruthy();
  });

  it("names the browser tab after the screen's heading", async () => {
    render(
      <MemoryRouter initialEntries={["/rubrics"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Rubric studio" })).toBeTruthy();
    await waitFor(() => expect(document.title).toBe("Rubric studio · ArticulAIte"));
  });

  it("renders health checks on Settings", async () => {
    mockFetch();
    render(
      <MemoryRouter initialEntries={["/settings"]}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Schema 0001.")).toBeTruthy();
    expect(screen.getByText(/mock \(no model calls\)/)).toBeTruthy();
    expect(screen.getByText(/Mock mode: no model is called/)).toBeTruthy();
  });
});
