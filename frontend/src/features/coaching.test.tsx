// Milestone 2a screens: interviewer choice, presentation rehearsal, interview lab,
// profile and story bank, topic catalogs.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../app/App";
import { mockApi, type Call } from "../test/mockApi";
import type {
  DomainView,
  FactView,
  ModeView,
  PlanView,
  ProfileView,
  QuestionView,
  SessionView,
  StoryView,
} from "../types/practice";

const base = {
  default_minutes: 15, delayed_feedback: false, feedback_choice: false, answer_seconds: [], follow_ups: true,
  topics: [], question_count: 8,
};
const modes: ModeView[] = [
  { ...base, id: "leadership_scenario", label: "Leadership scenario", summary: "Decisions.", persona_label: "CTO",
    personas: [{ id: "cto", label: "CTO" }, { id: "skeptical_peer", label: "Sceptical peer" }], presentation: false },
  { ...base, id: "presentation_rehearsal", label: "Presentation rehearsal", summary: "Rehearse.", follow_ups: false,
    persona_label: "Coach", personas: [{ id: "coach", label: "Coach" }], presentation: true, question_count: 0 },
];

const session: SessionView = {
  id: "s1", mode: "presentation_rehearsal", mode_label: "Presentation rehearsal", persona_label: "Coach",
  plan_id: null, status: "ACTIVE", difficulty: 3, topic: null, gateway_mode: "mock", feedback_policy: "immediate",
  feedback_deferred: false, answer_seconds: null, duration_target_s: 300, active_seconds: 0,
  created_at: "2026-12-10T15:00:00+00:00", ended_at: null, questions_remaining: 0, follow_up_available: false,
  next_kind: null, last_event_sequence: 2, role_level: "senior",
  presentation: {
    title: "Lakehouse update", purpose: "Get approval for phase two", audience: "finance leaders",
    outline: "1. Why\n2. What is left", has_slide_text: false, target_seconds: 300,
  },
  usage: { session_used_usd_estimate: 0, session_cap_usd_estimate: 2, day_used_usd_estimate: 0, day_cap_usd_estimate: 10 },
  turns: [{
    id: "t1", ordinal: 1, status: "QUESTION_READY", question_text: "Present “Lakehouse update” to finance leaders.",
    objectives: ["Achieve your purpose"], question_id: null, kind: "presentation", is_follow_up: false,
    persona_label: "Coach", answer_seconds: null, difficulty: 3, rubric_id: "presentation", active_attempt_id: null, role_level: null,
    attempts: [],
  }],
};

const taxonomy: DomainView[] = [
  { id: "data_engineering", name: "Data engineering", kind: "technical",
    topics: [{ id: "de_cdc", name: "Change data capture" }, { id: "de_lineage", name: "Lineage" }] },
  { id: "behavioral", name: "Behavioral", kind: "behavioral", topics: [{ id: "beh_conflict", name: "Conflict" }] },
];

function coverage(over: Partial<PlanView["competencies"][number]["coverage"]> = {}) {
  return {
    topic_id: "x", status: "not_asked", planned_questions: 1, asked: 0, answers: 0, score: null, scored_answers: 0,
    is_fixture: false, note: "Planned but not asked yet.", ...over,
  };
}

