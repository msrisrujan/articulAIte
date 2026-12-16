import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../../app/App";
import { mockApi, type Call } from "../../test/mockApi";
import type { DrillOptions, DrillRound, DrillView, PromptView } from "../../types/practice";

const options: DrillOptions = {
  frameworks: [
    { id: "free", name: "No set structure", best_for: "Finding your own shape first.", steps: [] },
    {
      id: "prep",
      name: "Point, reason, example, point",
      best_for: "Opinions and quick answers.",
      steps: [
        { label: "Point", hint: "Your answer in one sentence." },
        { label: "Reason", hint: "The main reason it is true." },
      ],
    },
  ],
  ladders: [
    { id: "steady", label: "Same time every round" },
    { id: "compress", label: "Less time each round" },
  ],
  windows: [30, 45, 60, 90, 120],
  min_rounds: 2,
  max_rounds: 6,
  categories: [{ id: "story", label: "Tell a story" }],
  foci: [],
};
const prompt: PromptView = { id: "story-01", category: "story", category_label: "Tell a story", text: "Tell a story." };

function round(over: Partial<DrillRound> = {}): DrillRound {
  return {
    number: 1, attempt_id: "a1", status: "EVALUATED", input_mode: "text", window_s: 60, focus: null, focus_result: null,
    is_fixture: false, final_score: 62.5, criteria: { position: 6 },
    metrics: { response_duration: null, gross_wpm: null, filler_count: null, filler_rate: null, repetitions: null, pause_ratio: null },
    wording: {
      version: "wording-0.1.0", word_count: 20, sentence_count: 2, weak_word_count: 3, weak_words_per_100: 15,
      hedges: { "kind of": 2 }, empty_words: { basically: 1 }, repeated_openers: {}, longest_sentence_words: 12,
      long_sentences: 0, top_opener_count: 0,
    },
    outline: ["Lead with the decision."], headline: "Clear, but hedged.",
    ...over,
  };
}

function drill(over: Partial<DrillView> = {}): DrillView {
  return {
    session_id: "d1", turn_id: "t1", status: "ACTIVE", prompt: "Should we keep a decision log?", prompt_source: "own",
    framework: options.frameworks[1], ladder: "steady", planned_rounds: 3, can_add_round: true, rounds: [],
    next_round: { number: 1, window_s: 60, chosen_focus: null, suggestions: [] }, criterion_names: {},
    ...over,
  };
}

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("articulation trainer", () => {
  it("starts a drill on the user's own prompt with the chosen structure and ladder", async () => {
    const calls: Call[] = mockApi({
      "GET /drills/options": options,
      "GET /drills": [],
      "GET /drills/prompt": prompt,
      "POST /drills": drill(),
      "GET /drills/d1": drill(),
      "GET /settings": { playback: null },
    });
    renderAt("/trainer");
    expect(await screen.findByText("Tell a story.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("My own prompt"));
    fireEvent.change(screen.getByLabelText(/Your prompt/), { target: { value: "Should we keep a decision log?" } });
    fireEvent.click(screen.getByLabelText("45 seconds"));
    fireEvent.click(screen.getByLabelText("Less time each round"));
    fireEvent.click(screen.getByRole("button", { name: "Start drill" }));
    await screen.findByRole("heading", { name: "Should we keep a decision log?" });
    const post = calls.find((c) => c.method === "POST" && c.path === "/drills");
    expect(post?.body).toEqual({
      prompt: "Should we keep a decision log?", framework: "prep", rounds: 3, first_seconds: 45, ladder: "compress",
    });
    expect(screen.getByText(/First take: just answer/)).toBeTruthy();
    // A typed prompt is the speaker's own text: it is not read aloud.
    expect(screen.queryByRole("button", { name: "Read prompt aloud" })).toBeNull();
  });

  it("saves the chosen focus before the next round is sent, and shows the check", async () => {
    const second = drill({
      rounds: [round()],
      next_round: {
        number: 2, window_s: 60, chosen_focus: null,
        suggestions: [
          { id: "position", label: "Lead with your point", instruction: "Say it first.", reason: "Weak spot (6 of 10).", recommended: true },
          { id: "weak_words", label: "Commit to your words", instruction: "Drop softeners.", reason: "Round 1 had 3 weak words.", recommended: false },
          { id: "support", label: "Back it up", instruction: "Add a number.", reason: null, recommended: false },
        ],
      },
    });
    const after = drill({
      rounds: [
        round(),
        round({
          number: 2, attempt_id: "a2", focus: { id: "weak_words", label: "Commit to your words", instruction: "Drop softeners." },
          focus_result: { status: "met", before: 3, after: 0, detail: "3 then 0 weak words." },
        }),
      ],
      next_round: null,
      planned_rounds: 2,
    });
    let state = second;
    const calls = mockApi({
      "GET /drills/d1": () => state,
      "GET /settings": { playback: null },
      "POST /drills/d1/focus": () => second,
      "POST /turns/t1/attempts/text": () => {
        state = after;
        return { id: "a2" };
      },
    });
    renderAt("/trainer/d1");
    expect(await screen.findByText("Clear, but hedged.")).toBeTruthy();
    expect(screen.getByText(/“kind of” ×2, “basically”/)).toBeTruthy();
    expect((screen.getByLabelText(/Lead with your point/) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText(/Commit to your words/));
    expect(screen.getByText("Drop softeners.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Type", { exact: true }));
    fireEvent.change(screen.getByLabelText("Your answer"), { target: { value: "We keep a log." } });
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    await screen.findByText("Round 2 result");
    const order = calls.filter((c) => c.method === "POST").map((c) => c.path);
    expect(order).toEqual(["/drills/d1/focus", "/turns/t1/attempts/text"]);
    expect(calls.find((c) => c.path === "/drills/d1/focus")?.body).toEqual({ round: 2, focus: "weak_words" });
    const status = screen.getByRole("status");
    expect(within(status).getByText("Done")).toBeTruthy();
    expect(status.textContent).toContain("3 then 0 weak words.");
    await waitFor(() => expect(screen.getByText("All 2 rounds done.")).toBeTruthy());
    expect(screen.getByRole("button", { name: "One more round" })).toBeTruthy();
  });
});
