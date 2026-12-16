// Milestone 3 screens: rubric studio, calibration, scoring history and disputes, maintenance in Settings.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../app/App";
import { ScoringHistory } from "./practice/ScoringHistory";
import { BackupSection, CleanupSection } from "./settings/Maintenance";
import { apiError, mockApi } from "../test/mockApi";
import type {
  CalibrationOverview,
  RubricCriterion,
  RubricVersionView,
  ScoringHistory as History,
} from "../types/practice";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const anchors = { "0": "a", "2": "b", "4": "c", "6": "d", "8": "e", "10": "f" };

function criterion(id: string, weight: number, over: Partial<RubricCriterion> = {}): RubricCriterion {
  return {
    id, name: id === "accuracy" ? "Accuracy" : "Structure", description: "What it looks for.", weight,
    judge: id === "accuracy" ? "domain" : "articulation", required: id === "accuracy", voice_only: false,
    critical_error_capable: false, may_be_inapplicable: false, evidence: ["transcript"], anchors: { ...anchors },
    ...over,
  };
}

function version(over: Partial<RubricVersionView> = {}): RubricVersionView {
  const criteria = [criterion("accuracy", 60), criterion("structure", 40)];
  return {
    rubric_id: "technical", version: "0.1.2", status: "draft", origin: "studio", parent_version: "0.1.1",
    hash: "a".repeat(64), published_at: null, updated_at: "2026-12-10T15:00:00+00:00", runs: 0, active: false,
    editable: true, problem_count: 0, problems: [], changes: ["accuracy: weight 50 to 60"],
    definition: {
      id: "technical", version: "0.1.2", status: "draft", name: "Technical", modes: ["technical_deep_dive"],
      scope: "turn", criteria, critical_error_cap: null, notes: "", publish_min_coverage: 0.7, role_weights: {},
    },
    ...over,
  };
}

