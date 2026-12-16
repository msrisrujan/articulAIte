// Milestone 2b screens: knowledge base, progress, and the Today page with its daily plan.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../app/App";
import { apiError, mockApi, type Call } from "../test/mockApi";
import type {
  DailyPlanView,
  DomainView,
  GoalView,
  PlanItemView,
  ProgressView,
  SourceDetail,
  SourceView,
} from "../types/practice";

function source(over: Partial<SourceView> = {}): SourceView {
  return {
    id: "src1", title: "Queue handbook", source_type: "pdf", category: "authoritative", url: null, author: "",
    published: "", original_name: "queues.pdf", sha256: "abc", parse_status: "parsed", approved: true,
    approved_at: "2026-12-09T15:00:00+00:00", imported_at: "2026-12-09T14:00:00+00:00", char_count: 5200,
    chunk_count: 3, notes: [], preview: "Delivery is at-least-once unless the consumer deduplicates.",
    cited_by_reports: 0, ...over,
  };
}

function detail(over: Partial<SourceDetail> = {}): SourceDetail {
  return {
    ...source(), chunk_offset: 0,
    chunks: [
      { id: "c0", ordinal: 0, text: "Queues deliver messages to consumers.", page: 1, heading: null, where: "page 1" },
      { id: "c1", ordinal: 1, text: "Delivery is at-least-once unless the consumer deduplicates.", page: 2,
        heading: "Guarantees", where: "page 2, under “Guarantees”" },
      { id: "c2", ordinal: 2, text: "Use an idempotency key to make retries safe.", page: 3, heading: null,
        where: "page 3" },
    ],
    ...over,
  };
}

function progress(over: Partial<ProgressView> = {}): ProgressView {
  return {
    sample: false, days: null, mode: null, min_trend: 3, hidden_answers: 0,
    totals: { answers: 0, assessed: 0, unique_questions: 0, sessions: 0, confirmed_errors: 0, mean_coverage: null,
      practice_minutes: 0, practice_sessions: 0 },
    series: [], criteria: [], recurring_gaps: [], modes: [],
    domains: [{ id: "data_engineering", name: "Data engineering", kind: "technical", practiced_topics: 0,
      topics: [{ id: "de_cdc", name: "Change data capture", answers: 0, assessed: 0, bank_questions: 2,
        best_score: null, latest_score: null, latest_rubric_id: null, last_at: null }] }],
    baseline: { status: "none", session_id: null, completed_at: null, comparison: [] },
    goals: { total: 0, reached: 0 },
    ...over,
  };
}

const point = (n: number, final: number, extra: Partial<ProgressView["series"][number]["points"][number]> = {}) => ({
  at: `2026-12-0${n}T15:00:00+00:00`, attempt_id: `a${n}`, session_id: `s${n}`, final, coverage: 1, baseline: false,
  capped: false, judge_changed: false, ...extra,
});

