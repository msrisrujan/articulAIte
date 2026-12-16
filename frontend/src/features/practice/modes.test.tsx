import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../../app/App";
import { apiError, mockApi, type Call } from "../../test/mockApi";
import type {
  AttemptView,
  HistoryItem,
  ModeView,
  SessionReport,
  SessionView,
  SettingsView,
  TurnComparison,
} from "../../types/practice";
import { change } from "./ComparisonTable";

const modes: ModeView[] = [
  { id: "technical_deep_dive", label: "Technical deep dive", summary: "Deep dive.", persona_label: "Principal engineer",
    default_minutes: 20, delayed_feedback: false, feedback_choice: true, answer_seconds: [], follow_ups: true,
    topics: ["Reliability"], question_count: 6,
    personas: [{ id: "p", label: "Principal engineer" }], presentation: false },
  { id: "impromptu", label: "Impromptu articulation", summary: "Short answers.", persona_label: "Coach",
    default_minutes: 5, delayed_feedback: false, feedback_choice: false, answer_seconds: [30, 60, 90], follow_ups: false,
    topics: [], question_count: 6,
    personas: [{ id: "p", label: "Coach" }], presentation: false },
  { id: "mock_interview", label: "Full mock interview", summary: "Mixed interview.", persona_label: "Hiring manager",
    default_minutes: 45, delayed_feedback: true, feedback_choice: false, answer_seconds: [], follow_ups: true,
    topics: [], question_count: 4,
    personas: [{ id: "p", label: "Hiring manager" }], presentation: false },
];

function makeSession(over: Partial<SessionView> = {}): SessionView {
  return {
    id: "s1", mode: "mock_interview", mode_label: "Full mock interview", persona_label: "Hiring manager", role_level: "senior",
    status: "ACTIVE", difficulty: 3, topic: null, plan_id: null, presentation: null, gateway_mode: "mock", feedback_policy: "end", feedback_deferred: true,
    answer_seconds: null, duration_target_s: 2700, active_seconds: 30, created_at: "2026-12-10T15:00:00+00:00",
    ended_at: null, questions_remaining: 3, follow_up_available: true, next_kind: "follow_up", last_event_sequence: 2,
    usage: { session_used_usd_estimate: 0, session_cap_usd_estimate: 2, day_used_usd_estimate: 0, day_cap_usd_estimate: 10 },
    turns: [{
      id: "t1", ordinal: 1, status: "QUESTION_READY", question_text: "Tell me about a hard decision.", objectives: [],
      question_id: "beh_decision", kind: "seed", is_follow_up: false, persona_label: "Hiring manager",
      answer_seconds: null, difficulty: 3, rubric_id: "behavioral", active_attempt_id: null, role_level: null,
      attempts: [],
    }],
    ...over,
  };
}

function savedAttempt(): AttemptView {
  return {
    id: "a1", turn_id: "t1", input_mode: "text", status: "TRANSCRIBED", error_code: null, error_message: null,
    audio: null,
    transcript: { id: "tr1", revision: 1, origin: "text_input", text: "I decided.", segments: [
      { id: "seg-0", start_ms: null, end_ms: null, text: "I decided.", edited: false },
    ] },
    transcript_revisions: 1, metrics: null, evaluation: null, evaluation_is_stale: false, quick: null, awaiting_end: true,
    sample_transcript: false,
  };
}

const settings: SettingsView = {
  auth: "none", gateway_mode: "mock", provider: { kind: "mock", label: "Mock (no model calls)", host: null, model: null }, models: {}, isolate_sdk_config: false,
  usage_caps: { session_usd_estimate: 2, daily_usd_estimate: 10, warn_fraction: 0.8, note: "Usage guards." },
  speech: { provider: "faster_whisper", model: "small.en", models: ["tiny.en", "base.en", "small.en", "medium.en"] },
  playback: { auto_read_questions: false, voice: "", rate: 1, hands_free: false, hands_free_pause_s: 3, engine: "browser" as const, voice_engine: "auto" as const, natural_voice: "af_heart", natural_voices: [{ id: "af_heart", label: "Heart (American, female)" }], natural_installed: false },
  audio_retention_days: null,
};

const item: HistoryItem = {
  id: "s1", mode: "technical_deep_dive", mode_label: "Technical deep dive", status: "COMPLETED",
  created_at: "2026-12-09T15:00:00+00:00", ended_at: "2026-12-09T15:20:00+00:00",
  first_question: "How do you make retries safe?", turn_count: 2, answered_count: 2,
  scores: [{ final: 60, coverage: 1 }, { final: null, coverage: 0.4 }], awaiting_feedback: 0, is_fixture: true,
  feedback_policy: "immediate",
};