const calibration: CalibrationOverview = {
  dataset_version: "0.1.0", note: "Expected scores are drafts.", cases: [], problems: [], default_repeats: 3,
  max_repeats: 5, gateway_mode: "mock", running: false, runs: [],
};

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("rubric studio", () => {
  it("checks the weights as you type and only offers publishing for a saved draft that passes", async () => {
    const calls = mockApi({
      "GET /rubrics/technical/versions/0.1.2": version(),
      "GET /calibration": calibration,
      "PUT /rubrics/technical/drafts/0.1.2": () =>
        version({ problems: ["weights must sum to 100 (got 110)"], problem_count: 1 }),
    });
    renderAt("/rubrics/technical/0.1.2");
    expect(await screen.findByText(/The weights add up to 100\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Publish version 0.1.2" })).toBeTruthy();

    const weights = screen.getAllByLabelText("Weight (share of 100)");
    fireEvent.change(weights[0], { target: { value: "70" } });
    expect(screen.getByText(/add up to 110; they must add up to 100 \(remove 10\)/)).toBeTruthy();
    expect(screen.getByText("Weights off")).toBeTruthy();
    // Unsaved changes: publishing waits for a save.
    expect(screen.queryByRole("button", { name: "Publish version 0.1.2" })).toBeNull();
    expect(screen.getByText("Save the draft before publishing it.")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await screen.findByText(/1 thing\(s\) still stop it from being published/);
    const saved = calls.find((c) => c.method === "PUT")!;
    expect(saved.body).toMatchObject({ base_hash: "a".repeat(64), criteria: [{ weight: 70 }, { weight: 40 }] });
    expect(screen.getByText("weights must sum to 100 (got 110)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Publish version 0.1.2" })).toBeNull();
  });

  it("publishes only after an in-place confirmation, with the loaded hash", async () => {
    const calls = mockApi({
      "GET /rubrics/technical/versions/0.1.2": version(),
      "GET /calibration": calibration,
      "POST /rubrics/technical/publish": () =>
        version({ status: "published", editable: false, active: true, published_at: "2026-12-10T16:00:00+00:00" }),
    });
    renderAt("/rubrics/technical/0.1.2");
    fireEvent.click(await screen.findByRole("button", { name: "Publish version 0.1.2" }));
    const confirm = screen.getByRole("group", { name: "Confirm: Publish version 0.1.2" });
    expect(within(confirm).getByText(/Every result already stored keeps the version it was scored with/)).toBeTruthy();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.click(within(confirm).getByRole("button", { name: "Publish version 0.1.2" }));
    await screen.findByText(/is published\. New answers are scored with it/);
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      version: "0.1.2",
      base_hash: "a".repeat(64),
      confirm: true,
    });
    expect(screen.getByRole("button", { name: "Make an editable copy" })).toBeTruthy();
  });

  it("opens the existing draft when a copy is refused because one is open", async () => {
    mockApi({
      "GET /rubrics/technical/versions/0.1.1": version({
        version: "0.1.1", status: "published", editable: false, active: true, origin: "seed", parent_version: null,
        changes: [],
      }),
      "GET /rubrics/technical/versions/0.1.2": version(),
      "GET /calibration": calibration,
      "POST /rubrics/technical/drafts": () =>
        new Response(
          JSON.stringify({
            code: "draft_exists", message: "Version 0.1.2 is still a draft.", retryable: false, request_id: null,
            details: { version: "0.1.2" },
          }),
          { status: 409 },
        ),
    });
    renderAt("/rubrics/technical/0.1.1");
    fireEvent.click(await screen.findByRole("button", { name: "Make an editable copy" }));
    expect(await screen.findByRole("button", { name: "Save draft" })).toBeTruthy();
  });

  it("needs the plan-usage box ticked before a real calibration run starts", async () => {
    const calls = mockApi({
      "GET /calibration": { ...calibration, gateway_mode: "sdk" },
      "POST /calibration/plan": {
        dataset_version: "0.1.0", case_ids: ["c1", "c2"], repeats: 3, gateway_mode: "sdk", needs_confirmation: true,
        model_calls: 12, rubrics: { technical: { version: "0.1.1", status: "published", hash: "x" } },
      },
      "POST /calibration/runs": () => ({}),
    });
    renderAt("/rubrics/calibration");
    fireEvent.click(await screen.findByRole("button", { name: "Check what this run would do" }));
    expect(await screen.findByText(/About 12 model calls to your model provider/)).toBeTruthy();
    const startButton = screen.getByRole("button", { name: "Start the run" }) as HTMLButtonElement;
    expect(startButton.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/I understand this makes about 12 model calls/));
    fireEvent.click(startButton);
    await waitFor(() => expect(calls.some((c) => c.path === "/calibration/runs")).toBe(true));
    expect(calls.find((c) => c.path === "/calibration/runs")!.body).toMatchObject({ confirm_real_calls: true });
  });
});

function history(over: Partial<History> = {}): History {
  return {
    attempt_id: "a1", rubric_id: "technical", gateway_mode: "mock", disputes_left: 3, dispute_min_chars: 10,
    dispute_max_chars: 1000, disputes: [],
    versions: [
      { version: "0.1.1", status: "published", active: true },
      { version: "0.1.0", status: "published", active: false },
    ],
    runs: [
      {
        run_id: "r1", attempt_id: "a1", created_at: "2026-12-10T15:00:00+00:00", status: "completed",
        trigger: "first", current: true, is_fixture: true, rubric_id: "technical", rubric_version: "0.1.1",
        role_level: null, final: 62, coverage: 1, published: true, cap_applied: false, judge: "mock",
        transcript_revision: 1, error_code: null, error_message: null, invalidated_reason: null, dispute_id: null,
      },
    ],
    ...over,
  };
}

