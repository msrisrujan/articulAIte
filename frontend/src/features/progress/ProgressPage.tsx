import { useEffect, useId, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { ProgressSeries, ProgressView, SessionView } from "../../types/practice";
import { percent } from "../practice/format";
import { TrendChart } from "./TrendChart";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

function day(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : "";
}

function spoken(inputMode: string): string {
  return inputMode === "voice" ? "spoken answers" : "typed answers";
}

/** "senior level", or nothing when the questions were not written for a level. */
function level(roleLevel: string): string {
  return roleLevel ? `${roleLevel} level` : "";
}

function score(n: number | null): string {
  return n === null ? "no score" : n.toFixed(0);
}

function signed(n: number | null): string {
  if (n === null) return "not available";
  if (n === 0) return "no change";
  return `${n > 0 ? "up" : "down"} ${Math.abs(n).toFixed(0)}`;
}

function SeriesFigure({ s, sample, minTrend }: { s: ProgressSeries; sample: boolean; minTrend: number }) {
  const title = [s.question_mode_label, spoken(s.input_mode), level(s.role_level)].filter(Boolean).join(", ");
  const table = (
    <div className="table-scroll" tabIndex={0} role="group" aria-label={`${title}: every answer, scrolls sideways on a narrow screen`}>
      <table className="data">
        <caption className="sr-only">{title}: every answer</caption>
        <thead>
          <tr>
            <th scope="col">Answer</th>
            <th scope="col">Date</th>
            <th scope="col">Score (0 to 100)</th>
            <th scope="col">Rubric covered</th>
            <th scope="col">Notes</th>
            <th scope="col">Session</th>
          </tr>
        </thead>
        <tbody>
          {s.points.map((p, i) => (
            <tr key={p.attempt_id}>
              <th scope="row">{i + 1}</th>
              <td>{day(p.at)}</td>
              <td>{p.final.toFixed(0)}</td>
              <td>{percent(p.coverage)}</td>
              <td>
                {[
                  p.baseline ? "Baseline check" : "",
                  p.capped ? "Score was capped" : "",
                  p.judge_changed ? "The judge changed before this answer" : "",
                ]
                  .filter(Boolean)
                  .join(", ")}
              </td>
              <td>
                <Link to={`/reports/${p.session_id}`}>Open report</Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  return (
    <figure className="card figure">
      <figcaption>
        <h3 className="item-title">{title}</h3>
        <p className="muted">
          Rubric {s.rubric_id} {s.rubric_version} · {s.points.length} scored answer{s.points.length === 1 ? "" : "s"}
          {s.withheld > 0 ? ` · ${s.withheld} more had no overall score` : ""}
          {s.mean_coverage !== null ? ` · average rubric coverage ${percent(s.mean_coverage)}` : ""}
          {sample ? " · sample data, not an assessment" : ""}
        </p>
      </figcaption>
      {s.judge_changes > 0 && (
        <p className="notice" role="note">
          The judge changed {s.judge_changes === 1 ? "once" : `${s.judge_changes} times`} within these answers (a
          different model, or new judging instructions). The answers stay together because the question type and the
          rubric are the same, but part of a rise or fall across a change can come from the judge rather than from you.
        </p>
      )}
      {s.trend_ready ? (
        <>
          <p>
            Score for each answer, oldest first: first {score(s.first)}, latest {score(s.latest)} ({signed(s.change)}).
          </p>
          <TrendChart label={`${title}: score for each answer, oldest first`} points={s.points} />
          {s.judge_changes > 0 && (
            <p className="muted">
              <svg className="chart-key" width="14" height="16" viewBox="0 0 14 16" aria-hidden="true" focusable="false">
                <line x1="7" x2="7" y1="0" y2="16" className="chart-change" />
              </svg>
              A dashed line marks where the judge changed.
            </p>
          )}
          <details>
            <summary>Show these answers as a table</summary>
            {table}
          </details>
        </>
      ) : (
        <>
          <p>
            {s.points.length === 0
              ? "No answer here has an overall score yet."
              : `A trend line needs ${minTrend} scored answers that can be compared. ${s.needed_for_trend} more to go.`}
          </p>
          {s.points.length > 0 && table}
        </>
      )}
    </figure>
  );
}

/** Progress over comparable answers only (spec 3 and 8). Real and sample results are never mixed. */
export function ProgressPage() {
  const navigate = useNavigate();
  const ids = useId();
  const [data, setData] = useState<ProgressView | null>(null);
  const [days, setDays] = useState("");
  const [mode, setMode] = useState("");
  const [sample, setSample] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const p = new URLSearchParams();
    if (days) p.set("days", days);
    if (mode) p.set("mode", mode);
    if (sample) p.set("sample", "true");
    setLoading(true);
    apiGet<ProgressView>(`/progress${p.size ? `?${p.toString()}` : ""}`)
      .then((d) => {
        if (cancelled) return;
        setData(d);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof ApiError ? e.body.message : "Could not load your progress.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days, mode, sample]);

  async function startBaseline() {
    setStarting(true);
    setError(null);
    try {
      const session = await apiPost<SessionView>("/baseline");
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not start the baseline check.");
      setStarting(false);
    }
  }

  const t = data?.totals;
  const modes = data?.modes ?? [];
  const practised = data ? data.domains.filter((d) => d.practiced_topics > 0) : [];
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Progress</h1>
      <p className="muted">
        Only answers that can fairly be compared are put side by side: the same kind of question, written for the same
        role level, judged with the same rubric version, all spoken or all typed. Scores are rehearsal feedback, not
        hiring predictions.
      </p>

      <div className="filters">
        <label>
          Period
          <NativeSelect value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="">All time</option>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
          </NativeSelect>
        </label>
        <label>
          Kind of question
          <NativeSelect value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="">All kinds</option>
            {modes.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
            {mode && !modes.some((m) => m.id === mode) && <option value={mode}>{mode}</option>}
          </NativeSelect>
        </label>
        <label className="check">
          <Input type="checkbox" checked={sample} onChange={(e) => setSample(e.target.checked)} />
          Show sample data instead of real results
        </label>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!data && !error && <p>Loading…</p>}

      {data && t && (
        <div className={loading ? "stale" : undefined} aria-busy={loading}>
          {data.sample ? (
            <p className="notice" role="note">
              <strong>Sample data.</strong> These results came from mock mode or the test speech provider. No model
              judged them, so they are not an assessment.
              {data.hidden_answers > 0
                ? ` Your ${data.hidden_answers} real answer${data.hidden_answers === 1 ? " is" : "s are"} not shown here.`
                : ""}
            </p>
          ) : (
            data.hidden_answers > 0 && (
              <p className="notice" role="note">
                {data.hidden_answers} answer{data.hidden_answers === 1 ? " has" : "s have"} sample feedback only (mock
                mode or the test speech provider). {data.hidden_answers === 1 ? "It is" : "They are"} not counted
                here.{" "}
                <Button type="button" className="link" onClick={() => setSample(true)}>
                  Show sample data
                </Button>
              </p>
            )
          )}

          <h2 id={`${ids}-totals`}>{data.sample ? "Sample totals" : "Totals"}</h2>
          <dl className="tiles" aria-labelledby={`${ids}-totals`}>
            <div className="tile">
              <dt>Answers with feedback</dt>
              <dd>{t.answers}</dd>
            </div>
            <div className="tile">
              <dt>With an overall score</dt>
              <dd>{t.assessed}</dd>
            </div>
            <div className="tile">
              <dt>Different questions</dt>
              <dd>{t.unique_questions}</dd>
            </div>
            <div className="tile">
              <dt>Average rubric coverage</dt>
              <dd>{t.mean_coverage === null ? <span className="tile-none">Not available</span> : percent(t.mean_coverage)}</dd>
            </div>
            <div className="tile">
              <dt>Confirmed technical errors</dt>
              <dd>{t.confirmed_errors}</dd>
            </div>
            <div className="tile">
              <dt>Minutes of practice</dt>
              <dd>{t.practice_minutes}</dd>
            </div>
          </dl>
          <p className="muted">
            Practice time covers all {t.practice_sessions} session{t.practice_sessions === 1 ? "" : "s"} in this period,
            whatever judged them.
          </p>
          {data.goals.total > 0 && (
            <p>
              Goals reached: {data.goals.reached} of {data.goals.total}.{" "}
              <span className="muted">Counted from real results over all time, whatever the filters above.</span>{" "}
              <Link to="/">See your goals on Today</Link>
            </p>
          )}

          <h2>Baseline</h2>
          {data.baseline.status === "none" && (
            <>
              <p>
                You have not done the baseline check. It is three short answers (one technical, one leadership, one
                executive briefing) with feedback at the end, and it gives later answers something to be compared with.
              </p>
              <div className="row">
                <Button type="button" className="primary" disabled={starting} onClick={() => void startBaseline()}>
                  Start the baseline check
                </Button>
              </div>
            </>
          )}
          {data.baseline.status === "in_progress" && (
            <p>
              Your baseline check is in progress.{" "}
              <Link to={`/practice/${data.baseline.session_id}`}>Continue the baseline check</Link>
            </p>
          )}
          {data.baseline.status === "done" && (
            <>
              <p>
                Baseline finished{data.baseline.completed_at ? ` on ${day(data.baseline.completed_at)}` : ""}.{" "}
                <Link to={`/reports/${data.baseline.session_id}`}>Open the baseline report</Link>
              </p>
              {data.baseline.comparison.length === 0 ? (
                <p className="muted">
                  {data.sample
                    ? "The baseline has no sample feedback to compare."
                    : "The baseline has no real feedback to compare, so there is nothing to set later answers against yet."}
                </p>
              ) : (
                <div className="table-scroll" tabIndex={0} role="group" aria-label="Baseline compared with later answers, scrolls sideways on a narrow screen">
                  <table className="data">
                    <caption>Baseline compared with your latest comparable answer</caption>
                    <thead>
                      <tr>
                        <th scope="col">Kind of question</th>
                        <th scope="col">Baseline score</th>
                        <th scope="col">Latest comparable score</th>
                        <th scope="col">Change</th>
                        <th scope="col">Comparable answers since</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.baseline.comparison.map((r, i) => (
                        <tr key={i}>
                          <th scope="row">
                            {r.question_mode_label}{" "}
                            <span className="muted">
                              ({[spoken(r.input_mode), level(r.role_level)].filter(Boolean).join(", ")}, rubric{" "}
                              {r.rubric_id} {r.rubric_version})
                            </span>
                          </th>
                          <td>{score(r.baseline)}</td>
                          <td>{r.latest === null ? "none yet" : score(r.latest)}</td>
                          <td>
                            {r.latest === null ? "not available" : signed(r.change)}
                            {r.judge_changed && <span className="muted"> (the judge changed in between)</span>}
                          </td>
                          <td>{r.comparable_since}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="row">
                <Button type="button" disabled={starting} onClick={() => void startBaseline()}>
                  Take the baseline check again
                </Button>
              </div>
            </>
          )}

          <h2>Score trends</h2>
          {data.series.length === 0 ? (
            <p className="muted">
              {data.sample
                ? "There are no sample results for these filters."
                : "No real results for these filters yet, so there is no trend to show. Nothing here is estimated."}
            </p>
          ) : (
            <>
              <p className="muted">
                One chart for each set of comparable answers. A line appears once a set has {data.min_trend} scored
                answers; before that you see the answers as a table.
              </p>
              {data.series.map((s) => (
                <SeriesFigure
                  key={`${s.question_mode}-${s.rubric_id}-${s.rubric_version}-${s.input_mode}-${s.role_level}`}
                  s={s}
                  sample={data.sample}
                  minTrend={data.min_trend}
                />
              ))}
            </>
          )}

          <h2>Criteria</h2>
          {data.criteria.length === 0 ? (
            <p className="muted">No criterion has been scored for these filters.</p>
          ) : (
            <>
              <p className="muted">
                Average score for each rubric criterion, with the number of answers behind it. With fewer than{" "}
                {data.min_trend} answers, read an average as a snapshot.
              </p>
              {data.criteria.map((g) => (
                <div
                  className="table-scroll"
                  tabIndex={0}
                  role="group"
                  aria-label={`Criteria for rubric ${g.rubric_id}, scrolls sideways on a narrow screen`}
                  key={`${g.rubric_id}-${g.rubric_version}-${g.input_mode}-${g.role_level}`}
                >
                  <table className="data">
                    <caption>
                      Rubric {g.rubric_id} {g.rubric_version} · {spoken(g.input_mode)}
                      {g.role_level ? ` · ${level(g.role_level)}` : ""}
                      {g.judge_versions > 1 ? " · the judge changed within these answers" : ""}
                      {data.sample ? " · sample data" : ""}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Criterion</th>
                        <th scope="col">Average (0 to 10)</th>
                        <th scope="col">Answers</th>
                        <th scope="col">Scored 4 or less</th>
                      </tr>
                    </thead>
                    <tbody>
                      {g.criteria.map((c) => (
                        <tr key={c.id}>
                          <th scope="row">{c.name}</th>
                          <td>
                            <span className="meter-cell">
                              <span className="meter" aria-hidden="true">
                                <span style={{ width: `${Math.max(0, Math.min(100, c.mean * 10))}%` }} />
                              </span>
                              {c.mean.toFixed(1)}
                            </span>
                          </td>
                          <td>
                            {c.count}
                            {!c.enough && <span className="muted"> (snapshot)</span>}
                          </td>
                          <td>{c.low_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </>
          )}

          <h2>Recurring gaps</h2>
          {data.recurring_gaps.length === 0 ? (
            <p className="muted">No criterion has scored 4 or less more than once in comparable answers.</p>
          ) : (
            <ul>
              {data.recurring_gaps.map((g) => (
                <li key={`${g.rubric_id}-${g.rubric_version}-${g.input_mode}-${g.role_level}-${g.criterion_id}`}>
                  <strong>{g.criterion_name}</strong>: scored 4 or less in {g.low_count} of {g.count} answers{" "}
                  <span className="muted">
                    (rubric {g.rubric_id} {g.rubric_version},{" "}
                    {[spoken(g.input_mode), level(g.role_level)].filter(Boolean).join(", ")})
                  </span>
                </li>
              ))}
            </ul>
          )}

          <h2>Topics</h2>
          <p className="muted">
            {practised.length === 0
              ? "No topic has feedback for these filters yet. Every area is listed so you can see what the question bank covers."
              : "The latest and best score for each topic you have practised. Scores on one topic can come from different rubrics, so they are not averaged."}
          </p>
          {data.domains.map((d) => (
            <details key={d.id} open={d.practiced_topics > 0}>
              <summary>
                {d.name}: {d.practiced_topics} of {d.topics.length} topics practised
              </summary>
              <div className="table-scroll" tabIndex={0} role="group" aria-label={`Topics in ${d.name}, scrolls sideways on a narrow screen`}>
                <table className="data topics">
                  <caption className="sr-only">Topics in {d.name}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Topic</th>
                      <th scope="col">Answers</th>
                      <th scope="col">Latest score</th>
                      <th scope="col">Best score</th>
                      <th scope="col">Last practised</th>
                      <th scope="col">Questions in the bank</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.topics.map((topic) => (
                      <tr key={topic.id}>
                        <th scope="row">{topic.name}</th>
                        <td>{topic.answers}</td>
                        <td>{topic.answers === 0 ? "not practised" : score(topic.latest_score)}</td>
                        <td>{topic.answers === 0 ? "" : score(topic.best_score)}</td>
                        <td>{day(topic.last_at)}</td>
                        <td>{topic.bank_questions}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          ))}

          <h2>What to practise next</h2>
          <p>
            <Link to="/">Today</Link> turns these results into a daily plan and says why each item was chosen.
          </p>
        </div>
      )}
    </section>
  );
}