const plan: PlanView = {
  id: "p1", target_role: "Engineering Manager", role_level: "Director", style: "panel", minutes: 45, difficulty: 3,
  created_at: "2026-12-10T15:00:00+00:00", competency_count: 2, question_count: 2, session_count: 1,
  mapper: "keywords", is_fixture: false, notes: [], job_description: "Build pipelines with CDC. Handle conflict.",
  competencies: [
    { topic_id: "de_cdc", name: "Change data capture", domain_id: "data_engineering", domain_name: "Data engineering",
      kind: "technical", importance: 3, requirement: "Build pipelines with CDC.", source: "keywords",
      bank_questions: 1, stories: [],
      coverage: coverage({ topic_id: "de_cdc", status: "assessed", asked: 1, answers: 2, score: 62, scored_answers: 2,
        note: "Scored below 70. Practise this again." }) },
    { topic_id: "beh_conflict", name: "Conflict", domain_id: "behavioral", domain_name: "Behavioral",
      kind: "behavioral", importance: 2, requirement: "Handle conflict.", source: "keywords", bank_questions: 1,
      stories: [], coverage: coverage({ topic_id: "beh_conflict" }) },
  ],
  slots: [
    { id: "s1", kind: "seed", competency_id: "de_cdc", competency_name: "Change data capture",
      persona_label: "Data engineering director", question_mode: "technical_deep_dive", difficulty: 3,
      rubric_id: "technical" },
    { id: "s2", kind: "generated", competency_id: "beh_conflict", competency_name: "Conflict",
      persona_label: "Hiring manager", question_mode: null, difficulty: 3, rubric_id: "behavioral" },
  ],
  sessions: [{ id: "s9", status: "COMPLETED", created_at: "2026-12-10T16:00:00+00:00", ended_at: null, answered_count: 2 }],
  readiness: {
    finished_sessions: 1,
    gaps: [
      { topic_id: "de_cdc", name: "Change data capture", importance: 3, reason: "Scored below 70. Practise this again." },
      { topic_id: "beh_conflict", name: "Conflict", importance: 2, reason: "Planned but not asked yet." },
    ],
  },
};

