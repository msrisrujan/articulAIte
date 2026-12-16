import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { CalibrationOverview, CalibrationPlan, CalibrationRun } from "../../types/practice";
import { TargetTable } from "./RubricVersionPage";
import { dateTime, weightText } from "./labels";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const RUN_STATUS: Record<string, string> = {
  queued: "Waiting to start",
  running: "Running",
  completed: "Finished",
  stopped: "Stopped",
  failed: "Failed",
};

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

function sampleNote(run: Pick<CalibrationRun, "is_fixture" | "gateway_mode">): string {
  return run.is_fixture || run.gateway_mode === "mock"
    ? "Sample judges (mock mode): these numbers show the measures work, not how the real judges do."
    : "Real judges from your model provider.";
}

/** Run sample answers with expected scores through the judges; see how steady and close they are. */
export function CalibrationPage() {
  const [params] = useSearchParams();
  const [overview, setOverview] = useState<CalibrationOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [repeats, setRepeats] = useState(3);
  const [rubricId, setRubricId] = useState(params.get("rubric") ?? "");
  const [version, setVersion] = useState(params.get("version") ?? "");
  const [plan, setPlan] = useState<CalibrationPlan | null>(null);
  const [agreed, setAgreed] = useState(false);

  const load = useCallback(() => {
    apiGet<CalibrationOverview>("/calibration")
      .then((o) => {
        setOverview(o);
        setRepeats((r) => Math.min(r, o.max_repeats));
      })
      .catch((e: unknown) => setError(message(e, "Could not load calibration.")));
  }, []);

  useEffect(load, [load]);

  // While a run is under way, refresh the list every few seconds.
  useEffect(() => {
    if (!overview?.running) return;
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, [overview?.running, load]);

  const body = () => ({
    repeats,
    rubric_id: rubricId || null,
    rubric_version: rubricId && version ? version : null,
  });

  async function check() {
    setBusy(true);
    setError(null);
    setAgreed(false);
    try {
      setPlan(await apiPost<CalibrationPlan>("/calibration/plan", body()));
    } catch (e) {
      setPlan(null);
      setError(message(e, "Could not work out the run."));
    } finally {
      setBusy(false);
    }
  }

  async function start() {
    setBusy(true);
    setError(null);
    try {
      await apiPost<CalibrationRun>("/calibration/runs", {
        ...body(),
        confirm_real_calls: agreed,
      });
      setPlan(null);
      setAgreed(false);
      setStatus("Calibration run started. This page updates while it runs.");
      load();
    } catch (e) {
      setError(message(e, "Could not start the run."));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(id: string) {
    setBusy(true);
    try {
      await apiPost<CalibrationRun>(`/calibration/runs/${id}/cancel`);
      setStatus("The run will stop after the pass in progress. What it measured so far is kept.");
      load();
    } catch (e) {
      setError(message(e, "Could not stop the run."));
    } finally {
      setBusy(false);
    }
  }

  const rubrics = [...new Set(overview?.cases.map((c) => c.rubric_id) ?? [])].sort();
  const real = overview !== null && overview.gateway_mode !== "mock";

  return (
    <section aria-labelledby="page-title" className="stack">
      <p>
        <Link to="/rubrics">Rubric studio</Link>
      </p>
      <h1 id="page-title">Calibration</h1>
      <p>
        Calibration runs built-in sample answers, each with the scores a person would expect, through the judges several
        times. It shows how much a score moves between repeats (repeatability) and how far it is from what was expected
        (discrepancy). Only the sample answers are sent, never yours.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p className="notice" role="status">
        {status ?? ""}
      </p>
      {!overview && !error && <p>Loading…</p>}
      {overview && (
        <>
          <p className="muted">{overview.note}</p>
          {overview.problems.length > 0 && (
            <div className="card">
              <p>Some cases cannot run with the current rubrics and questions:</p>
              <ul>
                {overview.problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </div>
          )}

          <form
            className="card stack"
            aria-labelledby="new-run"
            onSubmit={(e) => {
              e.preventDefault();
              void check();
            }}
          >
            <h2 id="new-run">New run</h2>
            <div className="row">
              <label>
                Repeats per case
                <Input
                  type="number"
                  min={1}
                  max={overview.max_repeats}
                  value={repeats}
                  onChange={(e) => {
                    setRepeats(Number(e.target.value));
                    setPlan(null);
                  }}
                />
              </label>
              <label>
                Rubric
                <NativeSelect
                  value={rubricId}
                  onChange={(e) => {
                    setRubricId(e.target.value);
                    setVersion("");
                    setPlan(null);
                  }}
                >
                  <option value="">All rubrics (versions in use)</option>
                  {rubrics.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              {rubricId && (
                <label>
                  Version (empty for the one in use)
                  <Input
                    type="text"
                    inputMode="decimal"
                    pattern="\d{1,4}\.\d{1,4}\.\d{1,4}"
                    placeholder="for example 0.1.2"
                    value={version}
                    onChange={(e) => {
                      setVersion(e.target.value.trim());
                      setPlan(null);
                    }}
                  />
                </label>
              )}
            </div>
            <div className="row">
              <Button type="submit" disabled={busy || overview.running}>
                Check what this run would do
              </Button>
              {overview.running && <span className="muted">A run is already under way.</span>}
            </div>
            {plan && (
              <div className="stack">
                <p>
                  {plan.case_ids.length} case(s), {plan.repeats} repeat(s) each, with{" "}
                  {Object.entries(plan.rubrics)
                    .map(([id, r]) => `${id} ${r.version} (${r.status})`)
                    .join(", ")}
                  .{" "}
                  {real
                    ? `About ${plan.model_calls} model calls to your model provider.`
                    : "Mock mode: no model is called and the results are sample data."}
                </p>
                {plan.needs_confirmation && (
                  <label className="row">
                    <Input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />I understand
                    this makes about {plan.model_calls} model calls to my model provider
                  </label>
                )}
                <Button
                  type="button"
                  className="primary"
                  disabled={busy || (plan.needs_confirmation && !agreed)}
                  onClick={() => void start()}
                >
                  Start the run
                </Button>
              </div>
            )}
          </form>

          <h2>Runs</h2>
          {overview.runs.length === 0 && <p className="muted">No runs yet.</p>}
          {overview.runs.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption className="sr-only">Calibration runs, newest first</caption>
                <thead>
                  <tr>
                    <th scope="col">Started</th>
                    <th scope="col">Status</th>
                    <th scope="col">Judges</th>
                    <th scope="col">Cases done</th>
                    <th scope="col">Rubrics</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {overview.runs.map((r) => (
                    <tr key={r.id}>
                      <th scope="row">
                        <Link to={`/rubrics/calibration/${r.id}`}>{r.created_at ? dateTime(r.created_at) : r.id}</Link>
                      </th>
                      <td>{RUN_STATUS[r.status] ?? r.status}</td>
                      <td>{r.is_fixture || r.gateway_mode === "mock" ? "Sample (mock)" : "Real"}</td>
                      <td>
                        {r.cases_done} of {r.cases_planned}
                      </td>
                      <td>
                        {Object.entries(r.rubrics)
                          .map(([id, v]) => `${id} ${v.version}`)
                          .join(", ")}
                      </td>
                      <td>
                        {(r.status === "running" || r.status === "queued") && !r.cancel_requested && (
                          <Button type="button" disabled={busy} onClick={() => void cancel(r.id)}>
                            Stop
                          </Button>
                        )}
                        {r.cancel_requested && r.status === "running" && "Stopping…"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <details>
            <summary>The {overview.cases.length} sample cases</summary>
            <div className="table-scroll">
              <table>
                <caption className="sr-only">Calibration cases</caption>
                <thead>
                  <tr>
                    <th scope="col">Case</th>
                    <th scope="col">What it tests</th>
                    <th scope="col">Rubric</th>
                    <th scope="col">Expected scores</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.cases.map((c) => (
                    <tr key={c.id}>
                      <th scope="row">{c.title}</th>
                      <td>{c.tests}</td>
                      <td>{c.rubric_id}</td>
                      <td>{c.expected_review === "reviewed" ? "Reviewed by a person" : "Draft, not yet reviewed"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}

interface CaseResult {
  case_id: string;
  must_not_pass?: boolean;
  measures: {
    finals: (number | null)[];
    final_range: number | null;
    false_pass: boolean;
    criteria: {
      id: string;
      median: number | null;
      range: number | null;
      in_range: boolean | null;
      status_match: boolean | null;
    }[];
  };
}

/** One calibration run with its targets, repeatability, discrepancy and per-case results. */
export function CalibrationRunPage() {
  const { runId = "" } = useParams();
  const [run, setRun] = useState<CalibrationRun | null>(null);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    apiGet<CalibrationRun>(`/calibration/runs/${runId}`)
      .then(setRun)
      .catch((e: unknown) => setError(message(e, "Could not load this run.")));
  }, [runId]);

  useEffect(() => {
    load();
    apiGet<CalibrationOverview>("/calibration")
      .then((o) => setTitles(Object.fromEntries(o.cases.map((c) => [c.id, c.title]))))
      .catch(() => setTitles({}));
  }, [load]);

  useEffect(() => {
    if (!run || (run.status !== "running" && run.status !== "queued")) return;
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, [run, load]);

  const summary = run?.summary as
    | {
        repeatability?: Record<string, number | null>;
        discrepancy?: Record<string, number | null>;
      }
    | null
    | undefined;
  const results = (run?.results ?? []) as unknown as CaseResult[];
  const num = (n: number | null | undefined) => (n == null ? "Not measured" : weightText(Math.round(n * 100) / 100));
  const share = (n: number | null | undefined) => (n == null ? "Not measured" : `${Math.round(n * 100)}%`);

  return (
    <section aria-labelledby="page-title" className="stack">
      <p>
        <Link to="/rubrics/calibration">Calibration</Link>
      </p>
      <h1 id="page-title">Calibration run{run?.created_at ? `, ${dateTime(run.created_at)}` : ""}</h1>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {run && (
        <>
          <p role="status">
            {RUN_STATUS[run.status] ?? run.status}: {run.cases_done} of {run.cases_planned} cases, {run.repeats}{" "}
            repeat(s) each. {sampleNote(run)}
          </p>
          <p className="muted">
            Rubrics:{" "}
            {Object.entries(run.rubrics)
              .map(([id, v]) => `${id} ${v.version} (${v.status})`)
              .join(", ")}
            . Data set {run.dataset_version}.
          </p>
          {run.summary && (
            <>
              <h2>Targets</h2>
              <TargetTable summary={run.summary} />
              <h2>Repeatability</h2>
              <dl>
                <dt>Median spread of a criterion score across repeats</dt>
                <dd>{num(summary?.repeatability?.median_range)} (out of 10)</dd>
                <dt>Largest spread</dt>
                <dd>{num(summary?.repeatability?.max_range)}</dd>
                <dt>Critical error flagged the same way every repeat</dt>
                <dd>{share(summary?.repeatability?.critical_error_agreement)}</dd>
              </dl>
              <h2>Discrepancy from expected scores</h2>
              <dl>
                <dt>Median distance from the expected score</dt>
                <dd>{num(summary?.discrepancy?.median_abs_diff)} (out of 10)</dd>
                <dt>Largest distance</dt>
                <dd>{num(summary?.discrepancy?.max_abs_diff)}</dd>
                <dt>Scores inside the expected range</dt>
                <dd>{share(summary?.discrepancy?.within_expected_range)}</dd>
                <dt>Expected statuses matched (for example “not enough evidence”)</dt>
                <dd>{share(summary?.discrepancy?.expected_status_matched)}</dd>
              </dl>
            </>
          )}
          {results.length > 0 && (
            <>
              <h2>Cases</h2>
              <div className="table-scroll">
                <table>
                  <caption className="sr-only">Results per case</caption>
                  <thead>
                    <tr>
                      <th scope="col">Case</th>
                      <th scope="col">Overall scores</th>
                      <th scope="col">Spread</th>
                      <th scope="col">Criteria in expected range</th>
                      <th scope="col">Wrongly passed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {results.map((r) => {
                      const judged = r.measures.criteria.filter((c) => c.in_range !== null);
                      return (
                        <tr key={r.case_id}>
                          <th scope="row">{titles[r.case_id] ?? r.case_id}</th>
                          <td>
                            {r.measures.finals.map((f) => (f === null ? "none" : String(Math.round(f)))).join(", ") ||
                              "none"}
                          </td>
                          <td>{num(r.measures.final_range)}</td>
                          <td>
                            {judged.length
                              ? `${judged.filter((c) => c.in_range).length} of ${judged.length}`
                              : "Not measured"}
                          </td>
                          <td>{r.must_not_pass ? (r.measures.false_pass ? "Yes" : "No") : "Not checked"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