const sessionReport: SessionReport = {
  session: { id: "s1", mode: "technical_deep_dive", mode_label: "Technical deep dive", status: "COMPLETED",
    feedback_policy: "immediate", difficulty: 3, created_at: "2026-12-09T15:00:00+00:00",
    ended_at: "2026-12-09T15:20:00+00:00", active_seconds: 1200 },
  feedback_deferred: false,
  awaiting_feedback: 0,
  turns: [
    { turn_id: "t1", ordinal: 1, status: "EVALUATED", question_text: "How do you make retries safe?", is_follow_up: false,
      attempt_id: "a1", attempt_status: "EVALUATED", attempt_count: 2, input_mode: "voice",
      rubric: { id: "technical", version: "0.1.0", status: "draft" }, is_fixture: true, invalidated_reason: null,
      score: { final: 60, raw: 60, coverage: 1, published: true, cap_applied: false, readiness: "developing",
        assessed_count: 8, applicable_count: 8 },
      report: { critical_errors: [], coach: { headline: "Clear but shallow.", strengths: [],
        priorities: [{ criterion_id: "depth", issue: "Go deeper.", why_it_matters: "x", next_step: "Name the failure mode." }],
        drill: { title: "d", instructions: "i", minutes: 2 }, stronger_answer_outline: [] } } },
    { turn_id: "t2", ordinal: 2, status: "SKIPPED", question_text: "What about caches?", is_follow_up: false,
      attempt_id: null, attempt_status: null, attempt_count: 0, input_mode: null, rubric: null, is_fixture: false,
      invalidated_reason: null, score: null, report: null },
  ],
  criteria_summary: [{ rubric_id: "technical", rubric_version: "0.1.0", input_mode: "voice", is_fixture: true,
    criteria: [{ id: "depth", name: "Implementation depth", mean: 6, count: 1 }] }],
};