function open(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function posted(calls: Call[], path: string): unknown {
  return calls.find((c) => c.method === "POST" && c.path === path)?.body;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("practice setup", () => {
  it("lets you choose who interviews you", async () => {
    const calls = mockApi({ "GET /modes": modes, "POST /sessions": session, "GET /sessions/s1": session });
    open("/practice/new");
    const who = (await screen.findByLabelText("Interviewer")) as HTMLSelectElement;
    expect(within(who).getByRole("option", { name: "CTO (usual for this mode)" })).toBeTruthy();
    fireEvent.change(who, { target: { value: "skeptical_peer" } });
    fireEvent.click(screen.getByRole("button", { name: "Start session" }));
    await waitFor(() => expect(posted(calls, "/sessions")).toBeTruthy());
    expect(posted(calls, "/sessions")).toMatchObject({ mode: "leadership_scenario", persona: "skeptical_peer" });
  });

  it("asks what you are presenting before a rehearsal and shows your plan beside the recorder", async () => {
    const calls = mockApi({ "GET /modes": modes, "POST /sessions": session, "GET /sessions/s1": session });
    open("/practice/new");
    fireEvent.click(await screen.findByLabelText(/Presentation rehearsal/));
    expect(screen.queryByLabelText("Interviewer")).toBeNull();
    expect(screen.queryByLabelText(/Difficulty/)).toBeNull();
    const start = screen.getByRole("button", { name: "Start session" }) as HTMLButtonElement;
    expect(start.disabled).toBe(true); // title, purpose and audience come first
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Lakehouse update" } });
    fireEvent.change(screen.getByLabelText(/Purpose/), { target: { value: "Get approval for phase two" } });
    fireEvent.change(screen.getByLabelText("Audience"), { target: { value: "finance leaders" } });
    fireEvent.change(screen.getByLabelText(/Target length/), { target: { value: "7" } });
    expect(start.disabled).toBe(false);
    fireEvent.click(start);
    await waitFor(() => expect(posted(calls, "/sessions")).toBeTruthy());
    expect(posted(calls, "/sessions")).toMatchObject({
      mode: "presentation_rehearsal",
      presentation: { title: "Lakehouse update", purpose: "Get approval for phase two", audience: "finance leaders",
        target_minutes: 7 },
    });
    expect(await screen.findByRole("heading", { name: /Present “Lakehouse update”/ })).toBeTruthy();
    expect(screen.getByText("Get approval for phase two")).toBeTruthy();
    expect(screen.getByText(/1\. Why/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ask me a follow-up" })).toBeNull();
  });
});

describe("interview lab", () => {
  it("builds a plan from a pasted job description and shows where every requirement came from", async () => {
    const calls = mockApi({
      "GET /interviews/plans": [],
      "GET /settings": { gateway_mode: "mock" },
      "POST /interviews/plans": plan,
      "GET /interviews/plans/p1": plan,
      "POST /interviews/plans/p1/sessions": { ...session, id: "s2", plan_id: "p1" },
      "GET /sessions/s2": { ...session, id: "s2", plan_id: "p1" },
    });
    open("/interviews");
    const build = (await screen.findByRole("button", { name: "Build interview plan" })) as HTMLButtonElement;
    expect(build.disabled).toBe(true);
    // In mock mode nothing offers to send the text to a model.
    expect(screen.queryByLabelText(/Also ask the model/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Target role"), { target: { value: "Engineering Manager" } });
    fireEvent.change(screen.getByLabelText("Job description"), {
      target: { value: "Build pipelines with CDC from operational systems. Handle conflict across teams." },
    });
    fireEvent.click(screen.getByLabelText(/A panel/));
    fireEvent.click(build);
    expect(await screen.findByRole("heading", { name: "Interview plan: Engineering Manager (Director)" })).toBeTruthy();
    expect(posted(calls, "/interviews/plans")).toMatchObject({ style: "panel", minutes: 45, use_model: false });

    const table = within(screen.getByRole("table", { name: /Competencies found/ }));
    const cdc = within(table.getByRole("row", { name: /Change data capture/ }));
    expect(cdc.getByText("Build pipelines with CDC.")).toBeTruthy(); // the quoted line
    expect(cdc.getByText("Central")).toBeTruthy();
    expect(cdc.getByText("Assessed: 62 of 100 over 2 answers")).toBeTruthy();
    const conflict = within(table.getByRole("row", { name: /Conflict/ }));
    expect(conflict.getByText("Not asked yet")).toBeTruthy();
    expect(conflict.getByText(/No story prepared for this yet/)).toBeTruthy();
    expect(screen.getByText(/asked by Data engineering director/)).toBeTruthy();
    expect(screen.getByText(/the interviewer writes one when you get there/)).toBeTruthy();
    const gaps = within(screen.getByRole("heading", { name: "Readiness gaps" }).nextElementSibling as HTMLElement);
    expect(gaps.getAllByRole("listitem")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Start this interview" }));
    expect(await screen.findByRole("group", { name: "Session controls" })).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.path === "/interviews/plans/p1/sessions")).toBe(true);
  });

  it("says exactly what is sent when Claude is asked to read the job description", async () => {
    const calls = mockApi({
      "GET /interviews/plans": [],
      "GET /settings": { gateway_mode: "sdk" },
      "POST /interviews/plans": plan,
      "GET /interviews/plans/p1": plan,
    });
    open("/interviews");
    const ask = (await screen.findByLabelText(/Also ask the model to read the job description/)) as HTMLInputElement;
    expect(ask.checked).toBe(false); // off unless you choose it
    expect(screen.getByText(/The text stays on this computer unless you tick the box below\./)).toBeTruthy();
    expect(screen.getByText(/That request carries your target role\./)).toBeTruthy();
    expect(screen.getByText(/Without the box, no part of the job description is sent\./)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Target role"), { target: { value: "Engineering Manager" } });
    fireEvent.change(screen.getByLabelText("Job description"), {
      target: { value: "Build pipelines with CDC from operational systems. Handle conflict across teams." },
    });
    fireEvent.click(ask);
    fireEvent.click(screen.getByRole("button", { name: "Build interview plan" }));
    await screen.findByRole("heading", { name: "Interview plan: Engineering Manager (Director)" });
    expect(posted(calls, "/interviews/plans")).toMatchObject({ use_model: true });
  });
});

describe("profile and stories", () => {
  it("adds facts as drafts, asks before sharing them, and shows what a story still lacks", async () => {
    let profile: ProfileView = {
      display_name: "", target_roles: [], interests: [], goals: [], share_with_coach: false, facts_confirmed: 0,
      facts_draft: 0, facts_rejected: 0,
    };
    let facts: FactView[] = [];
    const story: StoryView = {
      id: "st1", title: "Migration order conflict", situation: "Two teams disagreed.", task: "", action: "",
      result: "", fact_ids: [], tags: ["beh_conflict"], revision: 1,
      gaps: ["The result is not written yet.", "No fact is linked to this story yet."],
    };
    const calls = mockApi({
      "GET /profile": () => profile,
      "GET /profile/facts": () => facts,
      "GET /profile/stories": [story],
      "GET /taxonomy": taxonomy,
      "PUT /profile": (c: Call) => (profile = { ...profile, ...(c.body as Partial<ProfileView>) }),
      "POST /profile/facts": (c: Call) => {
        const fact = { id: "f1", statement: (c.body as { statement: string }).statement, status: "draft", confirmed_at: null };
        facts = [fact];
        profile = { ...profile, facts_draft: 1 };
        return fact;
      },
      "PUT /profile/facts/f1": (c: Call) => {
        facts = [{ ...facts[0], status: (c.body as { status: string }).status, confirmed_at: "2026-12-10T15:00:00+00:00" }];
        profile = { ...profile, facts_draft: 0, facts_confirmed: 1 };
        return facts[0];
      },
    });
    open("/profile");
    expect(await screen.findByText("0 confirmed, 0 draft, 0 rejected.")).toBeTruthy();
    const share = screen.getByLabelText("Let the coach use my confirmed facts") as HTMLInputElement;
    expect(share.checked).toBe(false); // sharing is off until the user turns it on
    fireEvent.change(screen.getByLabelText("New fact, in your own words"), {
      target: { value: "Led a team of 12 data engineers." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add fact" }));
    const list = within(await screen.findByRole("list", { name: "Career facts" }));
    expect(list.getByText("Draft: not confirmed")).toBeTruthy();
    fireEvent.click(list.getByRole("button", { name: "Confirm" }));
    expect(await list.findByText("Confirmed by you")).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT" && c.path === "/profile/facts/f1")?.body).toEqual({ status: "confirmed" });

    fireEvent.click(share);
    expect(await screen.findByText("The coach may now use your confirmed facts.")).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT" && c.path === "/profile")?.body).toEqual({ share_with_coach: true });

    const stories = within(screen.getByRole("list", { name: "Stories" }));
    expect(stories.getByText("The result is not written yet.")).toBeTruthy();
    expect(stories.getByText(/Conflict · 0 linked facts/)).toBeTruthy();
    fireEvent.click(stories.getByRole("button", { name: "Edit story" }));
    expect((screen.getByLabelText("Story title") as HTMLInputElement).value).toBe("Migration order conflict");
    expect((screen.getByLabelText(/^Result/) as HTMLTextAreaElement).value).toBe(""); // never filled in for you
    expect((screen.getByLabelText("Conflict") as HTMLInputElement).checked).toBe(true);
  });
});

describe("topic catalogs", () => {
  const questions: QuestionView[] = [
    { id: "de_cdc_out_of_order", version: "0.1.0", mode: "technical_deep_dive", topic: "CDC", domain: "data_engineering",
      tags: ["de_cdc"], difficulty: 4, status: "draft", basis: "conceptual", answer_seconds: null, role_level: "senior", role_variants: [],
      body: "Change events arrive out of order. What do you do?" },
    { id: "beh_conflict_peer", version: "0.1.0", mode: "behavioral_interview", topic: "Conflict", domain: "behavioral",
      tags: ["beh_conflict"], difficulty: 3, status: "draft", basis: "conceptual", answer_seconds: null, role_level: "senior", role_variants: [],
      body: "Tell me about a disagreement with a peer." },
  ];

  it("lists technical questions by topic and starts the one you pick", async () => {
    const calls = mockApi({
      "GET /taxonomy": taxonomy,
      "GET /questions": questions,
      "GET /modes": modes,
      "POST /sessions": session,
      "GET /sessions/s1": session,
    });
    open("/technical");
    expect(await screen.findByRole("heading", { name: "Change data capture" })).toBeTruthy();
    expect(screen.getByText("No seed question on this topic yet.")).toBeTruthy(); // Lineage
    expect(screen.queryByText("Tell me about a disagreement with a peer.")).toBeNull(); // not technical
    expect(screen.getByText(/draft answer key, conceptual \(no verified source\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Practise this question: Change events arrive/ }));
    await waitFor(() => expect(posted(calls, "/sessions")).toBeTruthy());
    expect(posted(calls, "/sessions")).toEqual({
      mode: "technical_deep_dive", question_id: "de_cdc_out_of_order", difficulty: 4,
    });
  });

  it("puts leadership and behavioral questions in the executive gym", async () => {
    mockApi({ "GET /taxonomy": taxonomy, "GET /questions": questions, "GET /modes": modes });
    open("/leadership");
    expect(await screen.findByText("Tell me about a disagreement with a peer.")).toBeTruthy();
    expect(screen.queryByText("Change events arrive out of order. What do you do?")).toBeNull();
  });
});
