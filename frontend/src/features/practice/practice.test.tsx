import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../../app/App";
import type { AttemptView, ModeView, QuickFeedback, Report, SessionView } from "../../types/practice";

const report: Report = {
  is_fixture: false,
  input_mode: "voice",
  rubric: { id: "technical", version: "0.1.0", status: "draft" },
  question: { text: "q", objectives: [], answer_key_status: "verified" },
  score: {
    published: true, final: 59, raw: 72, coverage: 1, cap_applied: true,
    cap_reason: "correctness: queue gives exactly-once", band: "foundational", readiness: "needs_remediation",
    withheld_reasons: [], assessed_count: 8, applicable_count: 8,
  },
  criteria: [
    {
      id: "correctness", name: "Technical correctness", weight: 20, judge: "domain", required: true, applicable: true,
      status: "scored", score: 4, note: null, rationale: "One claim is wrong.", missing: ["Deduplication"],
      action: "State the delivery guarantee.", rejected_evidence: 1, score_rejected: false,
      evidence: [{ id: "e1", kind: "transcript", segment_id: "seg-1", quote: "queue alone guarantees exactly once",
        start_ms: 6400, end_ms: 8300, edited: false, metric_id: null, metric_value: null }],
    },
    {
      id: "delivery", name: "Delivery", weight: 10, judge: "acoustic", required: false, applicable: true,
      status: "insufficient_evidence", score: null, note: "not enough evidence in the answer", rationale: "",
      missing: [], action: "", rejected_evidence: 0, score_rejected: false, evidence: [],
    },
  ],
  critical_errors: [{
    criterion_id: "correctness", claim: "The queue guarantees exactly-once.", explanation: "It is at-least-once.",
    confirmed: true, provisional_reason: null,
    evidence: { id: null, kind: "transcript", segment_id: "seg-1", quote: "queue alone guarantees exactly once",
      start_ms: 6400, end_ms: 8300, edited: false, metric_id: null, metric_value: null },
  }],
  coach: {
    headline: "Clear structure, one wrong claim.", strengths: [],
    priorities: [{ criterion_id: "correctness", issue: "Fix the guarantee.", why_it_matters: "It is the core.", next_step: "Rehearse it." }],
    drill: { title: "Guarantees", instructions: "Explain at-least-once in 60 seconds.", minutes: 2 },
    stronger_answer_outline: ["State the guarantee"],
  },
  notes: ["1 evidence item(s) could not be verified and were rejected."],
};

const session: SessionView = {
  id: "s1", mode: "technical_deep_dive", mode_label: "Technical deep dive", persona_label: "Principal engineer",
  status: "ACTIVE", difficulty: 3, topic: null, plan_id: null, presentation: null, gateway_mode: "sdk",
  feedback_policy: "immediate", feedback_deferred: false, answer_seconds: null, duration_target_s: 1200,
  active_seconds: 65, created_at: "2026-12-10T15:00:00+00:00", ended_at: null,
  questions_remaining: 5, follow_up_available: true, next_kind: "new", last_event_sequence: 2, role_level: "senior",
  usage: { session_used_usd_estimate: 0.31, session_cap_usd_estimate: 2, day_used_usd_estimate: 0.31, day_cap_usd_estimate: 10 },
  turns: [{
    id: "t1", ordinal: 1, status: "QUESTION_READY", question_text: "How do you make retries safe?", objectives: [],
    question_id: "tech_idempotent_retries", kind: "seed", is_follow_up: false, persona_label: "Principal engineer",
      answer_seconds: null, difficulty: 3, rubric_id: "technical",
    active_attempt_id: null, role_level: null, attempts: [],
  }],
};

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

const quick = (pending: boolean): QuickFeedback => ({
  run_id: "r1", is_fixture: false, pending,
  score: { published: true, final: 59, band: "needs_refinement", readiness: "needs_remediation", cap_applied: true,
    assessed_count: 8, applicable_count: 8 },
  fixes: [{ criterion_id: "correctness", name: "Correctness", score: 4, status: "scored",
    next_step: "Say what the queue really guarantees.", gap: "at-least-once delivery" }],
  keep: { criterion_id: "structure", name: "Structure", score: 9, quote: "We use an idempotency key." },
});