const sampleView = progress({
  sample: true,
  hidden_answers: 0,
  totals: { answers: 6, assessed: 6, unique_questions: 3, sessions: 5, confirmed_errors: 1, mean_coverage: 0.9,
    practice_minutes: 42, practice_sessions: 5 },
  modes: [{ id: "technical_deep_dive", label: "Technical deep dive" }, { id: "leadership_scenario", label: "Leadership scenario" }],
  series: [
    { question_mode: "technical_deep_dive", question_mode_label: "Technical deep dive", rubric_id: "technical",
      rubric_version: "0.1.0", input_mode: "text", role_level: "senior", answers: 4, withheld: 0, mean_coverage: 1,
      trend_ready: true, needed_for_trend: 0, first: 48, latest: 55, change: 7, judge_changes: 1,
      points: [point(1, 48, { baseline: true }), point(2, 61), point(3, 74, { capped: true }),
        point(4, 55, { judge_changed: true })] },
    { question_mode: "leadership_scenario", question_mode_label: "Leadership scenario", rubric_id: "leadership",
      rubric_version: "0.1.0", input_mode: "voice", role_level: "", answers: 2, withheld: 0, mean_coverage: 0.8,
      trend_ready: false, needed_for_trend: 1, first: 66, latest: 70, change: null, judge_changes: 0,
      points: [point(5, 66), point(6, 70)] },
  ],
  criteria: [{ rubric_id: "technical", rubric_version: "0.1.0", input_mode: "text", role_level: "senior",
    judge_versions: 2, criteria: [
    { id: "depth", name: "Implementation depth", mean: 3.5, count: 4, enough: true, low_count: 3 },
    { id: "clarity", name: "Clarity", mean: 7, count: 2, enough: false, low_count: 0 },
  ] }],
  recurring_gaps: [{ rubric_id: "technical", rubric_version: "0.1.0", input_mode: "text", role_level: "senior",
    criterion_id: "depth", criterion_name: "Implementation depth", low_count: 3, count: 4 }],
  domains: [{ id: "data_engineering", name: "Data engineering", kind: "technical", practiced_topics: 1,
    topics: [
      { id: "de_cdc", name: "Change data capture", answers: 4, assessed: 4, bank_questions: 2, best_score: 74,
        latest_score: 55, latest_rubric_id: "technical", last_at: "2026-12-04T15:00:00+00:00" },
      { id: "de_lineage", name: "Lineage", answers: 0, assessed: 0, bank_questions: 1, best_score: null,
        latest_score: null, latest_rubric_id: null, last_at: null },
    ] }],
  baseline: { status: "done", session_id: "sb", completed_at: "2026-12-01T16:00:00+00:00", comparison: [
    { question_mode: "technical_teach_back", question_mode_label: "Technical teach-back", rubric_id: "technical",
      rubric_version: "0.1.0", input_mode: "text", role_level: "senior", baseline: 48, baseline_coverage: 1,
      latest: 55, change: 7, comparable_since: 3, judge_changed: true },
    { question_mode: "leadership_scenario", question_mode_label: "Leadership scenario", rubric_id: "leadership",
      rubric_version: "0.1.0", input_mode: "text", role_level: "", baseline: 62, baseline_coverage: 1, latest: null,
      change: null, comparable_since: 0, judge_changed: false },
  ] },
  goals: { total: 3, reached: 1 },
});

function item(over: Partial<PlanItemView> = {}): PlanItemView {
  return {
    id: "technical", block: "technical", label: "Technical teach-back", minutes: 15, mode: "technical_teach_back",
    mode_label: "Technical teach-back", question_id: "ai_embeddings_retrieval_teach",
    question_text: "Explain how retrieval with embeddings works.", topic_id: "ai_rag", topic_name: "Retrieval",
    purpose: "weakness", reason: "Your latest score on Retrieval is 46, from 2 scored answers.",
    evidence: { answers: 2, scored_answers: 2, latest_score: 46 }, confidence: "low", new_topic: false,
    status: "todo", session_id: null, ...over,
  };
}

function plan(over: Partial<DailyPlanView> = {}): DailyPlanView {
  return {
    date: "2026-12-10", minutes: 45, planned_minutes: 45, remaining_minutes: 45, items: [], notes: [], priorities: [],
    real_answers: 0, baseline: { status: "none", session_id: null, completed_at: null }, ...over,
  };
}

const baselineItem = item({
  id: "baseline", block: "baseline", label: "Baseline check", minutes: 12, mode: "baseline",
  mode_label: "Baseline check", question_id: null, question_text: null, topic_id: null, topic_name: null,
  purpose: "baseline", reason: "There are no real results to plan from yet. The baseline is three short answers.",
  evidence: { answers: 0, scored_answers: 0, latest_score: null }, confidence: "none",
});

const taxonomy: DomainView[] = [
  { id: "data_engineering", name: "Data engineering", kind: "technical",
    topics: [{ id: "de_cdc", name: "Change data capture" }, { id: "de_lineage", name: "Lineage" }] },
];