function open(path: string) {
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

describe("mode picker", () => {
  it("offers each mode's own options and sends them", async () => {
    const calls = mockApi({ "GET /modes": modes, "POST /sessions": makeSession(), "GET /sessions/s1": makeSession() });
    open("/practice/new");
    fireEvent.click(await screen.findByLabelText(/Impromptu articulation/));
    expect(screen.queryByLabelText("Topic")).toBeNull();
    expect(screen.queryByText("When do you want feedback?")).toBeNull();
    expect((screen.getByLabelText("60 seconds") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText("30 seconds"));
    fireEvent.click(screen.getByRole("button", { name: "Start session" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/sessions")).toBe(true));
    expect(calls.find((c) => c.method === "POST" && c.path === "/sessions")?.body).toEqual({
      mode: "impromptu", topic: null, difficulty: 3, feedback_at_end: false, answer_seconds: 30, persona: null, role_level: null,
      presentation: null,
    });
  });

  it("lets a coaching mode hold feedback to the end and explains the mock interview", async () => {
    const calls = mockApi({ "GET /modes": modes, "POST /sessions": makeSession(), "GET /sessions/s1": makeSession() });
    open("/practice/new");
    fireEvent.click(await screen.findByLabelText(/Full mock interview/));
    expect(screen.getByText(/no scores or hints while it runs/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Technical deep dive/));
    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "Reliability" } });
    fireEvent.click(screen.getByLabelText("At the end of the session"));
    fireEvent.click(screen.getByRole("button", { name: "Start session" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
      mode: "technical_deep_dive", topic: "Reliability", feedback_at_end: true, answer_seconds: null,
    });
  });
});

describe("session controls", () => {
  it("pauses, resumes, skips to the next question and finishes into the report", async () => {
    const second = makeSession({
      next_kind: "follow_up",
      turns: [
        { ...makeSession().turns[0], status: "SKIPPED" },
        { ...makeSession().turns[0], id: "t2", ordinal: 2, question_text: "Design a rate limiter." },
      ],
    });
    const calls = mockApi({
      "GET /sessions/s1": makeSession(),
      "GET /settings": settings,
      "POST /sessions/s1/pause": makeSession({ status: "PAUSED" }),
      "POST /sessions/s1/resume": makeSession(),
      "POST /turns/t1/skip": makeSession({ next_kind: "new", turns: [{ ...makeSession().turns[0], status: "SKIPPED" }] }),
      "POST /sessions/s1/turns": second,
      "POST /sessions/s1/finish": makeSession({ status: "COMPLETED", feedback_deferred: false }),
      "GET /sessions/s1/report": sessionReport,
    });
    open("/practice/s1");
    expect(await screen.findByRole("heading", { name: "Tell me about a hard decision." })).toBeTruthy();
    expect(screen.getByText(/asked by: Hiring manager/)).toBeTruthy();
    expect(screen.getByText(/Feedback is held until you finish/)).toBeTruthy();
    const bar = within(screen.getByRole("group", { name: "Session controls" }));
    expect(bar.getByText(/of about 45 min/)).toBeTruthy();

    fireEvent.click(bar.getByRole("button", { name: "Pause" }));
    expect(await screen.findByText(/Paused. Everything so far is saved/)).toBeTruthy();
    expect(screen.queryByText("How do you want to answer?")).toBeNull(); // no answering while paused
    fireEvent.click(bar.getByRole("button", { name: "Resume" }));
    expect(await screen.findByText("How do you want to answer?")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Skip this question" }));
    expect(await screen.findByRole("heading", { name: "Design a rate limiter." })).toBeTruthy();
    expect(calls.find((c) => c.path === "/sessions/s1/turns")?.body).toEqual({ kind: "auto" });
    const list = within(screen.getByRole("navigation", { name: "Questions in this session" }));
    expect(list.getByText("(skipped)")).toBeTruthy();

    fireEvent.click(bar.getByRole("button", { name: "Finish session" }));
    expect(await screen.findByRole("heading", { name: "Session report" })).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.path === "/sessions/s1/finish")).toBe(true);
  });

  it("shows no scores, measurements or follow-up button while feedback is held", async () => {
    const answered = makeSession({
      next_kind: "follow_up",
      turns: [{ ...makeSession().turns[0], status: "ANSWERED", active_attempt_id: "a1",
        attempts: [{ id: "a1", input_mode: "text", status: "TRANSCRIBED", final_score: null, coverage: null }] }],
    });
    mockApi({ "GET /sessions/s1": answered, "GET /attempts/a1": savedAttempt(), "GET /settings": settings });
    open("/practice/s1");
    expect(await screen.findByText(/Answer saved. You will get feedback on it when you finish/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Full feedback" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Quick feedback" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Delivery measurements" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask me a follow-up" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Evaluate again" })).toBeNull();
    expect(screen.getByRole("button", { name: "Next question" })).toBeTruthy();
    expect(screen.queryByText("How do you want to answer?")).toBeNull();
  });

  it("holds the microphone until the question has been read, and R starts and stops recording", async () => {
    const utterances: SpeechSynthesisUtterance[] = [];
    const synth = {
      speaking: true, pending: false,
      cancel: vi.fn(), getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn(),
      speak: (u: SpeechSynthesisUtterance) => { utterances.push(u); u.onstart?.(new Event("start") as SpeechSynthesisEvent); },
    };
    vi.stubGlobal("speechSynthesis", synth);
    vi.stubGlobal("SpeechSynthesisUtterance", class { text: string; constructor(text: string) { this.text = text; } });
    const stream = { getTracks: () => [{ stop: vi.fn() }] };
    const getUserMedia = vi.fn(async () => stream);
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia } });
    class FakeRecorder {
      static isTypeSupported() { return true; }
      state = "inactive"; mimeType = "audio/webm"; stream = stream;
      ondataavailable: ((e: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() { this.state = "recording"; }
      stop() { this.state = "inactive"; this.onstop?.(); }
    }
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    mockApi({
      "GET /sessions/s1": makeSession(),
      "GET /settings": { ...settings, playback: { ...settings.playback, auto_read_questions: true, rate: 1.1 } },
    });
    open("/practice/s1");
    // The question is read automatically, and recording waits for it.
    await waitFor(() => expect(utterances).toHaveLength(1));
    expect(utterances[0].text).toBe("Tell me about a hard decision.");
    expect(utterances[0].rate).toBe(1.1);
    const startButton = await screen.findByRole("button", { name: /Start recording/ });
    await waitFor(() => expect((startButton as HTMLButtonElement).disabled).toBe(true));
    expect(screen.getByText(/Recording is available when it finishes/)).toBeTruthy();
    fireEvent.keyDown(window, { key: "r" });
    expect(getUserMedia).not.toHaveBeenCalled(); // no microphone request while the question plays
    fireEvent.click(screen.getByRole("button", { name: "Stop reading" }));
    await waitFor(() => expect((startButton as HTMLButtonElement).disabled).toBe(false));
    expect(getUserMedia).not.toHaveBeenCalled(); // and none until the user starts recording

    await act(async () => { fireEvent.keyDown(window, { key: "r" }); });
    expect(await screen.findByText(/Recording 0:00/)).toBeTruthy();
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Cancel recording" }));
    expect(await screen.findByRole("button", { name: /Start recording/ })).toBeTruthy(); // discarded, nothing to submit
    expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
    await act(async () => { fireEvent.keyDown(window, { key: "r" }); });
    await screen.findByText(/Recording 0:00/);
    await act(async () => { fireEvent.keyDown(window, { key: "R" }); });
    expect(await screen.findByRole("button", { name: "Submit answer" })).toBeTruthy();
  });
});

describe("report, history and settings", () => {
  it("summarises a finished session and deletes it only after confirmation", async () => {
    const calls = mockApi({
      "GET /sessions/s1/report": sessionReport,
      "DELETE /sessions/s1": { deleted_sessions: 1, deleted_recordings: 1 },
      "GET /history": { items: [], total: 0 },
      "GET /modes": modes,
    });
    open("/reports/s1");
    expect(await screen.findByText("60.0 / 100 · Developing")).toBeTruthy();
    expect(screen.getByText("Skipped")).toBeTruthy();
    expect(screen.getByText(/Sample data/)).toBeTruthy();
    expect(screen.getByText("Clear but shallow.")).toBeTruthy();
    expect(screen.getByText(/2 attempts/)).toBeTruthy();
    const summary = within(screen.getByRole("table", { name: /Rubric technical 0.1.0 · spoken answers · sample data/ }));
    expect(summary.getByRole("row", { name: "Implementation depth 6.0 1" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Export as Markdown" }).getAttribute("href")).toBe(
      "/api/v1/sessions/s1/export?format=md",
    );
    expect(screen.getByRole("link", { name: /Open the full feedback.*question 1/ }).getAttribute("href")).toBe(
      "/practice/s1?turn=t1",
    );
    // Delete asks first; Escape cancels without calling the API.
    fireEvent.click(screen.getByRole("button", { name: "Delete session" }));
    const confirm = screen.getByRole("group", { name: "Confirm: Delete session" });
    expect(document.activeElement).toBe(within(confirm).getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(confirm, { key: "Escape" });
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Delete session" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete session permanently" }));
    expect(await screen.findByRole("heading", { name: "History" })).toBeTruthy();
    expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/sessions/s1?confirm=true");
  });

  it("filters and searches history and shows scores with their coverage", async () => {
    const calls = mockApi({
      "GET /modes": modes,
      "GET /history": (c: Call) => (c.path.includes("q=nothing") ? { items: [], total: 0 } : { items: [item], total: 1 }),
    });
    open("/history");
    expect(await screen.findByText("How do you make retries safe?")).toBeTruthy();
    expect(screen.getByText(/60.0 \(coverage 100%\), withheld \(coverage 40%\)/)).toBeTruthy();
    expect(screen.getByText(/sample data, not an assessment/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Resume" })).toBeNull(); // finished sessions are not resumed
    fireEvent.change(screen.getByLabelText("Mode"), { target: { value: "impromptu" } });
    await waitFor(() => expect(calls.some((c) => c.path.includes("mode=impromptu"))).toBe(true));
    fireEvent.change(screen.getByLabelText("Search question text"), { target: { value: "nothing" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("No sessions match these filters.")).toBeTruthy();
  });

  it("saves settings and needs the typed phrase before deleting everything", async () => {
    const calls = mockApi({
      "GET /health": { status: "ok", gateway_mode: "mock", versions: { sdk: "1", cli: "1" }, checks: [] },
      "GET /settings": settings,
      "PUT /settings": (c: Call) => {
        const body = c.body as Record<string, number>;
        if (body.session_usage_cap_usd > body.daily_usage_cap_usd) {
          return apiError(422, "invalid_settings", "The session guard cannot be larger than the daily guard.");
        }
        return { ...settings, usage_caps: { ...settings.usage_caps, session_usd_estimate: 3 } };
      },
      "POST /data/purge": {
        deleted_sessions: 4, deleted_recordings: 2, deleted_plans: 1, deleted_facts: 3, deleted_stories: 2,
        deleted_sources: 5, deleted_goals: 1,
      },
    });
    open("/settings");
    const cap = (await screen.findByLabelText("Per session (estimated US dollars)")) as HTMLInputElement;
    expect(screen.getByText(/Audio is never sent/)).toBeTruthy();
    // Everything that can leave the computer is listed, with the choice that turns it on.
    expect(screen.getByText(/your confirmed facts, only while sharing is turned on/)).toBeTruthy();
    expect(screen.getByText(/the note you write when you dispute a score/)).toBeTruthy();
    expect(screen.getByText(/built-in sample answers only, never yours/)).toBeTruthy();
    expect(screen.getByText(/a pasted job description, only for an interview plan where you ticked/)).toBeTruthy();
    expect(screen.getByText(/the role you typed for an interview plan/)).toBeTruthy();
    expect(screen.getByText(/short excerpts from Knowledge base sources you approved/)).toBeTruthy();
    expect(screen.getByText(/never from a source you have not approved/)).toBeTruthy();
    expect(screen.getByText(/your usual delivery values, a few numbers worked out from your earlier/)).toBeTruthy();
    expect(screen.getByText(/In mock mode nothing is sent\./)).toBeTruthy();
    fireEvent.change(cap, { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save usage caps" }));
    expect(await screen.findByText("The session guard cannot be larger than the daily guard.")).toBeTruthy();
    fireEvent.change(cap, { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save usage caps" }));
    expect(await screen.findByText("Usage caps saved. They apply to new sessions.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({
      session_usage_cap_usd: 3, daily_usage_cap_usd: 10,
    });

    fireEvent.click(screen.getByRole("button", { name: "Delete all practice data" }));
    const go = screen.getByRole("button", { name: "Delete everything permanently" }) as HTMLButtonElement;
    expect(go.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Type DELETE ALL to confirm"), { target: { value: "DELETE ALL" } });
    expect(go.disabled).toBe(false);
    fireEvent.click(go);
    expect(
      await screen.findByText(
        "Deleted 4 session(s), 2 recording(s), 1 interview plan(s), 3 fact(s), 2 story(ies), 5 source(s) and 1 goal(s).",
      ),
    ).toBeTruthy();
    expect(calls.find((c) => c.path === "/data/purge")?.body).toEqual({ confirm: "DELETE ALL" });
  });
});

describe("retake comparison", () => {
  it("states changes in words and refuses to compare unlike attempts", async () => {
    expect(change(4.96)).toBe("up 5.0");
    expect(change(-3)).toBe("down 3.0");
    expect(change(0.01)).toBe("no change");
    expect(change(null)).toBe("not available");

    const base = { turn_id: "t1", session_id: "s1", rubric: { id: "technical", version: "0.1.0", status: "draft" },
      is_fixture: false };
    const score = (final: number) => ({ final, raw: final, coverage: 1, published: true, cap_applied: false,
      readiness: null, assessed_count: 8, applicable_count: 8 });
    const comparison: TurnComparison = {
      turn_id: "t1", question_text: "q", criterion_names: { depth: "Implementation depth" },
      attempts: [
        { ...base, attempt_id: "a0", created_at: "2026-12-08T15:00:00+00:00", input_mode: "text", score: score(50),
          criteria: { depth: 5 }, metrics: {}, comparable_with_previous: false, delta: null },
        { ...base, attempt_id: "a1", created_at: "2026-12-09T15:00:00+00:00", input_mode: "voice", score: score(55),
          criteria: { depth: 5 }, metrics: { gross_wpm: 150 }, comparable_with_previous: false, delta: null },
        { ...base, attempt_id: "a2", created_at: "2026-12-10T15:00:00+00:00", input_mode: "voice", score: score(62),
          criteria: { depth: 7 }, metrics: { gross_wpm: 141.5 }, comparable_with_previous: true,
          delta: { final: 7, criteria: { depth: 2 }, metrics: { gross_wpm: -8.5 } } },
      ],
    };
    const evaluated: AttemptView = { ...savedAttempt(), id: "a2", status: "EVALUATED", awaiting_end: false };
    const session = makeSession({
      mode_label: "Technical deep dive", feedback_policy: "immediate", feedback_deferred: false, next_kind: "new",
      turns: [{ ...makeSession().turns[0], status: "EVALUATED", active_attempt_id: "a2", attempts: [] }],
    });
    mockApi({
      "GET /sessions/s1": session, "GET /attempts/a2": evaluated, "GET /settings": settings,
      "GET /turns/t1/comparison": comparison,
    });
    open("/practice/s1");
    const section = within(await screen.findByRole("region", { name: "Attempts at this question" }));
    expect(section.getByText("Not comparable: typed and spoken answers are not compared")).toBeTruthy();
    expect(section.getByText("up 7.0")).toBeTruthy();
    expect(section.getByRole("row", { name: "Implementation depth 5 7 up 2" })).toBeTruthy();
    expect(section.getByRole("row", { name: "Pace (words/min) 150 141.5 down 8.5" })).toBeTruthy();
    expect(section.getByText(/faster or slower is not better or worse by itself/)).toBeTruthy();
  });
});