function attempt(status: string, withReport: boolean, pendingQuick = false): AttemptView {
  return {
    id: "a1", turn_id: "t1", input_mode: "voice", status, error_code: null, error_message: null,
    audio: { id: "au1", duration_ms: 14000, url: withReport ? "/api/v1/audio/au1" : null, deleted: false },
    transcript: withReport
      ? { id: "tr1", revision: 1, origin: "asr", text: "x", segments: [
          { id: "seg-0", start_ms: 1000, end_ms: 4000, text: "We use an idempotency key.", edited: false },
          { id: "seg-1", start_ms: 6000, end_ms: 9000, text: "The queue alone guarantees exactly once.", edited: false },
        ] }
      : null,
    transcript_revisions: 1,
    metrics: withReport
      ? { version: "1.0.0", low_evidence: ["fewer than 15 words"], speech_intervals: [], quality: {}, usual: {},
          usual_min_answers: 3, metrics: {
          gross_wpm: { id: "gross_wpm", label: "Pace (gross)", value: 142.5, unit: "words/min", formula: "words / minutes", reason: null },
          pitch_range: { id: "pitch_range", label: "Pitch variation", value: null, unit: "semitones", formula: "12 x log2", reason: "not enough voiced speech" },
        } }
      : null,
    evaluation: withReport
      ? { run_id: "r1", status: "completed", is_fixture: false, transcript_id: "tr1", error_code: null, invalidated_reason: null, report: report as unknown as Record<string, unknown> }
      : null,
    evaluation_is_stale: false,
    quick: withReport ? quick(false) : pendingQuick ? quick(true) : null,
    awaiting_end: false,
    sample_transcript: false,
  };
}

interface Call { url: string; method: string; body: unknown; headers: Record<string, string> }

function mockApi(overrides: Record<string, () => unknown> = {}) {
  const calls: Call[] = [];
  let polls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: init?.body, headers: (init?.headers ?? {}) as Record<string, string> });
      const key = `${method} ${url.replace("/api/v1", "")}`;
      let body: unknown;
      if (overrides[key]) body = overrides[key]();
      else if (key === "GET /local-token") body = { token: "tok" };
      else if (key === "GET /modes") body = modes;
      else if (key === "POST /sessions") body = session;
      else if (key === "GET /sessions/s1") body = session;
      else if (key === "POST /turns/t1/attempts/text") body = attempt("EVALUATING", false);
      else if (key === "GET /attempts/a1") {
        // First the judges finish (quick feedback), then the coach (the full report).
        polls += 1;
        body = attempt(polls >= 3 ? "EVALUATED" : "EVALUATING", polls >= 3, polls === 2);
      }
      else return new Response(JSON.stringify({ code: "not_found", message: "nope", retryable: false, request_id: null }), { status: 404 });
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
  return calls;
}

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