const todayRoutes = {
  "GET /history": { items: [], total: 0 },
  "GET /progress": progress(),
  "GET /goals": [],
  "GET /taxonomy": taxonomy,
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

describe("knowledge base", () => {
  it("lists each source with its state in words and imports pasted text for review", async () => {
    const created = detail({ id: "src9", title: "Retry notes", source_type: "pasted", category: "authoritative",
      approved: false, approved_at: null, original_name: "" });
    const calls = mockApi({
      "GET /sources": [
        source(),
        source({ id: "src2", title: "My notes", category: "user_notes", approved: false, approved_at: null,
          char_count: 900, chunk_count: 1 }),
        source({ id: "src3", title: "Scan", parse_status: "empty", approved: false, approved_at: null, char_count: 0, chunk_count: 0, preview: "" }),
      ],
      "POST /sources/text": created,
      "GET /sources/src9": created,
    });
    open("/knowledge");
    expect(await screen.findByRole("link", { name: "Queue handbook" })).toBeTruthy();
    expect(screen.getByText("Approved")).toBeTruthy();
    expect(screen.getByText("Waiting for your review")).toBeTruthy();
    expect(screen.getByText("No text found")).toBeTruthy();
    expect(screen.getByText(/short excerpts of it may be sent to the model that judges/)).toBeTruthy();
    expect(screen.getByText(/5,200 characters in 3 parts/)).toBeTruthy();
    expect(screen.getByText(/900 characters in 1 part\b/)).toBeTruthy();

    const add = screen.getByRole("button", { name: "Import for review" }) as HTMLButtonElement;
    expect(add.disabled).toBe(true); // nothing chosen yet
    fireEvent.click(screen.getByLabelText("Paste text"));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Retry notes" } });
    fireEvent.change(screen.getByLabelText("Text"), { target: { value: "Retries need an idempotency key." } });
    fireEvent.change(screen.getByLabelText("What is it?"), { target: { value: "authoritative" } });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);

    // Straight to the source, to read what was taken from it before approving.
    expect(await screen.findByRole("heading", { name: "Retry notes" })).toBeTruthy();
    expect(screen.getByText("Imported. Review the text below, then approve it.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approve this text" })).toBeTruthy();
    expect(calls.find((c) => c.method === "POST" && c.path === "/sources/text")?.body).toEqual({
      title: "Retry notes", text: "Retries need an idempotency key.", markdown: false, category: "authoritative",
      author: "", published: "", url: null,
    });
  });

  it("uploads a file as the request body and shows why an import was refused", async () => {
    let refuse = true;
    const calls = mockApi({
      "GET /sources": [],
      "POST /sources/upload": () =>
        refuse ? apiError(409, "already_imported", "This document has already been imported.") : detail({ id: "src7" }),
      "GET /sources/src7": detail({ id: "src7" }),
    });
    open("/knowledge");
    expect(await screen.findByText("You have not added any sources yet.")).toBeTruthy();
    expect(screen.getByText("Nothing is approved yet, so there is nothing to search.")).toBeTruthy();
    const file = new File(["# Notes\n\nText."], "my notes.md", { type: "text/markdown" });
    fireEvent.change(screen.getByLabelText("File"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Import for review" }));
    expect((await screen.findByRole("alert")).textContent).toBe("This document has already been imported.");
    refuse = false;
    fireEvent.click(screen.getByRole("button", { name: "Import for review" }));
    expect(await screen.findByRole("heading", { name: "Queue handbook" })).toBeTruthy();
    const upload = calls.filter((c) => c.method === "POST" && c.path.startsWith("/sources/upload")).at(-1);
    expect(upload?.path).toBe("/sources/upload?filename=my+notes.md&category=user_notes");
    expect(upload?.body).toBe(file); // the file itself, not a form
    expect(upload?.headers["content-type"]).toBe("text/markdown");
    expect(upload?.headers["x-articulaite-token"]).toBe("tok");
  });

  it("searches approved sources and links each excerpt to its place", async () => {
    const calls = mockApi({
      "GET /sources": [source()],
      "GET /sources/search": {
        query: "at-least-once", approved_sources: 1,
        hits: [{ id: "c1", source_id: "src1", source_title: "Queue handbook", category: "authoritative", ordinal: 1,
          page: 2, heading: "Guarantees", where: "page 2, under “Guarantees”",
          text: "Delivery is at-least-once unless the consumer deduplicates." }],
      },
    });
    open("/knowledge");
    const box = await screen.findByRole("searchbox", { name: "Search approved sources" });
    fireEvent.change(box, { target: { value: "at-least-once" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    const hit = await screen.findByRole("link", { name: "Queue handbook: Part 2, page 2, under “Guarantees”" });
    expect(hit.getAttribute("href")).toBe("/knowledge/src1?part=1");
    expect(screen.getByText(/1 excerpt for “at-least-once”/)).toBeTruthy();
    expect(calls.some((c) => c.path === "/sources/search?q=at-least-once")).toBe(true);
  });

  it("rebuilds the search index when asked and says what it now holds", async () => {
    const calls = mockApi({ "GET /sources": [source()], "POST /sources/reindex": { indexed_chunks: 3 } });
    open("/knowledge");
    fireEvent.click(await screen.findByRole("button", { name: "Rebuild the search index" }));
    expect(await screen.findByText("The search index was rebuilt: 3 parts from 1 approved source.")).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.path === "/sources/reindex")).toBe(true);
  });

  it("approves after review, withdraws approval, and points at the excerpt a link named", async () => {
    let current = detail({ approved: false, approved_at: null });
    const calls = mockApi({
      "GET /sources/src1": () => current,
      "POST /sources/src1/approve": () => (current = detail()),
      "POST /sources/src1/revoke": () => (current = detail({ approved: false, approved_at: null })),
    });
    open("/knowledge/src1?part=1");
    expect(await screen.findByRole("heading", { name: "Queue handbook" })).toBeTruthy();
    expect(screen.getByText("Waiting for your review")).toBeTruthy();
    expect(screen.getByText(/Until then it stays\s+on this computer and is not used/)).toBeTruthy();
    const parts = screen.getAllByRole("listitem").filter((li) => li.className.includes("part"));
    expect(parts).toHaveLength(3);
    expect(parts[1].className).toContain("highlight");
    expect(within(parts[1]).getByText(/Part 2, page 2, under “Guarantees”/)).toBeTruthy();
    expect(within(parts[1]).getByText(/the excerpt you followed a link to/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Approve this text" }));
    expect(await screen.findByText(/This source can now be searched and used to check your answers/)).toBeTruthy();
    expect(screen.getByText("Approved")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Withdraw approval" }));
    expect(await screen.findByText(/no longer searched or sent to a model/)).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
      "/sources/src1/approve", "/sources/src1/revoke",
    ]);
  });

  it("says what deleting does to feedback that rests on the source, and asks before keeping it", async () => {
    const calls = mockApi({
      "GET /sources/src1": detail({ cited_by_reports: 2 }),
      "DELETE /sources/src1": { deleted: true, reports_marked: 0 },
      "GET /sources": [],
    });
    open("/knowledge/src1");
    fireEvent.click(await screen.findByRole("button", { name: "Delete this source" }));
    const confirm = within(screen.getByRole("group", { name: "Confirm: Delete this source" }));
    expect(confirm.getByText(/Feedback on 2 answers rests on it/)).toBeTruthy();
    expect(confirm.getByText(/left out of your progress and interview readiness/)).toBeTruthy();
    fireEvent.click(confirm.getByLabelText("Keep counting that feedback in my progress anyway"));
    fireEvent.click(confirm.getByRole("button", { name: "Delete source permanently" }));
    expect(await screen.findByText("Source deleted.")).toBeTruthy();
    expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/sources/src1?confirm=true&keep_feedback=true");
  });

  it("says so when a source has no readable text or no longer exists", async () => {
    mockApi({
      "GET /sources/src3": detail({ id: "src3", title: "Scan", parse_status: "empty", approved: false,
        approved_at: null, chunks: [], chunk_count: 0, char_count: 0,
        notes: ["No text could be read. This looks like a scanned document; text recognition (OCR) is not available."] }),
    });
    open("/knowledge/src3");
    expect(await screen.findByText(/text recognition \(OCR\) is not available/)).toBeTruthy();
    expect(screen.getByText(/there is nothing to approve/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve this text" })).toBeNull();
    cleanup();
    open("/knowledge/gone");
    expect(await screen.findByText(/This source does not exist/)).toBeTruthy();
  });
});

describe("progress", () => {
  it("keeps real and sample results apart and shows nothing it does not have", async () => {
    const calls = mockApi({
      "GET /progress": (call: Call) =>
        call.path.includes("sample=true") ? sampleView : progress({ hidden_answers: 6 }),
    });
    open("/progress");
    expect(await screen.findByText(/No real results for these filters yet/)).toBeTruthy();
    expect(screen.getByText("Not available")).toBeTruthy(); // coverage is unknown, not 0%
    expect(screen.getByText(/6 answers have sample feedback only/)).toBeTruthy();
    expect(screen.getByText("No criterion has been scored for these filters.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Start the baseline check" })).toBeTruthy();
    expect(screen.queryByRole("group", { name: /score for each answer/ })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show sample data" }));
    expect(await screen.findByText("Sample data.")).toBeTruthy();
    expect((screen.getByLabelText("Show sample data instead of real results") as HTMLInputElement).checked).toBe(true);
    expect(calls.at(-1)?.path).toBe("/progress?sample=true");
    expect(screen.getByRole("heading", { name: "Sample totals" })).toBeTruthy();

    // A line only for the set with three comparable answers; the other is a table and says why.
    // The role level the questions were written for is part of what makes answers comparable.
    const ready = screen.getByRole("group", {
      name: /^Technical deep dive, typed answers, senior level: score for each answer/,
    });
    expect(ready.getAttribute("aria-label")).toContain("4 answers, latest 55 out of 100");
    expect(screen.getByRole("heading", { name: "Leadership scenario, spoken answers" })).toBeTruthy(); // no level set
    expect(screen.getByText(/first 48, latest 55 \(up 7\)/)).toBeTruthy();
    expect(screen.getByText(/A trend line needs 3 scored answers that can be compared. 1 more to go./)).toBeTruthy();
    expect(screen.getAllByRole("group", { name: /score for each answer/ })).toHaveLength(1);
    const rows = within(
      screen.getByRole("table", { name: "Technical deep dive, typed answers, senior level: every answer" }),
    );
    expect(rows.getByText("Baseline check")).toBeTruthy();
    expect(rows.getByText("Score was capped")).toBeTruthy();
    // A change of judge inside a line is said in words, marked on the chart and in the table.
    expect(rows.getByText("The judge changed before this answer")).toBeTruthy();
    expect(screen.getByText(/The judge changed once within these answers/)).toBeTruthy();
    expect(screen.getByText("A dashed line marks where the judge changed.")).toBeTruthy();
    expect(ready.querySelectorAll("line.chart-change")).toHaveLength(1);
    expect(screen.getByText(/Goals reached: 1 of 3\./)).toBeTruthy();
    expect(rows.getAllByRole("link", { name: "Open report" })[0].getAttribute("href")).toBe("/reports/s1");

    const criteria = within(
      screen.getByRole("table", {
        name: "Rubric technical 0.1.0 · typed answers · senior level · the judge changed within these answers · sample data",
      }),
    );
    expect(criteria.getByText("3.5")).toBeTruthy();
    expect(criteria.getByText("(snapshot)")).toBeTruthy();
    expect(screen.getByText(/scored 4 or less in 3 of 4 answers/)).toBeTruthy();
    expect(screen.getByText("(rubric technical 0.1.0, typed answers, senior level)")).toBeTruthy();
    expect(screen.getByText("Data engineering: 1 of 2 topics practised")).toBeTruthy();
    const baseline = within(screen.getByRole("table", { name: "Baseline compared with your latest comparable answer" }));
    expect(baseline.getByText("up 7")).toBeTruthy();
    expect(baseline.getByText("(the judge changed in between)")).toBeTruthy();
    expect(baseline.getByText("none yet")).toBeTruthy();
    expect(baseline.getByText("not available")).toBeTruthy();
  });

  it("sends the period and kind filters and reads the chart with the keyboard", async () => {
    const calls = mockApi({ "GET /progress": sampleView });
    open("/progress");
    await screen.findByRole("heading", { name: "Sample totals" });
    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Kind of question"), { target: { value: "leadership_scenario" } });
    await waitFor(() => expect(calls.at(-1)?.path).toBe("/progress?days=30&mode=leadership_scenario"));

    const chart = screen.getByRole("group", { name: /^Technical deep dive, typed answers, senior level: score for/ });
    fireEvent.focus(chart);
    const said = within(chart).getByRole("status");
    expect(said.textContent).toMatch(/^Answer 4 of 4, .*: 55 out of 100 \(the judge changed before this answer\)$/);
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(said.textContent).toMatch(/^Answer 3 of 4, .*: 74 out of 100 \(score was capped\)$/);
    fireEvent.keyDown(chart, { key: "Home" });
    expect(said.textContent).toMatch(/^Answer 1 of 4, .*: 48 out of 100 \(baseline check\)$/);
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(said.textContent).toMatch(/^Answer 1 of 4/); // stays on the first answer
  });

  it("starts the baseline check from the progress page", async () => {
    const calls = mockApi({ "GET /progress": progress(), "POST /baseline": { id: "sb" } });
    open("/progress");
    fireEvent.click(await screen.findByRole("button", { name: "Start the baseline check" }));
    expect(await screen.findByRole("heading", { name: "Practice session" })).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.path === "/baseline")).toBe(true);
  });
});

describe("today", () => {
  it("starts with the baseline check when there are no real results, and invents nothing", async () => {
    const calls = mockApi({
      ...todayRoutes,
      "GET /plan/today": plan({ items: [baselineItem], minutes: 45, planned_minutes: 12, remaining_minutes: 12 }),
      "POST /plan/today/items/baseline/start": { id: "sb" },
    });
    open("/");
    expect(await screen.findByText(/so today's plan is the baseline check/)).toBeTruthy();
    expect(screen.getByText("Nothing has a real score yet, so there are no weak spots to show.")).toBeTruthy();
    expect(await screen.findByText("You have not set any goals.")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Pick up where you left off" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Skip Baseline check today" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Start Baseline check" }));
    expect(await screen.findByRole("heading", { name: "Practice session" })).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.path === "/plan/today/items/baseline/start")).toBe(true);
  });

  it("says why each item was chosen and how much evidence stands behind it", async () => {
    const items = [
      item({ id: "impromptu", block: "impromptu", label: "Impromptu", minutes: 5, mode: "impromptu",
        mode_label: "Impromptu articulation", topic_name: "Trade-offs", purpose: "new_topic",
        reason: "You have not practiced Trade-offs yet.", evidence: { answers: 0, scored_answers: 0, latest_score: null },
        confidence: "none", new_topic: true }),
      item(),
      item({ id: "leadership", block: "leadership", label: "Leadership", minutes: 10, purpose: "goal",
        status: "in_progress", session_id: "s7", confidence: "ok",
        evidence: { answers: 5, scored_answers: 4, latest_score: 81 } }),
      item({ id: "interview", block: "interview", label: "Interview", minutes: 10, purpose: "spaced_review",
        status: "done", session_id: "s8" }),
    ];
    let current = plan({
      items, real_answers: 9, planned_minutes: 40, remaining_minutes: 30,
      notes: ["No scored answer below 80 in the last 30 days, so there is no repetition drill today."],
      priorities: [{ topic_id: "ai_rag", topic_name: "Retrieval", latest_score: 46, scored_answers: 2, confidence: "low" }],
    });
    const calls = mockApi({
      ...todayRoutes,
      "GET /history": (call: Call) =>
        call.path.includes("PAUSED")
          ? { items: [{ id: "s7", mode_label: "Leadership scenario", status: "PAUSED", answered_count: 1,
              created_at: "2026-12-10T15:00:00+00:00" }], total: 1 }
          : { items: [], total: 0 },
      "GET /progress": progress({ hidden_answers: 2, totals: { ...progress().totals, answers: 9, practice_minutes: 64, practice_sessions: 7 } }),
      "GET /plan/today": () => current,
      "POST /plan/today/items/impromptu/skip": () =>
        (current = { ...current, remaining_minutes: 25, items: current.items.map((i) => (i.id === "impromptu" ? { ...i, status: "skipped" } : i)) }),
      "POST /plan/today": () => (current = { ...current, minutes: 30 }),
    });
    open("/");
    expect(await screen.findByText(/30 of 40 planned minutes still to do/)).toBeTruthy();
    expect(screen.getByText(/No model writes it/)).toBeTruthy();
    expect(screen.getByText(/there is no repetition drill today/)).toBeTruthy();
    const cards = screen.getAllByRole("listitem").filter((li) => li.querySelector("h3"));
    expect(cards).toHaveLength(4);
    const tech = within(cards[1]);
    expect(tech.getByText("Weak spot")).toBeTruthy();
    expect(tech.getByText("To do")).toBeTruthy();
    expect(tech.getByText("Your latest score on Retrieval is 46, from 2 scored answers.")).toBeTruthy();
    expect(tech.getByText(/2 real answers on this topic, 2 with a score, latest 46. This is an early signal/)).toBeTruthy();
    expect(within(cards[0]).getByText(/Evidence: none yet/)).toBeTruthy();
    expect(within(cards[2]).getByRole("link", { name: "Continue Leadership" }).getAttribute("href")).toBe("/practice/s7");
    expect(within(cards[3]).getByRole("link", { name: "Open the feedback for Interview" }).getAttribute("href")).toBe("/reports/s8");
    expect(within(cards[3]).getByText("Spaced review")).toBeTruthy();
    // Sessions to resume, weakest topics and the week, all from stored results.
    expect(screen.getByRole("link", { name: /Leadership scenario, started/ })).toBeTruthy();
    expect(screen.getByText(/latest score 46, from 2 scored\s+answers/)).toBeTruthy();
    expect(screen.getByText(/2 answers have sample feedback only \(mock mode\), so they are not counted as real/)).toBeTruthy();
    expect(calls.some((c) => c.path === "/progress?days=7")).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Skip Impromptu today" }));
    expect(await screen.findByText("Skipped: Impromptu.")).toBeTruthy();
    expect(within(screen.getAllByRole("listitem").filter((li) => li.querySelector("h3"))[0]).getByText("Skipped")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Start Impromptu after all" })).toBeTruthy();

    const minutes = screen.getByLabelText("Minutes you have today") as HTMLInputElement;
    const rebuild = screen.getByRole("button", { name: "Build the plan again" }) as HTMLButtonElement;
    fireEvent.change(minutes, { target: { value: "5" } });
    expect(rebuild.disabled).toBe(true); // 15 to 120 only
    fireEvent.change(minutes, { target: { value: "30" } });
    fireEvent.click(rebuild);
    expect(await screen.findByText("Today's plan was built again from your results so far.")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST" && c.path === "/plan/today")?.body).toEqual({ minutes: 30 });
  });

  it("adds, re-prioritises and deletes goals", async () => {
    let goals: GoalView[] = [];
    const goal: GoalView = { id: "g1", kind: "topic", ref: "de_cdc", name: "Change data capture",
      target: "Explain it to a CFO", priority: 5, due_date: "2027-01-31",
      progress: { status: "in_progress", topics: 1, practiced_topics: 1, reached_topics: 0, latest_score: 55,
        target_score: 70 } };
    const calls = mockApi({
      ...todayRoutes,
      "GET /plan/today": plan({ items: [baselineItem] }),
      "GET /goals": () => goals,
      "POST /goals": () => {
        goals = [goal];
        return goal;
      },
      "PUT /goals/g1": () => {
        goals = [{ ...goal, priority: 2 }];
        return goals[0];
      },
      "DELETE /goals/g1": () => {
        goals = [];
        return { deleted: true };
      },
    });
    open("/");
    fireEvent.change(await screen.findByLabelText("Topic or area"), { target: { value: "topic:de_cdc" } });
    fireEvent.change(screen.getByLabelText("Priority"), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("What you want to be able to do (optional)"), { target: { value: " Explain it to a CFO " } });
    fireEvent.change(screen.getByLabelText("By when (optional)"), { target: { value: "2027-01-31" } });
    fireEvent.click(screen.getByRole("button", { name: "Save goal" }));
    expect(await screen.findByText(/To use them today, build the plan again/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST" && c.path === "/goals")?.body).toEqual({
      kind: "topic", ref: "de_cdc", priority: 5, target: "Explain it to a CFO", due_date: "2027-01-31",
    });
    const select = (await screen.findByLabelText("Priority of Change data capture")) as HTMLSelectElement;
    expect(select.value).toBe("5");
    expect(screen.getByText("In progress")).toBeTruthy();
    expect(
      screen.getByText("Your latest scored answer on this topic is 55. It counts as reached at 70 or more."),
    ).toBeTruthy();
    fireEvent.change(select, { target: { value: "2" } });
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      kind: "topic", ref: "de_cdc", priority: 2, target: "Explain it to a CFO", due_date: "2027-01-31",
    }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete the goal on Change data capture" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete goal" }));
    expect(await screen.findByText("You have not set any goals.")).toBeTruthy();
    expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/goals/g1?confirm=true");
  });

  it("says where each goal stands, in words, from real results only", async () => {
    const base = { target: "", priority: 3, due_date: null };
    const at = (status: string, extra: Partial<GoalView["progress"]> = {}): GoalView["progress"] => ({
      status, topics: 1, practiced_topics: 0, reached_topics: 0, latest_score: null, target_score: 70, ...extra,
    });
    const goals: GoalView[] = [
      { ...base, id: "g1", kind: "topic", ref: "de_cdc", name: "Change data capture",
        progress: at("reached", { practiced_topics: 1, reached_topics: 1, latest_score: 82 }) },
      { ...base, id: "g2", kind: "topic", ref: "de_lineage", name: "Lineage", progress: at("not_started") },
      { ...base, id: "g3", kind: "topic", ref: "de_quality", name: "Data quality",
        progress: at("in_progress", { practiced_topics: 1 }) },
      { ...base, id: "g4", kind: "domain", ref: "data_engineering", name: "Data engineering",
        progress: at("in_progress", { topics: 5, practiced_topics: 2, reached_topics: 1 }) },
      { ...base, id: "g5", kind: "domain", ref: "leadership", name: "Leadership",
        progress: at("reached", { topics: 4, practiced_topics: 4, reached_topics: 4 }) },
      { ...base, id: "g6", kind: "domain", ref: "cloud", name: "Cloud", progress: at("not_started", { topics: 0 }) },
    ];
    mockApi({ ...todayRoutes, "GET /plan/today": plan({ items: [baselineItem] }), "GET /goals": goals });
    open("/");
    expect(await screen.findByText("Your latest scored answer on this topic is 82.")).toBeTruthy();
    expect(screen.getByText("No real answer on this topic yet.")).toBeTruthy();
    expect(screen.getByText("Practised, but no answer on this topic has an overall score yet.")).toBeTruthy(); // not 0
    expect(screen.getByText("2 of 5 topics practised, 1 at 70 or more on the latest answer.")).toBeTruthy();
    expect(screen.getByText("All 4 topics scored 70 or more on the latest answer.")).toBeTruthy();
    expect(screen.getByText(/No topic in this area has questions yet/)).toBeTruthy();
    expect(screen.getAllByText("Reached")).toHaveLength(2);
    expect(screen.getAllByText("Not started")).toHaveLength(2);
    expect(screen.getByText(/measured on real results only/)).toBeTruthy();
  });

  it("shows a clear message when the plan cannot be loaded", async () => {
    mockApi({ ...todayRoutes, "GET /plan/today": apiError(500, "internal", "Something went wrong on this computer.") });
    open("/");
    expect((await screen.findByRole("alert")).textContent).toBe("Something went wrong on this computer.");
    expect(screen.getByRole("heading", { name: "Today's plan" })).toBeTruthy();
  });
});