describe("scoring history", () => {
  it("disputes one criterion with a note and keeps the questioned result", async () => {
    const calls = mockApi({
      "GET /attempts/a1/runs": history(),
      "POST /attempts/a1/disputes": () => history({ disputes_left: 2 }),
    });
    const started = vi.fn();
    render(
      <ScoringHistory
        attemptId="a1"
        criteria={[{ id: "accuracy", name: "Accuracy" }]}
        busy={false}
        onStarted={started}
      />,
    );
    expect(await screen.findByText("First scoring")).toBeTruthy();
    expect(screen.getByText(/62 \(sample\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Dispute this result" }));
    fireEvent.change(screen.getByLabelText("What you are disputing"), { target: { value: "accuracy" } });
    const send = screen.getByRole("button", { name: "Send the dispute" }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText(/Your note/), { target: { value: "too short" } });
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Your note/), {
      target: { value: "  I named the unique constraint in my last sentence.  " },
    });
    fireEvent.click(send);
    await waitFor(() => expect(started).toHaveBeenCalled());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      run_id: "r1",
      criterion_id: "accuracy",
      reason: "I named the unique constraint in my last sentence.",
    });
  });

  it("scores again with an older version and says nothing is replaced", async () => {
    const calls = mockApi({
      "GET /attempts/a1/runs": history(),
      "POST /attempts/a1/rescore": () => history(),
    });
    render(<ScoringHistory attemptId="a1" criteria={[]} busy={false} onStarted={() => undefined} />);
    expect(await screen.findByText(/keeps every earlier one exactly as it was/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Rubric version"), { target: { value: "0.1.0" } });
    fireEvent.click(screen.getByRole("button", { name: "Score again" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ rubric_version: "0.1.0" });
  });

  it("shows nothing it may not show while feedback is held", async () => {
    mockApi({ "GET /attempts/a1/runs": apiError(409, "feedback_deferred", "Feedback comes when you finish.") });
    render(<ScoringHistory attemptId="a1" criteria={[]} busy={false} onStarted={() => undefined} />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByText("Scoring history")).toBeNull();
  });
});

describe("maintenance", () => {
  it("makes a backup and shows the Terminal commands to restore it", async () => {
    const listing = (n: number) => ({
      folder: "/data/backups",
      restore_command: 'make restore ARGS="--from /data/backups/20261210-150000 --to ~/articulaite-restored"',
      start_command: "ARTICULAITE_DATA_DIR=~/articulaite-restored make start",
      backups: Array.from({ length: n }, () => ({
        name: "20261210-150000", created_at: "2026-12-10T15:00:00+00:00", app_version: "0.3.0",
        schema_revision: "0006", recordings_included: true, recordings_missing: 0, counts: {}, files: 4,
        bytes: 2_500_000, restorable: true,
      })),
    });
    const calls = mockApi({ "GET /backups": listing(0), "POST /backups": () => listing(1) });
    render(<BackupSection />);
    expect(await screen.findByText("No backups yet.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Include recordings (larger)"));
    fireEvent.click(screen.getByRole("button", { name: "Make a backup now" }));
    expect(await screen.findByText(/2\.4 MB, 4 file\(s\), with recordings/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ include_recordings: true });
    expect(screen.getByText(/make restore ARGS=/)).toBeTruthy();
    expect(screen.getByText("ARTICULAITE_DATA_DIR=~/articulaite-restored make start")).toBeTruthy();
  });

  it("says when the SDK transcripts could not be counted", async () => {
    mockApi({ "POST /data/cleanup": { orphan_files_deleted: 2, sdk_transcripts_deleted: null } });
    render(<CleanupSection />);
    fireEvent.click(screen.getByRole("button", { name: "Clean up now" }));
    expect(await screen.findByText(/2 leftover file\(s\) and an unknown number of SDK transcripts/)).toBeTruthy();
  });

  it("counts the spoken questions it removed", async () => {
    mockApi({ "POST /data/cleanup": { orphan_files_deleted: 0, sdk_transcripts_deleted: 1, voice_clips_deleted: 4 } });
    render(<CleanupSection />);
    fireEvent.click(screen.getByRole("button", { name: "Clean up now" }));
    expect(await screen.findByText("Deleted 0 leftover file(s) and 1 SDK transcript(s), and 4 spoken question(s).")).toBeTruthy();
  });
});