describe("practice", () => {
  it("starts a session from the setup form", async () => {
    const calls = mockApi();
    open("/practice/new");
    fireEvent.change(await screen.findByLabelText("Topic"), { target: { value: "Reliability" } });
    fireEvent.click(screen.getByRole("button", { name: "Start session" }));
    expect(await screen.findByRole("heading", { name: "How do you make retries safe?" })).toBeTruthy();
    const post = calls.find((c) => c.method === "POST" && c.url.endsWith("/sessions"));
    expect(JSON.parse(post?.body as string)).toMatchObject({ topic: "Reliability", difficulty: 3 });
    expect(post?.headers["x-articulaite-token"]).toBe("tok");
  });

  it("submits a typed answer, polls, then shows an evidence-linked report", async () => {
    mockApi();
    const play = vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(async () => undefined);
    open("/practice/s1");
    fireEvent.click(await screen.findByLabelText("Type"));
    fireEvent.change(screen.getByLabelText("Your answer"), { target: { value: "We use a key." } });
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect(await screen.findByText(/Judges are assessing/)).toBeTruthy();

    // Quick feedback arrives while the full report is still being written.
    const early = within(await screen.findByRole("region", { name: "Quick feedback" }, { timeout: 4000 }));
    expect(early.getByText("Full report on its way")).toBeTruthy();
    expect(early.getByText("Say what the queue really guarantees.")).toBeTruthy();
    expect(early.getByText("4 / 10")).toBeTruthy();
    expect(screen.getByText(/Quick feedback is ready. The coach is writing the full report/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Full feedback" })).toBeNull();

    // Score, cap and coverage are stated in words, not by colour alone.
    expect(await screen.findByRole("heading", { name: "Full feedback" }, { timeout: 4000 })).toBeTruthy();
    // The quick view stays on top and links down to the full feedback.
    const done = within(screen.getByRole("region", { name: "Quick feedback" }));
    expect(done.queryByText("Full report on its way")).toBeNull();
    expect(done.getByRole("link", { name: "Full feedback" }).getAttribute("href")).toBe("#full-feedback");
    expect(done.getByText("Structure")).toBeTruthy();
    expect(screen.getAllByText("59.0").length).toBe(2);
    expect(screen.getAllByText("Needs remediation").length).toBe(2);
    expect(screen.getByText(/Capped at 59.0/)).toBeTruthy();
    expect(screen.getByText(/uncapped score\s+72.0/)).toBeTruthy();
    expect(screen.getByText(/Coverage 100% of rubric weight \(8 of 8 criteria\s+assessed\)/)).toBeTruthy();
    expect(screen.getByText(/draft, not calibrated/)).toBeTruthy();
    expect(screen.getByText(/Confirmed error/)).toBeTruthy();
    expect(screen.getByText("Clear structure, one wrong claim.")).toBeTruthy();
    // Missing evidence is shown as such, never as a zero.
    const criteria = within(screen.getByRole("region", { name: "Criteria" }));
    expect(criteria.getByText("Not enough evidence")).toBeTruthy();
    expect(criteria.queryByText("0 / 10")).toBeNull();
    expect(criteria.getByText(/1 quoted item\(s\) from the judge were not found/)).toBeTruthy();
    // A quote seeks the recording to its timestamp.
    const audio = screen.getByLabelText("Your answer recording") as HTMLAudioElement;
    fireEvent.click(criteria.getByRole("button", { name: "Play from 0:06" }));
    expect(audio.currentTime).toBeCloseTo(6.4);
    expect(play).toHaveBeenCalled();
    // Metrics: unavailable values say why.
    const metrics = within(screen.getByRole("region", { name: "Delivery measurements" }));
    expect(metrics.getByText("142.5 words/min")).toBeTruthy();
    expect(metrics.getByText("Not available (not enough voiced speech)")).toBeTruthy();
    expect(metrics.getByText(/fewer than 15 words/)).toBeTruthy();
    // No personal baseline yet, and none is made up.
    expect(metrics.getByText(/Your usual values appear here once 3 earlier spoken answers have been measured/)).toBeTruthy();
    expect(metrics.queryByText(/Your usual:/)).toBeNull();
    expect(screen.getByRole("button", { name: "Next question" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Ask me a follow-up" })).toBeTruthy();
  });

  it("labels mock results as sample data and sends transcript corrections", async () => {
    const fixture = attempt("EVALUATED", true);
    (fixture.evaluation!.report as unknown as Report) = { ...report, is_fixture: true };
    const withActive = { ...session, gateway_mode: "mock", turns: [{ ...session.turns[0], active_attempt_id: "a1" }] };
    const calls = mockApi({
      "GET /sessions/s1": () => withActive,
      "GET /attempts/a1": () => fixture,
      "POST /attempts/a1/transcript": () => ({ ...fixture, evaluation_is_stale: true }),
    });
    open("/practice/s1");
    expect(await screen.findByText(/no model judged this answer/)).toBeTruthy();
    expect(screen.getByText(/mock mode \(sample feedback only\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Correct transcript" }));
    fireEvent.change(screen.getByLabelText("Segment at 0:06"), { target: { value: "The queue is at-least-once." } });
    fireEvent.click(screen.getByRole("button", { name: "Save correction" }));
    expect(await screen.findByRole("button", { name: "Evaluate corrected transcript" })).toBeTruthy();
    const post = calls.find((c) => c.url.endsWith("/attempts/a1/transcript"));
    expect(JSON.parse(post?.body as string)).toEqual({ segments: [{ id: "seg-1", text: "The queue is at-least-once." }] });
  });

  it("shows what each claim was checked against and offers to score again after a source is deleted", async () => {
    const said = { id: null, kind: "transcript" as const, segment_id: "seg-1", quote: "queue alone guarantees exactly once",
      start_ms: 6400, end_ms: 8300, edited: false, metric_id: null, metric_value: null };
    const basis = { kind: "source" as const, ref: "S1", quote: "Delivery is at-least-once", source_id: "src1",
      chunk_id: "c2", title: "Queue handbook", category: "authoritative", where: "page 2", ordinal: 2 };
    const fixture = attempt("EVALUATED", true);
    (fixture.evaluation!.report as unknown as Report) = {
      ...report,
      critical_errors: [{ ...report.critical_errors[0], source: basis }],
      claim_checks: [
        { claim: "The queue guarantees exactly-once.", verdict: "contradicted", judge_verdict: "contradicted",
          explanation: "The handbook says delivery is at-least-once.", downgraded_reason: null, evidence: said, basis },
        { claim: "Keys expire after a day.", verdict: "unverified", judge_verdict: "supported", explanation: "",
          downgraded_reason: "the judge cited nothing the application could find, so the claim stays unverified",
          evidence: { ...said, segment_id: "seg-0", quote: "We use an idempotency key.", start_ms: 1000, end_ms: 4000 },
          basis: null },
        { claim: "An idempotency key makes a retry safe.", verdict: "supported", judge_verdict: "supported",
          explanation: "", downgraded_reason: null,
          evidence: { ...said, segment_id: "seg-0", quote: "idempotency key", start_ms: 1000, end_ms: 4000 },
          basis: { kind: "answer_key", ref: "kp1", quote: null, source_id: null, chunk_id: null, title: null,
            category: null, where: "", ordinal: null } },
      ],
      sources: [{ ref: "S1", source_id: "src1", chunk_id: "c2", title: "Queue handbook", category: "authoritative",
        locator: { page: 2, heading: null, ordinal: 2 } }],
    };
    fixture.evaluation!.invalidated_reason = "source_deleted";
    const withActive = { ...session, turns: [{ ...session.turns[0], active_attempt_id: "a1" }] };
    const calls = mockApi({
      "GET /sessions/s1": () => withActive,
      "GET /attempts/a1": () => fixture,
      "POST /attempts/a1/evaluate": () => fixture,
    });
    open("/practice/s1");
    // Verdicts are words, and each one shows what it rests on.
    const claims = within(await screen.findByRole("region", { name: "Claims checked" }));
    expect(claims.getByText("Contradicted:")).toBeTruthy();
    expect(claims.getByText("Not verified:")).toBeTruthy();
    expect(claims.getByText("Supported:")).toBeTruthy();
    expect(claims.getByText(/The judge called this supported, but\s+the judge cited nothing the application could find/)).toBeTruthy();
    expect(claims.getByText("Checked against the answer key for this question.")).toBeTruthy();
    const link = claims.getByRole("link", { name: "Queue handbook, Part 3, page 2" });
    expect(link.getAttribute("href")).toBe("/knowledge/src1?part=2");
    expect(claims.getByText("Delivery is at-least-once")).toBeTruthy();
    const errors = within(screen.getByRole("region", { name: "Technical errors" }));
    expect(errors.getByRole("link", { name: "Queue handbook, Part 3, page 2" })).toBeTruthy();
    expect(screen.getByText("1 excerpt from your sources was sent to the judge")).toBeTruthy();
    // Feedback that relied on a deleted source says so and can be scored again.
    expect(screen.getByText(/relied on a source you have since deleted/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Score this answer again" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/attempts/a1/evaluate"))).toBe(true));
  });

  it("shows a clear message when the session cannot be loaded", async () => {
    mockApi({ "GET /sessions/s1": () => { throw new Error("offline"); } });
    open("/practice/s1");
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
  });
});
